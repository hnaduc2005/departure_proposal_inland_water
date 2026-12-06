from datetime import datetime, timedelta, timezone

import pytest

from backend.app.bridge_assessment import evaluate_bridges, maximum_upper_water


DEPARTURE = datetime(2026, 12, 6, tzinfo=timezone.utc)
NODES = [
    {"distanceFromStartKm": km, "arrivalTime": (DEPARTURE + timedelta(minutes=km * 5)).isoformat()}
    for km in (0, 2)
]
BRIDGE = {"id": "bridge", "name": "Cầu thử", "chainageKm": 1, "deckLengthM": 20, "spanWidthM": 40,
          "soffitElevationM": 14, "minimumAirGapM": .5, "requiredLateralClearanceM": 2,
          "source": "test", "datum": "test-datum", "assumed": True}
VESSEL = {"lengthM": 80, "widthM": 10, "draftM": 2, "airDraftM": 10}


def evaluate(level, *, vessel=VESSEL, datum="test-datum"):
    return evaluate_bridges(bridges=[BRIDGE], profile_issue=None, water_datum=datum, vessel=vessel,
                            nodes=NODES, departure=DEPARTURE, forecast_times=[],
                            reading=lambda bridge, at: {"upper": level, "predicted": level - .1 if level is not None else None})[0]


def test_higher_water_reduces_headroom_and_stop_is_before_bow_entry():
    low, high = evaluate(3.2), evaluate(3.7)
    assert low["status"] == "SAFE" and high["status"] == "RESTRICTED"
    assert low["airGapM"] - high["airGapM"] == pytest.approx(.5)
    assert high["verticalMarginM"] == pytest.approx(-.2)
    assert (high["entryChainageKm"], high["exitChainageKm"]) == pytest.approx((.95, 1.05))
    assert high["entryChainageKm"] - high["stopChainageKm"] == pytest.approx(.02)
    assert high["stopElapsedMinutes"] == pytest.approx(4.65)
    assert high["entryTime"] < high["arrivalTime"] < high["exitTime"]


def test_missing_height_datum_or_water_cannot_pass_and_width_is_checked_independently():
    assert evaluate(3.2, vessel={**VESSEL, "airDraftM": None})["status"] == "INSUFFICIENT_DATA"
    assert evaluate(3.2, datum="other")["status"] == "INSUFFICIENT_DATA"
    assert evaluate(None)["status"] == "INSUFFICIENT_DATA"
    narrow = evaluate(3.2, vessel={**VESSEL, "widthM": 38})
    assert narrow["lateralMarginM"] == -1
    assert narrow["status"] == "RESTRICTED"
    assert evaluate(None, vessel={**VESSEL, "widthM": 38})["status"] == "RESTRICTED"
    assert evaluate(3.5)["status"] == "WARNING"


def test_upper_envelope_bounds_an_interior_peak_and_keeps_forecast_gaps():
    start, end = DEPARTURE, DEPARTURE + timedelta(seconds=60)
    def peak(at):
        seconds = (at - start).total_seconds()
        return {"upper": 4 - .0001 * (seconds - 22)**2}

    maximum, sample_time = maximum_upper_water(peak, start, end, [], curvature=.0002)
    assert 4 <= maximum < 4.023
    assert peak(sample_time)["upper"] > 3.99

    knot = start + timedelta(seconds=25)
    assert maximum_upper_water(lambda at: {"upper": 4 if at == knot else 3}, start, end, [knot]) == (4, knot)
    assert maximum_upper_water(lambda at: {"upper": 3 if at in (start, end) else None}, start, end, []) == (None, None)
