"""Bounded TIN reconstruction for visual inspection, separate from UKC inputs."""
from __future__ import annotations

from copy import deepcopy
from threading import RLock

import numpy as np
from pyproj import Transformer
from scipy.spatial import Delaunay, QhullError, cKDTree

from .bathymetry import BathymetryError, load_survey

_CACHE: dict[tuple, dict] = {}
_LOCK = RLock()


def reconstruct(survey, geometry, *, along_step_m=250., half_width_m=1000., lateral_step_m=50., support_m=300., max_edge_m=500.) -> dict:
    forward = Transformer.from_crs(4326, 32648, always_xy=True)
    latlon = np.asarray(geometry, dtype=float)
    route_xy = np.column_stack(forward.transform(latlon[:, 1], latlon[:, 0]))
    chainage = np.r_[0., np.cumsum(np.linalg.norm(np.diff(route_xy, axis=0), axis=1))]
    if len(chainage) < 2 or np.any(np.diff(chainage) <= 0):
        raise ValueError("Không có hình học tuyến hợp lệ để dựng mặt cắt")
    length = chainage[-1]
    distances = np.r_[np.arange(0., length - 1e-6, along_step_m), length]
    offsets = np.arange(-half_width_m, half_width_m + lateral_step_m / 2, lateral_step_m)
    centers = np.column_stack([np.interp(distances, chainage, route_xy[:, i]) for i in (0, 1)])
    before = np.column_stack([np.interp(np.maximum(0, distances - 50), chainage, route_xy[:, i]) for i in (0, 1)])
    after = np.column_stack([np.interp(np.minimum(length, distances + 50), chainage, route_xy[:, i]) for i in (0, 1)])
    tangents = after - before
    tangents /= np.linalg.norm(tangents, axis=1)[:, None]
    normals = np.column_stack((-tangents[:, 1], tangents[:, 0]))
    queries = (centers[:, None, :] + normals[:, None, :] * offsets[None, :, None]).reshape(-1, 2)
    source_xy = np.column_stack(forward.transform(survey.geographic[:, 0], survey.geographic[:, 1]))
    tree = cKDTree(source_xy)
    nearby = tree.query_ball_point(centers, half_width_m + support_m + along_step_m / 2)
    selected = np.unique(np.concatenate([np.asarray(row, dtype=int) for row in nearby]))
    values = np.full(len(queries), np.nan)
    if len(selected) >= 3:
        # Duplicate XYs keep the shallower measured elevation, never an invented average.
        vertices, inverse = np.unique(source_xy[selected], axis=0, return_inverse=True)
        z = np.full(len(vertices), -np.inf)
        np.maximum.at(z, inverse, survey.coordinates[selected, 2])
        try:
            tin = Delaunay(vertices)
            simplex = tin.find_simplex(queries)
            valid = simplex >= 0
            indexes = np.flatnonzero(valid)
            triangles = tin.simplices[simplex[indexes]]
            corners = vertices[triangles]
            supports = np.linalg.norm(corners - queries[indexes, None, :], axis=2).max(axis=1)
            edges = np.stack([np.linalg.norm(corners[:, i] - corners[:, (i + 1) % 3], axis=1) for i in range(3)], axis=1).max(axis=1)
            supported = (supports <= support_m) & (edges <= max_edge_m)
            indexes = indexes[supported]
            triangles = triangles[supported]
            transform = tin.transform[simplex[indexes]]
            first = np.einsum('nij,nj->ni', transform[:, :2], queries[indexes] - transform[:, 2])
            weights = np.column_stack((first, 1 - first.sum(axis=1)))
            values[indexes] = np.sum(z[triangles] * weights, axis=1)
        except QhullError:
            pass  # Collinear soundings cannot establish a transverse surface.
    rows = values.reshape(len(distances), len(offsets))

    # Source points are projected onto the actual reference segments for visible provenance.
    point_xy = source_xy[selected]
    best = np.full(len(selected), np.inf)
    point_chainage = np.zeros(len(selected))
    point_offset = np.zeros(len(selected))
    for i, (left, right) in enumerate(zip(route_xy[:-1], route_xy[1:])):
        delta = right - left
        segment_length = np.linalg.norm(delta)
        t = ((point_xy - left) @ delta) / segment_length ** 2
        clipped = np.clip(t, 0, 1)
        relative = point_xy - (left + clipped[:, None] * delta)
        distance = np.linalg.norm(relative, axis=1)
        mask = distance < best
        best[mask] = distance[mask]
        point_chainage[mask] = chainage[i] + clipped[mask] * segment_length
        point_offset[mask] = (delta[0] * relative[mask, 1] - delta[1] * relative[mask, 0]) / segment_length
    stride = max(1, int(np.ceil(len(selected) / 8000)))
    source_points = [[float(point_chainage[i] / 1000), float(point_offset[i]), float(survey.coordinates[idx, 2]), int(survey.record_ids[idx])]
                     for i, idx in enumerate(selected) if i % stride == 0 and abs(point_offset[i]) <= half_width_m]
    supported_count = int(np.isfinite(values).sum())
    return {"datum": survey.source.vertical_datum, "source": survey.source.name,
            "sourceUrl": survey.source.source_url, "surveyYear": survey.source.survey_year,
            "method": "BOUNDED_LINEAR_TIN", "usedInAssessment": False,
            "alongStepM": along_step_m, "lateralStepM": lateral_step_m,
            "supportRadiusM": support_m, "maximumTriangleEdgeM": max_edge_m,
            "offsetsM": offsets.tolist(), "sourcePointCount": int(len(selected)),
            "displayedSourcePoints": source_points,
            "supportedCellCount": supported_count, "totalCellCount": len(values),
            "coveragePercent": supported_count / len(values) * 100,
            "sections": [{"chainageKm": float(distance / 1000),
                          "elevationsM": [float(z) if np.isfinite(z) else None for z in row]}
                         for distance, row in zip(distances, rows)],
            "notice": "Mặt cắt tái dựng từ điểm đo 2018 bằng TIN trong vùng được hỗ trợ; không ngoại suy qua khoảng trống, không thay thế mặt cắt đo đạc hoặc đáy đánh giá UKC."}


def load_reconstructed_sections(route: dict) -> tuple[dict | None, str | None]:
    if not route.get("surveyIntegration", {}).get("available"):
        return None, None
    try:
        survey = load_survey()
        key = (route["assumptionVersion"], survey.metadata["version"], "bounded-tin-v1")
        with _LOCK:
            if key not in _CACHE:
                result = reconstruct(survey, route["geometry"])
                _CACHE.clear()
                _CACHE[key] = result
            return deepcopy(_CACHE[key]), None
    except (BathymetryError, ValueError, RuntimeError) as exc:
        return None, f"Không dựng được mặt cắt từ điểm đo: {exc}"
