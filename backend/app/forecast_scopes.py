"""Independent model selections for five-station monitoring and route simulation."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .lstm2_route_runtime import ENGINE_NAME as TWO_STATION_ENGINE
from .models import ModelVersion


def monitoring_model(db: Session) -> ModelVersion | None:
    return db.scalar(select(ModelVersion).where(
        ModelVersion.kind.in_(("TEMPORAL", "SPATIOTEMPORAL")),
        ModelVersion.engine != TWO_STATION_ENGINE,
        ModelVersion.active.is_(True), ModelVersion.status == "operational",
    ).order_by((ModelVersion.kind == "SPATIOTEMPORAL").desc(), ModelVersion.updated_at.desc()))


def simulation_model(db: Session) -> ModelVersion | None:
    model = db.scalar(select(ModelVersion).where(
        ModelVersion.engine == TWO_STATION_ENGINE, ModelVersion.active.is_(True),
        ModelVersion.status == "operational",
    ).order_by(ModelVersion.updated_at.desc()))
    if model:
        return model
    # Preserve standalone legacy installations without a registered route runtime.
    # A missing/inactive registered two-station runtime must never fall back to five gauges.
    if db.scalar(select(ModelVersion.id).where(ModelVersion.engine == TWO_STATION_ENGINE).limit(1)):
        return None
    return monitoring_model(db)
