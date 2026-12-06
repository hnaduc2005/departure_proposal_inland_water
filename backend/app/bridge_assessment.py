"""Shared research bridge checks, evaluated against the whole hull passage."""
from bisect import bisect_right
from datetime import datetime
import math


def time_at_chainage(nodes, km):
    distances = [node["distanceFromStartKm"] for node in nodes]
    km = max(distances[0], min(distances[-1], km))
    index = max(0, min(len(nodes) - 2, bisect_right(distances, km) - 1))
    left, right = nodes[index:index + 2]
    fraction = (km - distances[index]) / (distances[index + 1] - distances[index])
    start = datetime.fromisoformat(left["arrivalTime"])
    end = datetime.fromisoformat(right["arrivalTime"])
    return start + (end - start) * fraction


def _number(value):
    return isinstance(value, (int, float)) and math.isfinite(value)


def maximum_upper_water(reading, start, end, forecast_times, curvature=0.0):
    """Bound interior peaks of the tidal envelope between the temporal knots."""
    breaks = sorted({start, end, *(at for at in forecast_times if start < at < end)})
    samples = {start: reading(start).get("upper")}
    upper = -math.inf
    for left, right in zip(breaks, breaks[1:]):
        span = (right - left).total_seconds()
        # Even for linear interpolation check an interior sample so a missing
        # forecast interval cannot be bridged by its endpoints.
        steps = max(2, math.ceil(span / 30)) if curvature else 2
        levels = [samples[left]]
        for index in range(1, steps + 1):
            at = left + (right - left) * (index / steps)
            samples[at] = reading(at).get("upper")
            levels.append(samples[at])
        if not all(_number(level) for level in levels):
            return None, None
        # Linear interpolation error is at most M * dt² / 8. The same bound
        # holds for the pointwise maximum of the linear and tidal terms.
        upper = max(upper, max(levels) + curvature * (span / steps) ** 2 / 8)
    if not _number(samples[start]):
        return None, None
    peak_sample = max(samples, key=samples.__getitem__)
    return max(upper, samples[peak_sample]), peak_sample


def evaluate_bridges(*, bridges, profile_issue, water_datum, vessel, nodes, departure, reading, forecast_times, upper_curvature=0.0):
    if profile_issue:
        return [{"bridgeId": "profile", "name": "Hồ sơ cầu", "chainageKm": 0., "entryChainageKm": 0.,
                 "stopChainageKm": 0., "stopElapsedMinutes": 0., "entryTime": departure.isoformat(),
                 "arrivalTime": departure.isoformat(), "exitTime": departure.isoformat(), "status": "INSUFFICIENT_DATA",
                 "minimumSafetyMarginM": None, "reason": profile_issue, "assumed": False}]
    checks = []
    length, width, air_draft = (vessel.get(key) for key in ("lengthM", "widthM", "airDraftM"))
    for bridge in sorted(bridges, key=lambda row: row["chainageKm"]):
        center = bridge["chainageKm"]
        half = ((length or 0) + bridge["deckLengthM"]) / 2000
        entry = max(0, center - half)
        exit_km = min(nodes[-1]["distanceFromStartKm"], center + half)
        stop = max(0, entry - bridge.get("stopBeforeM", 20) / 1000)
        start, end = time_at_chainage(nodes, entry), time_at_chainage(nodes, exit_km)
        arrival = time_at_chainage(nodes, center)
        soffit = bridge.get("soffitElevationM")
        required_air_gap = bridge.get("minimumAirGapM")
        required_side_gap = bridge.get("requiredLateralClearanceM", 0)
        span = bridge["spanWidthM"]
        lateral = (span - width) / 2 - required_side_gap if _number(width) and width > 0 else None
        check = {
            "bridgeId": bridge["id"], "name": bridge["name"], "chainageKm": center,
            "entryChainageKm": entry, "exitChainageKm": exit_km, "stopChainageKm": stop,
            "entryTime": start.isoformat(), "arrivalTime": arrival.isoformat(), "exitTime": end.isoformat(),
            "stopElapsedMinutes": (time_at_chainage(nodes, stop) - departure).total_seconds() / 60,
            "assumed": bridge.get("assumed", False), "assumptionNote": bridge.get("assumptionNote"),
            "source": bridge["source"], "soffitElevationM": soffit, "requiredAirGapM": required_air_gap,
            "spanWidthM": span, "requiredLateralClearanceM": required_side_gap,
            "airDraftM": air_draft, "assessmentWaterLevelM": None, "waterLevelM": None,
            "airDraftAssumed": vessel.get("airDraftAssumed", False),
            "airGapM": None, "verticalMarginM": None, "lateralMarginM": round(lateral, 4) if lateral is not None else None,
            "minimumSafetyMarginM": None, "peakWaterSampleTime": None,
            "assessmentMethod": "UPPER_BOUND_FULL_HULL_PASSAGE",
        }
        prefix = "GIẢ LẬP · " if check["assumed"] else ""
        side_fails = lateral is not None and (lateral < -1e-8 or width >= span)
        issue = None
        if bridge["datum"] != water_datum:
            issue = "Mốc cao độ cầu không khớp mốc mực nước."
        elif not all(_number(value) and value > 0 for value in (length, width, air_draft)):
            issue = "Thiếu chiều cao trên mặt nước (tàu và hàng), chiều dài hoặc chiều rộng tàu để kiểm tra cầu."
        elif not _number(required_air_gap) or not _number(soffit):
            issue = "Thiếu cao độ đáy dầm hoặc ngưỡng hở đỉnh của kịch bản cầu."
        else:
            high, peak_sample = maximum_upper_water(lambda at: reading(bridge, at), start, end, forecast_times, upper_curvature)
            predicted = reading(bridge, arrival).get("predicted")
            if high is None or not _number(predicted):
                issue = "Thiếu cận trên mực nước trong thời gian toàn thân tàu qua cầu."
            else:
                air_gap = soffit - high - air_draft
                vertical = air_gap - required_air_gap
                margin = min(vertical, lateral)
                fails = vertical < -1e-8 or air_gap <= 0 or side_fails
                status = "RESTRICTED" if fails else "WARNING" if margin < .15 else "SAFE"
                check.update(assessmentWaterLevelM=round(high, 6), waterLevelM=round(predicted, 6),
                             peakWaterSampleTime=peak_sample.isoformat(), airGapM=round(air_gap, 4),
                             verticalMarginM=round(vertical, 4), minimumSafetyMarginM=margin, status=status,
                             reason=(f"{prefix}{bridge['name']}: hở đỉnh đánh giá {air_gap:.3f} m / yêu cầu {required_air_gap:.3f} m; "
                                     f"dự trữ ngang mỗi bên {lateral:.3f} m. "
                                     f"Đáy dầm {soffit:.3f} − cận trên nước {high:.3f} − chiều cao tàu/hàng {air_draft:.3f} (m)."))
        if issue:
            reason = f"{prefix}{bridge['name']}: {issue}"
            if side_fails:
                reason = f"{prefix}{bridge['name']}: thiếu khoảng hở ngang mỗi bên (dự trữ {lateral:.3f} m). {issue}"
            check.update(status="RESTRICTED" if side_fails else "INSUFFICIENT_DATA", reason=reason)
        checks.append(check)
    return checks
