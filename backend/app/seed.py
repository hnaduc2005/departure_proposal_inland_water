from __future__ import annotations

import csv
import json
from pathlib import Path

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from .config import config
from .models import (
    ModelVersion,
    ProviderConfig,
    RiverEdge,
    RiverNode,
    Route,
    RouteWaypoint,
    Station,
    SystemSetting,
    Vessel,
)


FLOOD_WARNING_SOURCE_URL = (
    "https://congbao.chinhphu.vn/van-ban/quyet-dinh-so-05-2020-qd-ttg-30609/29770.htm"
)
FLOOD_WARNING_SOURCE_NOTE = (
    "Quyết định 05/2020/QĐ-TTg, Phụ lục I; ngưỡng báo động lũ, "
    "không phải ngưỡng an toàn chạy tàu."
)

STATIONS = [
    dict(id="tc", code="19803.0", name="Tân Châu", river="Sông Tiền (Mekong)", latitude=10.80062008, longitude=105.2480164, warning_level_1_m=3.5, warning_level_2_m=4.0, warning_level_3_m=4.5, warning_source_url=FLOOD_WARNING_SOURCE_URL, warning_source_note=FLOOD_WARNING_SOURCE_NOTE),
    dict(id="cd", code="39801.0", name="Châu Đốc", river="Sông Hậu (Bassac)", latitude=10.70528030, longitude=105.1335068, warning_level_1_m=3.0, warning_level_2_m=3.5, warning_level_3_m=4.0, warning_source_url=FLOOD_WARNING_SOURCE_URL, warning_source_note=FLOOD_WARNING_SOURCE_NOTE),
    dict(id="vn", code="980601.0", name="Vàm Nao", river="Sông Vàm Nao", latitude=10.57865047, longitude=105.3633728, warning_level_1_m=2.5, warning_level_2_m=2.9, warning_level_3_m=3.3, warning_source_url=FLOOD_WARNING_SOURCE_URL, warning_source_note=FLOOD_WARNING_SOURCE_NOTE),
    dict(id="mt", code="19804.0", name="Mỹ Thuận", river="Sông Tiền", latitude=10.27532005, longitude=105.9263229, warning_level_1_m=1.6, warning_level_2_m=1.7, warning_level_3_m=1.8, warning_source_url=FLOOD_WARNING_SOURCE_URL, warning_source_note=FLOOD_WARNING_SOURCE_NOTE),
    dict(id="ct", code="39803.0", name="Cần Thơ", river="Sông Hậu", latitude=10.05288889, longitude=105.7871389, warning_level_1_m=1.8, warning_level_2_m=1.9, warning_level_3_m=2.0, warning_source_url=FLOOD_WARNING_SOURCE_URL, warning_source_note=FLOOD_WARNING_SOURCE_NOTE),
]

MRC_PUBLIC_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "referer": "https://portal.mrcmekong.org/",
    "user-agent": "NCKH-Inland-Waterway-Research/1.0",
}

MRC_PROVIDERS = [
    ("mrc-tan-chau", "MRC Tân Châu", "c27f981e158745a292dbdb5217f41921", "tc"),
    ("mrc-vam-nao", "MRC Vàm Nao", "c050e7a2cc244f778ed036b272b8a34a", "vn"),
    ("mrc-chau-doc", "MRC Châu Đốc", "b9ac7c5068b54fa6b5ad5b59383467a6", "cd"),
    ("mrc-my-thuan", "MRC Mỹ Thuận", "198f5577f90641f0b885b76070d5fc00", "mt"),
    ("mrc-can-tho", "MRC Cần Thơ", "5c74b82aeece4e8194f06dc61199b9a5", "ct"),
]

VESSEL_REFERENCE_URL = (
    "https://documents1.worldbank.org/curated/en/099111924101028412/pdf/"
    "P179285-55ca4541-af7d-4aa7-8462-30e86b67cff9.pdf"
)
VESSEL_SPEED_SOURCE_URL = (
    "https://documents1.worldbank.org/curated/en/659001594135398778/pdf/"
    "Mekong-Delta-Transport-Infrastructure-Development-Project-"
    "Beneficiary-Impact-Assessment-Consolidated-Report.pdf"
)
MRC_VESSEL_URL = (
    "https://staging.mrcmekong.org/?document_id=01FKR5T6KMGCYMUNW6VJAISYUFWYJZXR5H"
    "&download_document=1&name=Standardization-of-a-vessel-and-waterway-classification-in-the-MRC.pdf#page=66"
)
JICA_VESSEL_URL = "https://openjicareport.jica.go.jp/pdf/12129292_02.pdf#page=106"
VESSEL_SCENARIO_NOTE = (
    "Hồ sơ tham chiếu, không phải hồ sơ đăng kiểm của một tàu cụ thể. "
    "Tốc độ kịch bản được chọn trong khoảng 12–15 km/h của báo cáo World Bank về vận tải ĐBSCL; "
    "không phải tốc độ được công bố riêng cho tàu này. UKC 0,30 m và công thức squat là giả định nghiên cứu. "
    "Nguồn khoảng tốc độ: " + VESSEL_SPEED_SOURCE_URL
)

VESSELS = [
    dict(id="v1", name="Sà lan hàng 1.000 tấn — tham chiếu MRC", vessel_type="Sà lan hàng (phân lớp Việt Nam)",
         capacity_ton=1000, capacity_teu=None, draft_m=3.3, length_m=60, width_m=10, speed_kmh=15,
         minimum_under_keel_clearance_m=0.3, configuration_basis="published_reference", source_url=MRC_VESSEL_URL,
         source_note="MRC (12/2023), Standardization of a vessel and waterway classification in the Mekong River Basin, Bảng 40, tr. 53 (PDF 66), lớp IVa: 1.000 tấn, L=60 m, B=10 m, T=3,30 m. Bảng phân lớp dựa trên tàu đăng ký Việt Nam, dữ liệu nhóm công tác 01/2019; không công bố TEU. " + VESSEL_SCENARIO_NOTE),
    dict(id="v2", name="Sà lan container 1.500 DWT — tham chiếu JICA", vessel_type="Sà lan container (trung bình đội tàu khảo sát)",
         capacity_ton=1500, capacity_teu=73, draft_m=3.6, length_m=60, width_m=11.5, speed_kmh=14,
         minimum_under_keel_clearance_m=0.3, configuration_basis="published_reference", source_url=JICA_VESSEL_URL,
         source_note="JICA (09/2013), Preparatory Survey for Phnom Penh New Port SEZ and Associated Facilities, Final Report, Bảng 3.3-33, tr. 3-80 (PDF phần 02, trang 106): 1.500 DWT, LOA=60 m, B=11,5 m, T=3,6 m, 73 TEU; trung bình sà lan container ghé cảng. " + VESSEL_SCENARIO_NOTE),
    dict(id="v3", name="Sà lan hàng 2.000 tấn — tham chiếu MRC", vessel_type="Sà lan hàng (phân lớp Việt Nam)",
         capacity_ton=2000, capacity_teu=None, draft_m=3.9, length_m=59.5, width_m=11.6, speed_kmh=13,
         minimum_under_keel_clearance_m=0.3, configuration_basis="published_reference", source_url=MRC_VESSEL_URL,
         source_note="MRC (12/2023), Standardization of a vessel and waterway classification in the Mekong River Basin, Bảng 40, tr. 53 (PDF 66), lớp IIIb: 2.000 tấn, L=59,5 m, B=11,6 m, T=3,90 m. Bảng phân lớp dựa trên tàu đăng ký Việt Nam, dữ liệu nhóm công tác 01/2019; không công bố TEU. " + VESSEL_SCENARIO_NOTE),
    dict(id="v4", name="Sà lan container 3.000 DWT — tham chiếu JICA", vessel_type="Sà lan container (tàu thiết kế tham chiếu)",
         capacity_ton=3000, capacity_teu=137, draft_m=3.6, length_m=85, width_m=11.5, speed_kmh=12,
         minimum_under_keel_clearance_m=0.3, configuration_basis="published_reference", source_url=JICA_VESSEL_URL,
         source_note="JICA (09/2013), Preparatory Survey for Phnom Penh New Port SEZ and Associated Facilities, Final Report, Bảng 3.3-33, tr. 3-80 (PDF phần 02, trang 106): 3.000 DWT, LOA=85 m, B=11,5 m, T=3,6 m, 137 TEU. Đây là tàu thiết kế trung bình giữa sà lan hiện hữu và sà lan lớn tương lai, không phải số đo một tàu thực. " + VESSEL_SCENARIO_NOTE),
]

# Only untouched legacy seeded profiles qualify for the sourced replacement.
_LEGACY_VESSEL_DRAFTS = {"v1": 2.6, "v2": 3.0, "v3": 3.8, "v4": 4.0}


ROUTE_PROXY_SOURCE = (
    "backend/data/reference_inputs.json#route_low_water_screening; "
    "MRC Data Portal, chuỗi 15 phút 2018-04-25–2026-08-09"
)
ROUTE_PROXY_NOTE = (
    "Phân vị 5% của mực nước quan trắc hợp lệ tại trạm; waypoint không có "
    "trạm dùng IDW 1/d² nhất quán với baseline không gian. Chỉ là ngưỡng "
    "sàng lọc nghiên cứu, không phải cao độ đáy, độ sâu chạy tàu hoặc thông báo luồng."
)


def _proxy_waypoint(*, minimum_water_level_m: float, **values: object) -> dict:
    return dict(
        **values,
        minimum_water_level_m=minimum_water_level_m,
        constraint_basis="research_proxy",
        constraint_source=ROUTE_PROXY_SOURCE,
        constraint_note=ROUTE_PROXY_NOTE,
    )

OPERATIONAL_CORRIDOR_ROUTE_ID = "r1"

ROUTES = [
    (
        dict(
            id=OPERATIONAL_CORRIDOR_ROUTE_ID,
            name="Hành lang Châu Đốc → Cần Thơ",
            origin="Châu Đốc",
            destination="Cần Thơ",
            distance_km=118,
            active=True,
        ),
        [
            _proxy_waypoint(sequence=1, name="Châu Đốc", latitude=10.70528030, longitude=105.1335068, cumulative_distance_km=0, station_id="cd", minimum_water_level_m=-0.005),
            _proxy_waypoint(sequence=2, name="Cần Thơ", latitude=10.05288889, longitude=105.7871389, cumulative_distance_km=118, station_id="ct", minimum_water_level_m=-0.553),
        ],
    ),
]


def seed_reference_data(db: Session) -> None:
    if not db.get(SystemSetting, 1):
        db.add(SystemSetting(id=1))

    for values in STATIONS:
        if not db.get(Station, values["id"]):
            db.add(Station(**values))

    for values in VESSELS:
        existing = db.get(Vessel, values["id"])
        if existing is None:
            db.add(Vessel(**values))
        elif (existing.configuration_basis == "published_reference"
              and existing.source_url == VESSEL_REFERENCE_URL
              and existing.name.startswith("Hồ sơ tham chiếu sà lan")
              and existing.length_m is None and existing.width_m is None
              and existing.draft_m == _LEGACY_VESSEL_DRAFTS[existing.id]
              and existing.capacity_ton == values["capacity_ton"]
              and existing.capacity_teu == {"v1": 80, "v2": 120, "v3": 160, "v4": 240}[existing.id]
              and existing.speed_kmh == values["speed_kmh"]
              and existing.minimum_under_keel_clearance_m == 0.3):
            for key, value in values.items():
                setattr(existing, key, value)

    db.flush()

    for provider_id, name, series_id, station_id in MRC_PROVIDERS:
        if db.get(ProviderConfig, provider_id):
            continue
        db.add(
            ProviderConfig(
                id=provider_id,
                name=name,
                enabled=False,
                url=(
                    "https://timeseries.api.mrcmekong.org/api/v1/ts/highcharts/"
                    f"{series_id}"
                ),
                method="GET",
                response_format="json",
                records_path="series.0.data",
                station_code_field="station_code",
                timestamp_field="0",
                water_level_field="1",
                source_timezone="UTC",
                water_level_unit="m",
                query_params_json=json.dumps(
                    {
                        "_incremental_start_param": "sd",
                        "_incremental_end_param": "ed",
                        "_incremental_overlap_minutes": 1440,
                    }
                ),
                headers_json=json.dumps(MRC_PUBLIC_HEADERS),
                fixed_station_id=station_id,
                auth_header_name="x-mrc-data-portal-chart-key",
                auth_env_var="MRC_DATA_PORTAL_CHART_KEY",
                timeout_seconds=60,
                verify_tls=True,
            )
        )

    db.flush()

    for route_values, waypoints in ROUTES:
        route = db.get(Route, route_values["id"])
        if not route:
            route = Route(**route_values)
            route.waypoints = [RouteWaypoint(**item) for item in waypoints]
            db.add(route)
            continue

        for key, value in route_values.items():
            if key != "id":
                setattr(route, key, value)

        expected_signature = [
            (item["sequence"], item["station_id"], item["name"], item["cumulative_distance_km"])
            for item in waypoints
        ]
        current_signature = [
            (item.sequence, item.station_id, item.name, item.cumulative_distance_km)
            for item in sorted(route.waypoints, key=lambda item: item.sequence)
        ]
        if current_signature != expected_signature:
            # Upgrade the legacy three-route catalog once. On later starts,
            # keep any operator-entered constraints on these two endpoints.
            db.execute(
                delete(RouteWaypoint).where(RouteWaypoint.route_id == route.id)
            )
            db.flush()
            db.expire(route, ["waypoints"])
            route.waypoints = [RouteWaypoint(**item) for item in waypoints]

    for route in db.scalars(
        select(Route).where(Route.id != OPERATIONAL_CORRIDOR_ROUTE_ID)
    ):
        route.active = False

    models = [
        dict(
            id="baseline_temporal_v1",
            name="Seasonal-trend multi-station baseline",
            kind="TEMPORAL",
            version="1.0.0",
            engine="builtin_seasonal_trend",
            status="operational",
            active=True,
            dataset_version="live_observations",
            input_window_steps=96,
            forecast_horizon_steps=96,
            time_step_minutes=15,
        ),
        dict(
            id="baseline_spatial_v1",
            name="Hydrological inverse-distance baseline",
            kind="SPATIAL",
            version="1.0.0",
            engine="builtin_idw",
            status="operational",
            active=True,
            dataset_version="river_network_csv",
            time_step_minutes=15,
        ),
    ]
    for values in models:
        if not db.get(ModelVersion, values["id"]):
            db.add(ModelVersion(**values))

    db.flush()


def seed_river_network(db: Session, csv_path: Path | None = None) -> tuple[int, int]:
    existing = db.scalar(select(func.count()).select_from(RiverNode)) or 0
    if existing:
        edges = db.scalar(select(func.count()).select_from(RiverEdge)) or 0
        return int(existing), int(edges)

    source_path = csv_path or config.network_csv_path
    if not source_path.exists():
        return 0, 0

    node_batch: list[dict] = []
    edges_to_insert: list[dict] = []
    previous_by_feature: dict[str, tuple[str, int]] = {}

    with source_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        for row in reader:
            if row.get("loai_doi_tuong") != "mang_song":
                continue
            try:
                lat = float(row["vi_do"])
                lng = float(row["kinh_do"])
                sequence = int(row.get("thu_tu_diem") or 0)
            except (TypeError, ValueError, KeyError):
                continue
            feature_id = row.get("ma_doi_tuong") or row.get("ten_doi_tuong") or "unknown"
            part = row.get("phan_hinh_hoc") or "1"
            feature_key = f"{feature_id}:{part}"
            node_id = f"{feature_key}:{sequence}"
            node_batch.append(
                dict(
                    id=node_id,
                    feature_id=feature_id,
                    sequence=sequence,
                    name=row.get("ten_doi_tuong") or "Tuyến sông",
                    river_class=row.get("lop_du_lieu") or "River",
                    latitude=lat,
                    longitude=lng,
                )
            )
            previous = previous_by_feature.get(feature_key)
            if previous and sequence > previous[1]:
                edges_to_insert.append(
                    dict(
                        feature_id=feature_id,
                        source_node_id=previous[0],
                        target_node_id=node_id,
                        length_m=None,
                    )
                )
            previous_by_feature[feature_key] = (node_id, sequence)

            if len(node_batch) >= 2000:
                db.execute(insert(RiverNode), node_batch)
                node_batch.clear()
    if node_batch:
        db.execute(insert(RiverNode), node_batch)
    # Foreign keys are enabled for SQLite. Insert every node before inserting
    # any edge so an edge never points at a target node that is still buffered.
    for offset in range(0, len(edges_to_insert), 2000):
        db.execute(insert(RiverEdge), edges_to_insert[offset : offset + 2000])
    db.flush()

    nodes = db.scalar(select(func.count()).select_from(RiverNode)) or 0
    edges = db.scalar(select(func.count()).select_from(RiverEdge)) or 0
    return int(nodes), int(edges)
