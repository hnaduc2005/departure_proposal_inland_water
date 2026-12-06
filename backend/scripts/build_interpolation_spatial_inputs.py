"""Package observed river topology and gauge labels without inventing interior stages."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import shapefile
from pyproj import Transformer
from scipy.spatial import cKDTree

from prepare_interpolation_dataset import ANCHORS, STAGE_RANGE_M, TIMEZONE, write_json

STATION_ORDER = ["TAN_CHAU", "CHAU_DOC", "VAM_NAO", "MY_THUAN", "CAN_THO"]
ID_TO_CODE = dict(zip(["tc", "cd", "vn", "mt", "ct"], STATION_ORDER))


def build(root: Path, project: Path):
    processed = project / "backend/data/gnn_supplemental/processed"
    raw = root / "raw" / "hydrorivers_aoi"
    raw.mkdir(exist_ok=True)
    if not (raw / "hydrorivers_graph.npz").exists():
        for path in processed.glob("hydrorivers_5stations_aoi.*"):
            shutil.copy2(path, raw / path.name)
        for filename in ("hydrorivers_graph.npz", "hydrorivers_metadata.json"):
            shutil.copy2(processed / filename, raw / filename)
        catalogue = json.loads((project / "backend/data/gnn_supplemental/sources.json").read_text(encoding="utf-8"))
        source = next(item for item in catalogue["sources"] if item["id"] == "hydrorivers_v10")
        source.pop("local_files", None)
        write_json(raw / "source.json", source)

    with np.load(raw / "hydrorivers_graph.npz", allow_pickle=False) as archive:
        data = {key: archive[key].copy() for key in archive.files}
    graph = nx.Graph()
    reach_ids = data["reach_id"]
    lengths = data["node_features"][:, 0].astype(float) * 1000
    graph.add_nodes_from(range(len(reach_ids)))
    for u, v in data["edge_index"].T:
        graph.add_edge(int(u), int(v), weight=float((lengths[u] + lengths[v]) / 2))
    station_indexes = dict(zip(data["station_id"].tolist(), data["station_nearest_reach_index"].tolist()))
    route = nx.shortest_path(graph, station_indexes["cd"], station_indexes["ct"], weight="weight")
    route = np.asarray(route, dtype=np.int64)
    chainage = np.r_[0., np.cumsum([graph[u][v]["weight"] for u, v in zip(route[:-1], route[1:])])]

    points = pd.read_parquet(root / "normalized" / "bathymetry_2018_all_points.parquet")
    tree = cKDTree(points[["x_utm48n_m", "y_utm48n_m"]].to_numpy())
    transform = Transformer.from_crs(4326, 32648, always_xy=True)
    longitude, latitude = data["midpoint_lonlat"].T
    xy = np.column_stack(transform.transform(longitude, latitude))
    distances, nearest = tree.query(xy)
    bed_present = distances <= 200
    bed = np.where(bed_present, points.bed_elevation_hon_dau_m.to_numpy()[nearest], np.nan)
    support = np.asarray([len(indexes) for indexes in tree.query_ball_point(xy, 200)], dtype=np.int32)
    features = pd.DataFrame(data["node_features"], columns=data["node_feature_names"].tolist())
    # The long-term modelled discharge prior is STATIC, not a measured current.
    features.rename(columns={"long_term_discharge_m3s": "modelled_long_term_discharge_prior_m3s"}, inplace=True)
    features.insert(0, "reach_id", reach_ids)
    features["longitude"], features["latitude"] = longitude, latitude
    features["bed_elevation_nearest_survey_hon_dau_m"] = bed
    features["nearest_survey_distance_m"] = distances
    features["survey_point_count_within_200m"] = support
    features["bed_feature_observed_nearby"] = bed_present
    features["bed_survey_year"] = 2018
    features["gauge_station_code"] = ""
    for station, index in station_indexes.items():
        features.loc[index, "gauge_station_code"] = ID_TO_CODE[station]
    features.to_parquet(root / "spatial" / "river_reach_features_1031.parquet", index=False)

    route_features = features.iloc[route].copy().reset_index(drop=True)
    route_features.insert(0, "route_node_index", np.arange(len(route)))
    route_features["distance_from_upstream_reach_center_m"] = chainage
    route_features["distance_fraction"] = chainage / chainage[-1]
    route_features["stage_label_available_at_this_reach"] = route_features.gauge_station_code.isin(ANCHORS)
    route_features.to_parquet(root / "spatial" / "chau_doc_can_tho_37_reaches.parquet", index=False)
    route_features.to_csv(root / "spatial" / "chau_doc_can_tho_37_reaches.csv", index=False)

    # Reverse edges support message passing under tidal backwater, not a claim
    # that the measured flow direction reverses on every reach.
    directed = data["edge_index"]
    bidirectional = np.hstack((directed, directed[::-1]))
    np.savez_compressed(root / "spatial" / "river_network_1031.npz", reach_id=reach_ids,
        edge_index_source=directed, edge_index_message_passing=bidirectional,
        coordinates_lonlat=data["midpoint_lonlat"], source_static_features=data["node_features"],
        source_static_feature_names=data["node_feature_names"],
        station_codes=np.asarray(STATION_ORDER),
        gauge_reach_index=np.asarray([station_indexes[key] for key in ["tc", "cd", "vn", "mt", "ct"]]),
        bed_nearest_m=bed.astype(np.float32), bed_present=bed_present,
        nearest_survey_distance_m=distances.astype(np.float32), route_reach_index=route)
    path_forward = np.vstack((np.arange(len(route) - 1), np.arange(1, len(route))))
    np.savez_compressed(root / "spatial" / "chau_doc_can_tho_route_graph.npz", reach_id=reach_ids[route],
        source_network_index=route, coordinates_lonlat=data["midpoint_lonlat"][route],
        chainage_proxy_m=chainage, distance_fraction=chainage / chainage[-1],
        edge_index=np.hstack((path_forward, path_forward[::-1])),
        forecast_anchor_node_index=np.asarray([0, len(route) - 1], dtype=np.int64),
        forecast_anchor_station_code=np.asarray(ANCHORS),
        observed_gauge_node_mask=route_features.stage_label_available_at_this_reach.to_numpy(),
        interior_observed_label_mask=np.zeros(len(route), dtype=bool),
        bed_nearest_m=bed[route].astype(np.float32), bed_present=bed_present[route],
        nearest_survey_distance_m=distances[route].astype(np.float32))

    # Preserve source lines as MultiLineString: do not quietly join endpoints,
    # fabricate a detailed centreline, or call this a surveyed navigation route.
    selected = set(reach_ids[route].tolist())
    geometries = []
    with shapefile.Reader(str(raw / "hydrorivers_5stations_aoi.shp")) as reader:
        for row in reader.iterShapeRecords():
            if row.record.as_dict()["HYRIV_ID"] in selected:
                geometries.append(row.shape.__geo_interface__)
    geojson = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": geometry,
        "properties": {"source": "HydroRIVERS v1.0", "role": "research_river_geometry", "surveyed_navigation_centerline": False}}
        for geometry in geometries]}
    write_json(root / "spatial" / "chau_doc_can_tho_source_reaches.geojson", geojson)

    water = pd.read_parquet(root / "normalized" / "water_levels_all_sources.parquet")
    fresh = (water.source_id == "mrc_api_20261120").any()
    water = water.loc[water.source_id == ("mrc_api_20261120" if fresh else "project_historical_water_level")].copy()
    conflicts = water.groupby(["timestamp_local", "station_code"]).water_level_m.nunique(dropna=True)
    conflict_keys = conflicts[conflicts > 1].index
    water = water.loc[~pd.MultiIndex.from_frame(water[["timestamp_local", "station_code"]]).isin(conflict_keys)]
    water = water.loc[water.water_level_m.between(*STAGE_RANGE_M) & (water.timestamp_local.dt.minute % 15 == 0)
                      & (water.timestamp_local.dt.second == 0)]
    with np.load(root / "training" / "lstm2_water_15min.npz", allow_pickle=False) as temporal:
        timestamps = temporal["timestamps_utc_ns"].copy()
    index = pd.to_datetime(timestamps, unit="ns", utc=True).tz_convert(TIMEZONE).tz_localize(None)
    pivot = water.drop_duplicates(["timestamp_local", "station_code"]).pivot(index="timestamp_local", columns="station_code", values="water_level_m")
    labels = pivot.reindex(index=index, columns=STATION_ORDER).to_numpy(dtype=np.float32)
    np.savez_compressed(root / "training" / "network5_observed_gauge_labels_15min.npz", timestamps_utc_ns=timestamps,
        station_codes=np.asarray(STATION_ORDER), levels_m=labels, observed=np.isfinite(labels),
        station_reach_index=np.asarray([station_indexes[key] for key in ["tc", "cd", "vn", "mt", "ct"]]))
    station_table = pd.read_csv(root / "raw" / "mrc_river_geometry.csv")
    station_table = station_table.loc[station_table.loai_doi_tuong == "tram_nghien_cuu"].copy()
    station_table.to_csv(root / "spatial" / "gauge_locations_original.csv", index=False)
    summary = {"source": "HydroRIVERS v1.0 Asia, existing source-preserving project AOI clip",
        "source_url": "https://www.hydrosheds.org/products/hydrorivers",
        "reaches": len(reach_ids), "source_edges": directed.shape[1], "route_reaches": len(route),
        "route_distance_proxy_m": float(chainage[-1]), "route_has_observed_interior_gauges": False,
        "gauge_to_reach_distance_m": {ID_TO_CODE[key]: round(float(distance) * 1000, 3)
            for key, distance in zip(data["station_id"].tolist(), data["station_to_reach_distance_km"])},
        "route_bed_neighbourhood_coverage": int(bed_present[route].sum()),
        "bed_neighbourhood_radius_m": 200, "raw_velocity_timeseries_available": False,
        "common_stage_datum_verified": False, "spatial_supervised_interior_labels": 0,
        "time_verified_stage_label_stations": ANCHORS if fresh else [],
        "caveats": ["HydroRIVERS is a drainage tree at approximately 500 m source resolution and simplifies delta distributaries.",
                    "Chainage is a graph-distance proxy between reach centres, not a surveyed navigation chainage.",
                    "Bed feature is a nearby historical point, not the shallowest bed or a complete cross-section.",
                    "MRC vector geometry is also retained; its extracted network has disconnected pieces and was not silently repaired.",
                    "Three auxiliary gauges are on the broader basin network; they are not observed interior stages on this route.",
                    "With fresh two-station MRC input, the other three label columns remain masked; their legacy naive timestamps are not assumed aligned."]}
    write_json(root / "quality" / "spatial_readiness.json", summary)
    print(json.dumps(summary, ensure_ascii=True), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    build(args.bundle.resolve(), args.project_root.resolve())


if __name__ == "__main__":
    main()
