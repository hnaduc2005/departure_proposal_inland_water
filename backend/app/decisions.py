from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .journey_context import NOTICE, JourneyContext, evaluate_journey, utc
from .models import DecisionOption, DecisionRun, SystemSetting, utc_now
from .schemas import DecisionRequest


def run_decision(db: Session, request: DecisionRequest) -> DecisionRun:
    context = JourneyContext(db, request.route_id, request.vessel_id, request.forecast_run_id,
                             departure_time=request.search_start_at)
    snapshot = context.snapshot
    settings = db.get(SystemSetting, 1)
    if settings is None:
        raise RuntimeError("System settings are missing")
    run = DecisionRun(id=uuid.uuid4().hex, route_id=request.route_id, vessel_id=request.vessel_id,
                      forecast_run_id=snapshot.run.id if snapshot.run else None,
                      requested_at=utc_now(), search_start_at=utc(request.search_start_at),
                      search_end_at=utc(request.search_end_at), step_minutes=request.step_minutes,
                      deadline_at=utc(request.deadline_at) if request.deadline_at else None, status="running")
    db.add(run)
    db.flush()
    candidates = []
    departure = utc(request.search_start_at)
    while departure <= utc(request.search_end_at):
        result = evaluate_journey(db, route_id=request.route_id, vessel_id=request.vessel_id,
                                  departure_time=departure, context=context,
                                  required_ukc=request.required_ukc_m)
        checks = []
        margins = []
        for node in result["nodes"]:
            margin = node["ukcM"] - node["requiredUKCM"] if node["ukcM"] is not None else None
            minimum_level = node.get("minimumWaterLevelM")
            if margin is not None and minimum_level is not None:
                margin = min(margin, node["assessmentWaterLevelM"] - minimum_level)
            required_level = (
                node["assessmentBedElevationM"] + node["vesselDraftM"] + node["squatM"] + node["requiredUKCM"]
                if node["squatM"] is not None and node["vesselDraftM"] is not None else None
            )
            if required_level is not None and minimum_level is not None:
                required_level = max(required_level, minimum_level)
            if margin is not None:
                margins.append((margin, node["name"]))
            checks.append({"waypoint": node["name"], "arrival_at": node["arrivalTime"],
                           "predicted_level_m": node["waterLevelM"],
                           "lower_bound_m": node.get("lowerWaterLevelM"),
                           "upper_bound_m": node.get("upperWaterLevelM"),
                           "assessment_level_m": node.get("assessmentWaterLevelM"),
                           "assessment_bed_elevation_m": node.get("assessmentBedElevationM"),
                           "context_version": context.version,
                           "required_level_m": required_level,
                           "safety_margin_m": margin, "ukc_m": node["ukcM"], "squat_m": node["squatM"],
                           "required_ukc_m": node["requiredUKCM"],
                           "constraint_basis": "assumed_route", "constraint_source": result["assumptionVersion"],
                           "status": "insufficient_data" if node["status"] == "INSUFFICIENT_DATA" else "failed" if node["status"] == "RESTRICTED" else "caution" if node["status"] == "WARNING" else "sufficient",
                           "reason": snapshot.issue or node["reason"]})
        overall = result["summary"]["overallStatus"]
        status = "insufficient_data" if result["summary"]["insufficientDataCount"] else "rejected" if overall == "RESTRICTED" else "caution" if overall == "CAUTION" else "feasible"
        eta = utc(datetime.fromisoformat(result["eta"]))
        reason = snapshot.issue
        if status == "insufficient_data":
            reason = reason or "Thiếu dự báo trong khoảng hành trình hoặc thiếu thông số tàu để tính squat/UKC."
        if request.deadline_at and eta > utc(request.deadline_at):
            status, reason = "rejected", "Thời gian đến dự kiến vượt quá hạn cập bến."
        minimum_margin, bottleneck = min(margins, default=(None, None), key=lambda item: item[0])
        feasible = status in {"feasible", "caution"}
        waiting_hours = (departure - utc(request.search_start_at)).total_seconds() / 3600
        score = (result["totalTravelTimeMinutes"] / 60 + settings.waiting_time_weight * waiting_hours
                 + settings.risk_weight / max((minimum_margin or 0) + 0.01, 0.01)) if feasible else None
        option = DecisionOption(decision_run_id=run.id, departure_at=departure, eta_at=eta,
                                duration_minutes=math.ceil(result["totalTravelTimeMinutes"]),
                                feasible=feasible, status=status, score=score,
                                minimum_safety_margin_m=minimum_margin, bottleneck_name=bottleneck,
                                rejection_reason=None if feasible else reason or "Không đạt UKC theo cấu hình giả định.",
                                checks_json=json.dumps(checks, ensure_ascii=False))
        db.add(option)
        candidates.append(option)
        departure += timedelta(minutes=request.step_minutes)
    feasible_options = sorted((item for item in candidates if item.feasible), key=lambda item: item.score)
    for rank, option in enumerate(feasible_options, start=1):
        option.rank = rank
    if feasible_options:
        selected = feasible_options[0]
        run.status = "completed"
        run.selected_departure_at, run.selected_eta_at = selected.departure_at, selected.eta_at
    else:
        run.status = "insufficient_data" if any(item.status == "insufficient_data" for item in candidates) else "no_feasible_option"
    explanations = [NOTICE, "Đây là sàng lọc nghiên cứu; dùng cùng engine tốc độ, squat, UKC và ETA với mô phỏng.",
                    f"Lượt dự báo: {snapshot.metadata['id'] or 'chưa có'}; model: {snapshot.metadata['modelName']} {snapshot.metadata['modelVersion'] or ''}.",
                    f"Bộ giả định tuyến: {context.route['assumptionVersion']}. UKC dùng cận dưới dự báo trên toàn đoạn."]
    if snapshot.historical:
        explanations.insert(0, "Tái dựng lịch sử bằng model hiện tại và quan trắc trước giờ khởi hành; không phải dự báo được phát hành trong quá khứ.")
    caution_count = sum(item.status == "caution" for item in candidates)
    if caution_count:
        explanations.append(f"{caution_count} phương án đạt có cảnh báo: dự trữ UKC dưới 0,15 m hoặc phải giảm tốc. Các phương án này vẫn được xếp hạng theo mức dự trữ và thời gian hành trình.")
    if snapshot.issue:
        explanations.append(snapshot.issue)
    elif run.status == "insufficient_data":
        explanations.append("Không xếp hạng phương án thiếu dự báo trong thời gian đi qua hoặc thiếu chiều rộng tàu.")
    elif run.status == "no_feasible_option":
        explanations.append("Đã tính các phương án, nhưng không có giờ khởi hành đạt toàn bộ ngưỡng mực nước/UKC trên luồng tuyến giả định với mớn nước tàu đã chọn.")
    run.explanation_json = json.dumps(explanations, ensure_ascii=False)
    db.commit()
    db.refresh(run)
    return run
