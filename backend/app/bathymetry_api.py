from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from .bathymetry import BathymetryError, load_survey

router = APIRouter(prefix="/api/bathymetry", tags=["bathymetry"])


@router.get("")
def survey_status():
    try:
        survey = load_survey()
        return {"available": True, "issue": None, "dataset": survey.metadata, "sample": survey.points(limit=5)}
    except BathymetryError as exc:
        return {"available": False, "issue": str(exc), "dataset": None, "sample": None}


@router.get("/points")
def survey_points(west: float = Query(ge=-180, le=180), south: float = Query(ge=-90, le=90),
                  east: float = Query(ge=-180, le=180), north: float = Query(ge=-90, le=90),
                  limit: int = Query(default=500, ge=1, le=2000)):
    try:
        return load_survey().points(limit=limit, bbox=(west, south, east, north))
    except BathymetryError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/nearest")
def nearest_survey_point(latitude: float = Query(ge=-90, le=90), longitude: float = Query(ge=-180, le=180),
                         radius_m: float = Query(default=200, gt=0, le=2000)):
    try:
        return load_survey().nearest(latitude, longitude, radius_m)
    except BathymetryError as exc:
        raise HTTPException(422, str(exc)) from exc
