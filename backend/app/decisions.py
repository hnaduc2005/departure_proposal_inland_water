from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .journey_context import NOTICE, JourneyContext, evaluate_journey, utc
from .models import DecisionOption, DecisionRun, SystemSetting, utc_now
from .schemas import DecisionRequest, SimulationDecisionRequest


def evaluate_departures(db: Session, request: DecisionRequest) -> tuple[DecisionRun, list[DecisionOption], datetime | None]:
    simulation = request if isinstance(request, SimulationDecisionRequest) else None
    context = JourneyContext(db, request.route_id, request.vessel_id, request.forecast_run_id,
                             departure_time=request.search_start_at,
                             fill_bed_gaps=bool(simulation and simulation.fill_bed_gaps),
                             check_bridges=bool(simulation and simulation.check_bridges),
                             pin_forecast=bool(simulation and simulation.forecast_run_id),
                             vessel_parameters=simulation.vessel_parameters if simulation else None)
    if simulation and simulation.context_version and simulation.context_version != context.version:
        raise ValueError("Cấu hình tuyến hoặc tàu đã đổi. Hãy chạy lại mô phỏng.")
    snapshot = context.snapshot
    settings = db.get(SystemSetting, 1)
    if settings is None:
        raise RuntimeError("System settings are missing")
    run = DecisionRun(id=uuid.uuid4().hex, route_id=request.route_id, vessel_id=request.vessel_id,
                      forecast_run_id=snapshot.run.id if snapshot.run else None,
                      requested_at=utc_now(), search_start_at=utc(request.search_start_at),
                      search_end_at=utc(request.search_end_at), step_minutes=request.step_minutes,
                      deadline_at=utc(request.deadline_at) if request.deadline_at else None, status="running")
    candidates = []
    comparisons = []
    departure = utc(request.search_start_at)
    while departure <= utc(request.search_end_at):
        result = evaluate_journey(db, route_id=request.route_id, vessel_id=request.vessel_id,
                                  departure_time=departure, context=context,
                                  required_ukc=request.required_ukc_m,
                                  speed_step=simulation.speed_step_kmh if simulation else 2.0,
                                  fill_bed_gaps=bool(simulation and simulation.fill_bed_gaps))
        checks = []
        margins = []
        for index, node in enumerate(result["nodes"]):
            segment = result["segments"][index - 1] if index else None
            margin = node["ukcM"] - node["requiredUKCM"] if node["ukcM"] is not None else None
            # When the simulated bed is exposed, static clearance is already an
            # upper bound on the margin; there is no navigable depth for squat.
            if (simulation and margin is None and node["status"] == "RESTRICTED"
                    and node["availableDepthM"] is not None and node["availableDepthM"] <= 0
                    and node["vesselDraftM"] is not None):
                margin = node["availableDepthM"] - node["vesselDraftM"] - node["requiredUKCM"]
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
                location = segment["name"] if simulation and segment else node["name"]
                margins.append((margin, location))
            basis = "survey_points" if context.route["bathymetrySource"] == "SURVEY_POINTS" else "assumed_route"
            if (segment or context.route["nodes"][0]).get("simulatedBed"):
                basis = "simulation_interpolated_bed"
            reason = snapshot.issue or node["reason"]
            if not snapshot.issue and node["status"] == "INSUFFICIENT_DATA" and node["assessmentWaterLevelM"] is None:
                arrival = datetime.fromisoformat(node["arrivalTime"])
                if snapshot.start and arrival < snapshot.start:
                    reason = "Thời điểm đi qua sớm hơn giờ bắt đầu dự báo."
                elif snapshot.end and arrival > snapshot.end:
                    reason = "Thời gian đi qua vượt quá thời hạn dự báo."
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
                           "constraint_basis": basis, "constraint_source": result["assumptionVersion"],
                           "status": "insufficient_data" if node["status"] == "INSUFFICIENT_DATA" else "failed" if node["status"] == "RESTRICTED" else "caution" if node["status"] == "WARNING" else "sufficient",
                           "reason": reason})
        for bridge in result["bridgeChecks"]:
            margin = bridge["minimumSafetyMarginM"]
            if margin is not None:
                margins.append((margin, bridge["name"]))
            checks.append({"waypoint": bridge["name"], "arrival_at": bridge["arrivalTime"],
                           "predicted_level_m": bridge.get("waterLevelM"), "assessment_level_m": bridge.get("assessmentWaterLevelM"),
                           "safety_margin_m": margin, "context_version": context.version,
                           "constraint_basis": "simulated_bridge" if bridge["assumed"] else "bridge",
                           "constraint_source": bridge.get("source"),
                           "status": {"INSUFFICIENT_DATA": "insufficient_data", "RESTRICTED": "failed", "WARNING": "caution", "SAFE": "sufficient"}[bridge["status"]],
                           "reason": bridge["reason"], "bridge_check": bridge})
        overall = result["summary"]["overallStatus"]
        status = "insufficient_data" if result["summary"]["insufficientDataCount"] else "rejected" if overall == "RESTRICTED" else "caution" if overall == "CAUTION" else "feasible"
        eta = utc(datetime.fromisoformat(result["eta"]))
        reason = snapshot.issue
        if status == "insufficient_data":
            reason = next(check["reason"] for check in checks if check["status"] == "insufficient_data")
        elif status == "rejected" and not reason:
            failed = [check for check in checks if check["status"] == "failed"]
            limiting = min(failed, key=lambda check: check["safety_margin_m"]
                           if check["safety_margin_m"] is not None else float("inf"), default=None)
            if limiting:
                ukc, required = limiting.get("ukc_m"), limiting.get("required_ukc_m")
                if limiting.get("bridge_check"):
                    reason = limiting["reason"]
                elif ukc is not None and required is not None and ukc < required:
                    reason = (f"{limiting['waypoint']}: UKC {ukc:.3f} m < yêu cầu {required:.3f} m. "
                              f"Cận dưới nước {limiting['assessment_level_m']:.3f} m; "
                              f"đáy đánh giá {limiting['assessment_bed_elevation_m']:.3f} m; "
                              f"mớn nước {result['vessel']['draftM']:.3f} m; squat {limiting['squat_m']:.3f} m.")
                else:
                    reason = f"{limiting['waypoint']}: {limiting['reason']}"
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
                                rejection_reason=None if feasible else reason or "Không đạt ràng buộc hành trình của kịch bản.",
                                checks_json=json.dumps(checks, ensure_ascii=False))
        if (simulation and not feasible and len(margins) == len(checks) and checks
                and not result["summary"]["insufficientDataCount"]
                and (not run.deadline_at or eta <= run.deadline_at)):
            comparisons.append((-minimum_margin, result["summary"]["restrictedCount"], departure))
        candidates.append(option)
        departure += timedelta(minutes=request.step_minutes)
    feasible_options = sorted((item for item in candidates if item.feasible), key=lambda item: (item.score, item.departure_at))
    for rank, option in enumerate(feasible_options, start=1):
        option.rank = rank
    if feasible_options:
        selected = feasible_options[0]
        run.status = "completed"
        run.selected_departure_at, run.selected_eta_at = selected.departure_at, selected.eta_at
    else:
        run.status = "insufficient_data" if any(item.status == "insufficient_data" for item in candidates) else "no_feasible_option"
    explanations = [context.route.get("dataNotice", NOTICE), "Đây là sàng lọc nghiên cứu; dùng cùng engine tốc độ, squat, UKC và ETA với mô phỏng.",
                    f"Lượt dự báo: {snapshot.metadata['id'] or 'chưa có'}; model: {snapshot.metadata['modelName']} {snapshot.metadata['modelVersion'] or ''}.",
                    f"Bộ giả định tuyến: {context.route['assumptionVersion']}. UKC dùng cận dưới dự báo trên toàn đoạn."]
    if snapshot.historical:
        explanations.insert(0, "Tái dựng lịch sử bằng model hiện tại và quan trắc trước giờ khởi hành; không phải dự báo được phát hành trong quá khứ.")
    if context.check_bridges:
        explanations.append("Kịch bản cầu: dùng cận trên mực nước từ khi mũi vào đến khi đuôi ra và kiểm tra khổ ngang. Các thông số cầu giả lập có nhãn riêng.")
        explanations.append("Các giờ đạt được xếp theo thời gian hành trình, thời gian chờ từ đầu cửa sổ và mức phạt theo dự trữ nhỏ nhất giữa UKC, hở đỉnh và hở ngang. Nếu bằng điểm, ưu tiên giờ sớm hơn.")
    caution_count = sum(item.status == "caution" for item in candidates)
    if caution_count:
        explanations.append(f"{caution_count} phương án đạt có cảnh báo do dự trữ thấp hoặc cần giảm tốc. Các phương án này vẫn được xếp hạng theo mức dự trữ và thời gian hành trình.")
    if snapshot.issue:
        explanations.append(snapshot.issue)
    elif run.status == "insufficient_data":
        explanations.append("Không xếp hạng phương án thiếu dự báo, độ phủ đáy, chuyển mốc cao độ, thông số tàu hoặc dữ liệu cầu khi đã bật kiểm tra cầu.")
    elif run.status == "no_feasible_option":
        explanations.append("Không có giờ khởi hành đạt toàn bộ ràng buộc hành trình của kịch bản.")
    comparison = min(comparisons)[-1] if comparisons and not feasible_options else None
    if comparison is not None:
        explanations.append("Đề xuất hoãn khởi hành. Trong các hành trình tính đủ, ưu tiên giờ có mức thiếu hụt nhỏ nhất tại đoạn bất lợi nhất. Nếu bằng nhau, ưu tiên ít vị trí vi phạm hơn rồi đến giờ sớm hơn. Ở đoạn đáy lộ, dự trữ được tính tại trạng thái tĩnh.")
    run.explanation_json = json.dumps(explanations, ensure_ascii=False)
    return run, candidates, comparison


def run_decision(db: Session, request: DecisionRequest) -> DecisionRun:
    run, candidates, _ = evaluate_departures(db, request)
    db.add(run)
    db.flush()
    db.add_all(candidates)
    db.commit()
    db.refresh(run)
    return run
