"""Keep archived exogenous models and data outside the operational pipeline."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import config
from .models import ModelVersion

CORE_ENGINES = ("builtin_seasonal_trend", "keras_lstm_numpy", "builtin_idw", "route_gnn_v2")
POLICY_REASON = (
    "Mô hình này dùng đầu vào ngoại lai đã loại khỏi luồng chạy. "
    "Giữ artifact để đối chiếu; cần huấn luyện lại với bộ đầu vào mới trước khi sử dụng."
)


def core_model_allowed(engine: str) -> bool:
    return not config.core_data_only or engine in CORE_ENGINES


def enforce_core_model_policy(db: Session) -> None:
    if not config.core_data_only:
        return
    models = list(db.scalars(select(ModelVersion)))
    for model in models:
        if not core_model_allowed(model.engine):
            model.active = False
    temporal = [m for m in models if m.kind == "TEMPORAL" and m.engine in CORE_ENGINES
                and m.status == "operational"]
    if temporal and not any(m.active for m in temporal):
        # Prefer an already validated water-level LSTM over the baseline.
        temporal.sort(key=lambda m: (m.engine == "keras_lstm_numpy", m.created_at), reverse=True)
        temporal[0].active = True
    db.flush()


def policy_summary() -> dict:
    return {
        "mode": "core_only" if config.core_data_only else "legacy",
        "retained": ["water_level", "station_coordinates", "river_coordinates", "route_coordinates"],
        "excluded": ["rainfall", "tide", "meteorology", "external_terrain", "external_hydrography"],
        "archives_preserved": True,
        "simulation_storage": "separate_scenarios",
    }


def forecast_query():
    from .models import ForecastRun
    query = select(ForecastRun).where(ForecastRun.status.in_(["completed", "partial"]))
    if config.core_data_only:
        query = query.join(ModelVersion, ForecastRun.model_id == ModelVersion.id).where(ModelVersion.engine.in_(CORE_ENGINES))
    return query
