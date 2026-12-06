"""Bounded piecewise-linear survey surface under a vessel-width route strip.

Search radius bounds the support of an interpolation, not the width of the
vessel. Maxima are taken over triangle/strip intersections, retaining measured
shoals inside the strip and excluding unrelated points outside it.
"""
from __future__ import annotations

import hashlib
import math

import numpy as np
from pyproj import Transformer
from scipy.spatial import Delaunay, QhullError, cKDTree


def _clip(polygon, axis, bound, greater):
    if len(polygon) == 0:
        return polygon
    result = []
    previous = polygon[-1]
    previous_inside = previous[axis] >= bound - 1e-8 if greater else previous[axis] <= bound + 1e-8
    for current in polygon:
        inside = current[axis] >= bound - 1e-8 if greater else current[axis] <= bound + 1e-8
        if inside != previous_inside:
            fraction = (bound - previous[axis]) / (current[axis] - previous[axis])
            result.append(previous + fraction * (current - previous))
        if inside:
            result.append(current)
        previous, previous_inside = current, inside
    return np.asarray(result)


class SurveySurface:
    def __init__(self, xy, elevations, *, support_m):
        self.support_m = support_m
        self.xy, inverse = np.unique(np.asarray(xy, dtype=float), axis=0, return_inverse=True)
        self.z = np.full(len(self.xy), -np.inf)
        np.maximum.at(self.z, inverse, elevations)
        self.tin = None
        if len(self.xy) >= 3:
            try:
                self.tin = Delaunay(self.xy)
            except QhullError:
                pass
        if self.tin is None:
            return
        self.corners = self.xy[self.tin.simplices]
        self.centers = self.corners.mean(axis=1)
        self.valid = np.stack([np.linalg.norm(self.corners[:, i] - self.corners[:, (i+1) % 3], axis=1)
                               for i in range(3)], axis=1).max(axis=1) <= 2 * support_m + 1e-6
        self.tree = cKDTree(self.centers)

    def point(self, point):
        if self.tin is None:
            return None
        index = int(self.tin.find_simplex(point))
        if index < 0 or not self.valid[index] or np.linalg.norm(self.corners[index] - point, axis=1).max() > self.support_m + 1e-6:
            return None
        transform = self.tin.transform[index]
        weights = transform[:2] @ (point - transform[2])
        return float(np.r_[weights, 1 - weights.sum()] @ self.z[self.tin.simplices[index]])

    def strip(self, left, right, width_m):
        """Exact linear-TIN maximum in a straight rectangular strip.

        A complete area cover by supported, non-overlapping triangles is
        required. Holes, long triangles and extrapolation stay unavailable.
        """
        if self.tin is None:
            return None
        length = float(np.linalg.norm(right - left))
        if length <= 1e-7:
            return None
        tangent = (right - left) / length
        normal = np.array([-tangent[1], tangent[0]])
        center = (left + right) / 2
        half_diagonal = math.hypot(length / 2, width_m / 2)
        candidates = np.asarray(self.tree.query_ball_point(center, half_diagonal + 2*self.support_m), dtype=int)
        candidates = candidates[self.valid[candidates]]
        delta = self.corners[candidates] - left
        along = delta @ tangent
        across = delta @ normal
        mask = ((along.max(axis=1) >= -1e-7) & (along.min(axis=1) <= length+1e-7)
                & (across.max(axis=1) >= -width_m/2-1e-7) & (across.min(axis=1) <= width_m/2+1e-7))
        area, highest, count = 0., -np.inf, 0
        for i in np.flatnonzero(mask):
            index = candidates[i]
            polygon = np.column_stack((along[i], across[i], self.z[self.tin.simplices[index]]))
            for axis, bound, greater in ((0, 0., True), (0, length, False), (1, -width_m/2, True), (1, width_m/2, False)):
                polygon = _clip(polygon, axis, bound, greater)
                if len(polygon) < 3:
                    break
            if len(polygon) < 3:
                continue
            patch_area = abs(float(np.dot(polygon[:, 0], np.roll(polygon[:, 1], 1))
                                   - np.dot(polygon[:, 1], np.roll(polygon[:, 0], 1)))) / 2
            if patch_area < 1e-8:
                continue
            positions = left + polygon[:, :1]*tangent + polygon[:, 1:2]*normal
            if np.linalg.norm(positions[:, None, :] - self.corners[index], axis=2).max() > self.support_m + 1e-6:
                continue
            area += patch_area
            highest = max(highest, float(polygon[:, 2].max()))
            count += 1
        if area < length * width_m * (1 - 1e-6):
            return None
        return {"elevationM": highest, "triangleCount": count}


_SURFACES: dict[str, SurveySurface] = {}


def sample_corridor(survey, geometry, sample_m, *, width_m, support_m):
    if not math.isfinite(width_m) or width_m <= 0:
        raise ValueError("Thiếu chiều rộng tàu để ghép đáy theo vệt chạy.")
    forward = Transformer.from_crs(4326, 32648, always_xy=True)
    latlon = np.asarray(geometry, dtype=float)
    route_xy = np.column_stack(forward.transform(latlon[:, 1], latlon[:, 0]))
    distances = np.r_[0., np.cumsum(np.linalg.norm(np.diff(route_xy, axis=0), axis=1))]
    centers = np.column_stack([np.interp(sample_m, distances, route_xy[:, i]) for i in (0, 1)])
    key = hashlib.sha256(repr((survey.metadata["version"], geometry, support_m, width_m)).encode()).hexdigest()
    if key not in _SURFACES:
        source_xy = np.column_stack(forward.transform(survey.geographic[:, 0], survey.geographic[:, 1]))
        tree = cKDTree(source_xy)
        nearby = tree.query_ball_point(centers, 2*support_m + width_m/2)
        selected = np.unique(np.concatenate([np.asarray(ids, dtype=int) for ids in nearby]))
        if len(_SURFACES) >= 4:
            _SURFACES.pop(next(iter(_SURFACES)))
        _SURFACES[key] = SurveySurface(source_xy[selected], survey.coordinates[selected, 2], support_m=support_m)
    surface = _SURFACES[key]
    boundaries = np.r_[0., (sample_m[:-1] + sample_m[1:])/2, distances[-1]]
    result = []
    for i, center in enumerate(centers):
        left, right = float(boundaries[i]), float(boundaries[i+1])
        knots = np.r_[left, distances[(distances > left+1e-7) & (distances < right-1e-7)], right]
        pieces = []
        for a, b in zip(knots[:-1], knots[1:]):
            p = np.array([np.interp(a, distances, route_xy[:, j]) for j in (0, 1)])
            q = np.array([np.interp(b, distances, route_xy[:, j]) for j in (0, 1)])
            if b - a > 1e-7:
                pieces.append(surface.strip(p, q, width_m))
        elevation = surface.point(center)
        available = elevation is not None and pieces and all(piece is not None for piece in pieces)
        result.append({"elevationM": elevation if available else None,
            "shallowestElevationM": max(piece["elevationM"] for piece in pieces) if available else None,
            "centerlineElevationM": elevation,
            "supportCount": sum(piece["triangleCount"] for piece in pieces) if available else 0,
            "cellStartKm": left/1000, "cellEndKm": right/1000,
            "recordId": None, "method": "VESSEL_CORRIDOR_TIN"})
    return result
