from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, Field


class TrainOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    train_no: str
    train_name: str
    category: str
    priority_rank: int


class TelemetryIn(BaseModel):
    run_date: date
    train_no: str
    station_code: str
    event_type: str = Field(default="DEPARTURE", pattern="^(ARRIVAL|DEPARTURE|PASS_THROUGH)$")
    actual_offset_min: int
    delay_min: int
    cause: str | None = None


class TelemetryOut(TelemetryIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    recorded_at: datetime


class StationEtaForecast(BaseModel):
    seq_no: int
    station_code: str
    station_name: str
    distance_km: int
    status: str  # COMPLETED | UPCOMING
    scheduled_arr_min: int | None
    baseline_eta_min: int | None
    predicted_p10_min: int | None
    predicted_p50_min: int | None
    predicted_p90_min: int | None
    predicted_delay_min: int | None
    reasons: list[str]


class TrainEtaResponse(BaseModel):
    train_no: str
    train_name: str
    category: str
    priority_rank: int
    run_date: date
    last_reported_station: str | None
    current_delay_min: int
    stops: list[StationEtaForecast]


class DisruptionRequest(BaseModel):
    run_date: date
    lead_train_no: str
    station_code: str
    added_delay_min: int = Field(gt=0, le=600)
    cause: str = "SIGNAL_FAILURE"


class AffectedTrainSummary(BaseModel):
    train_no: str
    train_name: str
    propagated_delay_min: int
    reason: str


class DisruptionResponse(BaseModel):
    lead_event: TelemetryOut
    cascaded_trains: list[AffectedTrainSummary]

class BacktestMetricsOut(BaseModel):
    model_loaded: bool
    test_samples: int
    baseline_mae_min: float
    baseline_rmse_min: float
    ml_p50_mae_min: float
    ml_p50_rmse_min: float
    mae_improvement_pct: float
    interval_coverage_pct: float
    feature_importances: dict[str, float]    


class StationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    lat: float
    lon: float
    is_major_junction: bool    