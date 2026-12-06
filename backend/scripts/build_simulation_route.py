"""Build an auditable reference route; never bridge gaps in source polylines.

Run with the data-tooling environment (networkx, shapely, pyproj, pyshp).
The application only needs the generated JSON and reads bed data separately.
"""
from pathlib import Path
import hashlib
import json

import networkx as nx
import numpy as np
import shapefile
from pyproj import Transformer
from shapely.geometry import LineString, Point
from shapely.ops import substring

ROOT = Path(__file__).resolve().parents[2]


def build():
    folder = ROOT / "backend/data/gnn_supplemental/processed"
    with np.load(folder / "hydrorivers_graph.npz", allow_pickle=False) as data:
        graph = nx.Graph()
        lengths = data["node_features"][:, 0].astype(float)
        for u, v in data["edge_index"].T:
            graph.add_edge(int(u), int(v), weight=float(lengths[u] + lengths[v]) / 2)
        stations = dict(zip(data["station_id"].tolist(), data["station_nearest_reach_index"].tolist()))
        indexes = nx.shortest_path(graph, stations["cd"], stations["ct"], weight="weight")
        ids = [int(data["reach_id"][i]) for i in indexes]
    lines = {}
    forward = Transformer.from_crs(4326, 32648, always_xy=True)
    reverse = Transformer.from_crs(32648, 4326, always_xy=True)
    with shapefile.Reader(str(folder / "hydrorivers_5stations_aoi.shp")) as reader:
        for row in reader.iterShapeRecords():
            reach_id = int(row.record.as_dict()["HYRIV_ID"])
            if reach_id in ids:
                if len(row.shape.parts) != 1:
                    raise ValueError(f"Multipart reach {reach_id}; inspect manually")
                xy = np.asarray(row.shape.points)
                lines[reach_id] = np.column_stack(forward.transform(*xy.T))
    anchors = {"cd": (105.1335068, 10.70528030), "ct": (105.7871389, 10.05288889)}
    projections, snap_distances = {}, {}
    for key, lonlat in anchors.items():
        gauge = Point(forward.transform(*lonlat))
        reach = min(lines, key=lambda i: LineString(lines[i]).distance(gauge))
        line = LineString(lines[reach])
        distance = line.project(gauge)
        projection = line.interpolate(distance)
        snap_distances[key] = line.distance(gauge)
        projections[key] = tuple(projection.coords[0])
        # Split the real segment at its projection without adding a gauge-to-river connector.
        parts = [substring(line, 0, distance), substring(line, distance, line.length)]
        lines[reach] = np.asarray([p for part in parts for p in part.coords])
    vertices = nx.Graph()
    for reach_id, points in lines.items():
        for left, right in zip(points[:-1], points[1:]):
            if np.linalg.norm(right - left) > 0:
                vertices.add_edge(tuple(left), tuple(right), weight=float(np.linalg.norm(right - left)), reach=reach_id)
    # Shared source vertices must connect exactly. No snapping or invented gap joins.
    ordered = nx.shortest_path(vertices, projections["cd"], projections["ct"], weight="weight")
    trimmed = LineString(ordered)
    ids = list(dict.fromkeys(vertices[u][v]["reach"] for u, v in zip(ordered[:-1], ordered[1:])))
    lon, lat = reverse.transform(*np.asarray(trimmed.coords).T)
    geometry = [[float(y), float(x)] for x, y in zip(lon, lat)]
    document = {
        "routeId": "r1", "geometrySource": "HydroRIVERS v1.0",
        "sourceUrl": "https://www.hydrosheds.org/products/hydrorivers",
        "license": "CC BY 4.0", "surveyedNavigationCenterline": False,
        "note": "Reference drainage network (~500 m); delta branches are simplified. Endpoints are projections of gauges onto this reference, not surveyed channel markers.",
        "reachIds": ids, "lengthKm": trimmed.length / 1000,
        "gaugeSnapDistanceM": snap_distances,
        "geometry": geometry,
    }
    document["version"] = hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()[:16]
    output = ROOT / "backend/data/survey_routes/r1.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"file": str(output), "lengthKm": document["lengthKm"], "vertices": len(geometry), "gaugeSnapDistanceM": document["gaugeSnapDistanceM"]}))


if __name__ == "__main__":
    build()
