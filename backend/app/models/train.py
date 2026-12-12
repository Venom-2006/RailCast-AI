from sqlalchemy import ForeignKey, Index, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db import Base


class Train(Base):
    __tablename__ = "trains"

    train_no: Mapped[str] = mapped_column(String(10), primary_key=True)
    train_name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    priority_rank: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1 = highest priority

    schedules: Mapped[list["RouteSchedule"]] = relationship(
        back_populates="train",
        cascade="all, delete-orphan",
        order_by="RouteSchedule.seq_no",
    )


class RouteSchedule(Base):
    __tablename__ = "route_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    train_no: Mapped[str] = mapped_column(ForeignKey("trains.train_no"), nullable=False)
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False)
    station_code: Mapped[str] = mapped_column(ForeignKey("stations.code"), nullable=False)
    distance_km: Mapped[int] = mapped_column(Integer, nullable=False)
    scheduled_arr_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scheduled_dep_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    buffer_slack_min: Mapped[int] = mapped_column(Integer, default=0)

    train: Mapped["Train"] = relationship(back_populates="schedules")

    __table_args__ = (
        Index("idx_train_seq", "train_no", "seq_no"),
        Index("idx_station_arr", "station_code", "scheduled_arr_min"),
    )

    