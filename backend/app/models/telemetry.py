from datetime import date, datetime
from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base


class TelemetryEvent(Base):
    __tablename__ = "telemetry_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_date: Mapped[date] = mapped_column(Date, nullable=False)
    train_no: Mapped[str] = mapped_column(ForeignKey("trains.train_no"), nullable=False)
    station_code: Mapped[str] = mapped_column(ForeignKey("stations.code"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)  # ARRIVAL | DEPARTURE | PASS_THROUGH
    actual_offset_min: Mapped[int] = mapped_column(Integer, nullable=False)
    delay_min: Mapped[int] = mapped_column(Integer, nullable=False)
    cause: Mapped[str | None] = mapped_column(String(100), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("idx_section_lookup", "station_code", "run_date", "recorded_at"),
        Index("idx_train_run", "train_no", "run_date", "id"),
    )