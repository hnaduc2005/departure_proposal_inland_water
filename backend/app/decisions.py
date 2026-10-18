from __future__ import annotations

import json
import math
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .forecasting import ensure_utc
from .models import (
    DecisionOption,
    DecisionRun,
    ForecastRun,
    ForecastValue,
    Route,
    SpatialForecast,
    Station,
    SystemSetting,
    Vessel,
    utc_now,
)
from .schemas import DecisionRequest
from .data_policy import forecast_query
from .seed import OPERATIONAL_CORRIDOR_ROUTE_ID


def _nearest_value(
    values: list[tuple[datetime, float]], target_at: datetime, tolerance_minutes: int = 20
) -> float | None:
    if not values:
        return None
    target = ensure_utc(target_at)
    timestamp, value = min(
        values, key=lambda item: abs((ensure_utc(item[0]) - target).total_seconds())
    )
    if abs((ensure_utc(timestamp) - target).total_seconds()) > tolerance_minutes * 60:
        return None
    return value


def _latest_forecast_run(db: Session, required_end_at: datetime) -> ForecastRun | None:
    candidates = list(
        db.scalars(
            forecast_query()
            .order_by(ForecastRun.generated_at.desc())
            .limit(20)
        )
    )
    required_end = ensure_utc(required_end_at)
    for run in candidates:
        generated = ensure_utc(run.generated_at)
        if generated + timedelta(hours=run.horizon_hours) >= required_end:
            return run
    return candidates[0] if candidates else None


def run_decision(db: Session, request: DecisionRequest) -> DecisionRun:
    if request.route_id != OPERATIONAL_CORRIDOR_ROUTE_ID:
        raise ValueError("Only the Châu Đốc – Cần Thơ corridor is supported")
    route = db.get(Route, request.route_id)
    vessel = db.get(Vessel, request.vessel_id)
    settings = db.get(SystemSetting, 1)
    if not route or not route.active:
        raise ValueError("Unknown or inactive route")
    if not vessel or not vessel.active:
        raise ValueError("Unknown or inactive vessel")
    if not settings:
        raise RuntimeError("System settings are missing")

    forecast_run = _latest_forecast_run(db, request.search_end_at)
    run = DecisionRun(
        id=uuid.uuid4().hex,
        route_id=route.id,
        vessel_id=vessel.id,
        forecast_run_id=forecast_run.id if forecast_run else None,
        requested_at=utc_now(),
        search_start_at=ensure_utc(request.search_start_at),
        search_end_at=ensure_utc(request.search_end_at),
        step_minutes=request.step_minutes,
        deadline_at=ensure_utc(request.deadline_at) if request.deadline_at else None,
        status="running",
    )
    db.add(run)
    db.flush()

    if not forecast_run:
        run.status = "failed"
        run.error_message = "No completed forecast run is available"
        run.explanation_json = json.dumps(
            ["Cần thu nhận đủ dữ liệu quan trắc và chạy pipeline dự báo trước khi đánh giá hành trình."],
            ensure_ascii=False,
        )
        db.commit()
        return run

    forecast_values = list(
        db.scalars(
            select(ForecastValue).where(
                ForecastValue.forecast_run_id == forecast_run.id
            )
        )
    )
    station_values: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for value in forecast_values:
        station_values[value.station_id].append(
            (value.target_at, value.predicted_level_m)
        )

    spatial_values = list(
        db.scalars(
            select(SpatialForecast).where(
                SpatialForecast.forecast_run_id == forecast_run.id
            )
        )
    )
    spatial_by_key: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for value in spatial_values:
        spatial_by_key[value.node_key].append(
            (value.target_at, value.estimated_level_m)
        )

    duration_minutes = max(1, math.ceil(route.distance_km / vessel.speed_kmh * 60))
    proxy_waypoints = [
        waypoint.name
        for waypoint in route.waypoints
        if waypoint.constraint_basis == "research_proxy"
    ]
    candidates: list[DecisionOption] = []
    departure = ensure_utc(request.search_start_at)
    end = ensure_utc(request.search_end_at)

    while departure <= end:
        eta = departure + timedelta(minutes=duration_minutes)
        checks: list[dict] = []
        margins: list[tuple[float, str]] = []
        has_failed = False
        has_unknown = False

        for waypoint in route.waypoints:
            arrival = departure + timedelta(
                minutes=waypoint.cumulative_distance_km / vessel.speed_kmh * 60
            )
            if waypoint.station_id:
                predicted_level = _nearest_value(
                    station_values.get(waypoint.station_id, []), arrival
                )
            else:
                key = f"{waypoint.latitude:.6f}:{waypoint.longitude:.6f}"
                predicted_level = _nearest_value(spatial_by_key.get(key, []), arrival)

            required_level: float | None = None
            safety_margin: float | None = None
            status = "sufficient"
            reason: str | None = None
            constraint_basis = waypoint.constraint_basis or "unconfigured"

            if predicted_level is None:
                status = "insufficient_data"
                reason = "Không có dự báo tại thời điểm phương tiện đi qua."
                has_unknown = True
            elif waypoint.bottom_elevation_m is not None:
                clearance = (
                    waypoint.minimum_clearance_m
                    if waypoint.minimum_clearance_m is not None
                    else vessel.minimum_under_keel_clearance_m
                    if vessel.minimum_under_keel_clearance_m is not None
                    else settings.safety_margin_m
                )
                required_depth = vessel.draft_m + clearance
                available_depth = predicted_level - waypoint.bottom_elevation_m
                safety_margin = available_depth - required_depth
                required_level = waypoint.bottom_elevation_m + required_depth
            elif waypoint.minimum_water_level_m is not None:
                required_level = waypoint.minimum_water_level_m
                safety_margin = predicted_level - required_level
                if constraint_basis == "research_proxy":
                    reason = (
                        "Đạt ngưỡng sàng lọc mực nước thấp lịch sử; không thay thế "
                        "độ sâu khảo sát hoặc thông báo luồng hiện hành."
                    )
            else:
                status = "insufficient_data"
                reason = (
                    "Chưa cấu hình cao độ đáy luồng hoặc ngưỡng mực nước tối thiểu cho vị trí."
                )
                has_unknown = True

            if safety_margin is not None:
                margins.append((safety_margin, waypoint.name))
                if safety_margin < 0:
                    status = "failed"
                    reason = (
                        "Không đạt ngưỡng sàng lọc nghiên cứu."
                        if constraint_basis == "research_proxy"
                        else "Không đạt ngưỡng khai thác đã cấu hình."
                    )
                    has_failed = True

            checks.append(
                {
                    "waypoint": waypoint.name,
                    "arrival_at": ensure_utc(arrival).isoformat(),
                    "predicted_level_m": predicted_level,
                    "required_level_m": required_level,
                    "safety_margin_m": safety_margin,
                    "constraint_basis": constraint_basis,
                    "constraint_source": waypoint.constraint_source,
                    "status": status,
                    "reason": reason,
                }
            )

        rejection_reason: str | None = None
        if request.deadline_at and eta > ensure_utc(request.deadline_at):
            has_failed = True
            rejection_reason = "Thời gian đến dự kiến vượt quá hạn cập bến."
        if has_failed:
            status = "rejected"
            feasible = False
            rejection_reason = rejection_reason or "Có ít nhất một vị trí không đạt điều kiện khai thác."
        elif has_unknown:
            status = "insufficient_data"
            feasible = False
            rejection_reason = "Chưa đủ dữ liệu tuyến để kết luận an toàn."
        else:
            status = "feasible"
            feasible = True

        minimum_margin = min((item[0] for item in margins), default=None)
        bottleneck = min(margins, default=(None, None), key=lambda item: item[0])[1]
        score = None
        if feasible and minimum_margin is not None:
            risk_cost = 1 / max(minimum_margin + 0.01, 0.01)
            waiting_hours = max(
                0.0,
                (departure - ensure_utc(request.search_start_at)).total_seconds() / 3600,
            )
            score = (
                duration_minutes / 60
                + settings.waiting_time_weight * waiting_hours
                + settings.risk_weight * risk_cost
            )

        option = DecisionOption(
            decision_run_id=run.id,
            departure_at=departure,
            eta_at=eta,
            duration_minutes=duration_minutes,
            feasible=feasible,
            status=status,
            score=score,
            minimum_safety_margin_m=minimum_margin,
            bottleneck_name=bottleneck,
            rejection_reason=rejection_reason,
            checks_json=json.dumps(checks, ensure_ascii=False),
        )
        db.add(option)
        candidates.append(option)
        departure += timedelta(minutes=request.step_minutes)

    feasible_options = [item for item in candidates if item.feasible]
    feasible_options.sort(key=lambda item: item.score if item.score is not None else float("inf"))
    for rank, option in enumerate(feasible_options, start=1):
        option.rank = rank

    explanations: list[str] = []
    if feasible_options:
        selected = feasible_options[0]
        run.status = "completed"
        run.selected_departure_at = selected.departure_at
        run.selected_eta_at = selected.eta_at
        explanations.extend(
            [
                "Chỉ các phương án đáp ứng toàn bộ ngưỡng khai thác mới được xếp hạng.",
                "Điểm xếp hạng kết hợp thời gian hành trình và mức dự trữ thủy văn nhỏ nhất.",
                f"Vị trí giới hạn: {selected.bottleneck_name or 'không xác định'}.",
            ]
        )
        if proxy_waypoints:
            explanations.append(
                "Kết quả chỉ là sàng lọc nghiên cứu vì tuyến còn dùng ngưỡng "
                "phân vị 5% MRC; phải đối chiếu thông báo luồng và hồ sơ phương tiện "
                "trước khi khai thác thực tế."
            )
    elif any(item.status == "insufficient_data" for item in candidates):
        run.status = "insufficient_data"
        explanations.append(
            "Không đưa ra khuyến nghị vì còn thiếu dự báo hoặc ràng buộc tuyến có nguồn."
        )
    else:
        run.status = "no_feasible_option"
        explanations.append("Không có thời điểm khởi hành nào đáp ứng toàn bộ ràng buộc.")
    run.explanation_json = json.dumps(explanations, ensure_ascii=False)
    db.commit()
    db.refresh(run)
    return run
