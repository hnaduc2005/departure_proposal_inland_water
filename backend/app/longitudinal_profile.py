from __future__ import annotations

import math
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError, model_validator

from .config import DATA_DIR

PROFILE_DIR = DATA_DIR / "longitudinal_profiles"


class SectionRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chainageKm: FiniteFloat = Field(ge=0)
    points: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=2, max_length=256)

    @model_validator(mode="after")
    def validate_offsets(self):
        offsets = [offset for offset, _ in self.points]
        if offsets[0] >= 0 or offsets[-1] <= 0 or any(a >= b for a, b in zip(offsets, offsets[1:])):
            raise ValueError("Section offsets must strictly increase and span the navigation centerline")
        return self


class SurveyedBed(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    datum: str = Field(min_length=1)
    source: str = Field(min_length=1)
    sections: list[SectionRow] = Field(min_length=2, max_length=600)


class NavigationBridge(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    source: str = Field(min_length=1)
    datum: str = Field(min_length=1)
    chainageKm: FiniteFloat = Field(ge=0)
    deckLengthM: FiniteFloat = Field(gt=0)
    spanWidthM: FiniteFloat = Field(gt=0)
    soffitElevationM: FiniteFloat
    minimumAirGapM: FiniteFloat | None = Field(default=None, ge=0)
    requiredLateralClearanceM: FiniteFloat = Field(default=0, ge=0)
    stopBeforeM: FiniteFloat = Field(default=20, ge=0)
    assumed: bool = False
    assumedFields: list[str] = Field(default_factory=list)
    assumptionNote: str | None = None
    referenceWaterLevelM: FiniteFloat | None = None
    publishedClearanceM: FiniteFloat | None = Field(default=None, gt=0)
    latitude: FiniteFloat | None = None
    longitude: FiniteFloat | None = None


class VesselHeight(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    airDraftM: FiniteFloat = Field(gt=0)
    source: str = Field(min_length=1)


class LongitudinalProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    routeId: str = Field(min_length=1)
    routeLengthKm: FiniteFloat = Field(gt=0)
    routeGeometryVersion: str | None = None
    waterDatum: str = Field(min_length=1)
    waterDatumSource: str = Field(min_length=1)
    bed: SurveyedBed | None = None
    bridges: list[NavigationBridge] = Field(default_factory=list, max_length=100)
    vesselHeights: dict[str, VesselHeight] = Field(default_factory=dict)
    defaultVesselHeight: VesselHeight | None = None

    @model_validator(mode="after")
    def validate_route_geometry(self):
        if self.bed is not None:
            sections = self.bed.sections
            positions = [row.chainageKm for row in sections]
            if (positions[0] != 0 or positions[-1] != self.routeLengthKm
                    or any(a >= b for a, b in zip(positions, positions[1:]))
                    or sum(len(row.points) for row in sections) > 20_000):
                raise ValueError("Sections must cover the route in increasing chainage")
        if len({bridge.id for bridge in self.bridges}) != len(self.bridges):
            raise ValueError("Bridge IDs must be unique")
        for bridge in self.bridges:
            half_length = bridge.deckLengthM / 2000
            if not half_length <= bridge.chainageKm <= self.routeLengthKm - half_length:
                raise ValueError("The full bridge deck must lie on the route")
        return self


def load_longitudinal_profile(route: dict, vessel_id: str, *, directory: Path | None = None) -> tuple[dict | None, str | None]:
    route_id = route["id"]
    if not route_id.isascii() or not route_id.replace("-", "").replace("_", "").isalnum():
        return None, "Mã tuyến không hợp lệ cho hồ sơ mặt cắt."
    path = (PROFILE_DIR if directory is None else directory) / f"{route_id}.json"
    try:
        with path.open("rb") as stream:
            raw = stream.read(2_000_001)
        if len(raw) > 2_000_000:
            return None, "Hồ sơ mặt cắt vượt giới hạn dung lượng."
        document = LongitudinalProfile.model_validate_json(raw)
    except FileNotFoundError:
        return None, None
    except (OSError, ValidationError, ValueError):
        return None, "Hồ sơ mặt cắt không đọc được hoặc sai cấu trúc."
    if document.routeGeometryVersion and not route.get("geometryVersion"):
        return None, None  # A survey-bound profile does not apply to the legacy assumed route.
    if document.routeGeometryVersion and document.routeGeometryVersion != route.get("geometryVersion"):
        return None, "Phiên bản hình học của hồ sơ cầu không khớp tuyến mô phỏng."
    if document.routeId != route_id or not math.isclose(document.routeLengthKm, route["totalLengthKm"], rel_tol=0, abs_tol=1e-6):
        return None, "Lý trình trong hồ sơ mặt cắt không khớp tuyến mô phỏng."
    data = document.model_dump(mode="json", exclude={"vesselHeights"})
    height = document.vesselHeights.get(vessel_id)
    data["vesselHeight"] = height.model_dump() if height else None
    return data, None
