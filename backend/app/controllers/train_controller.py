import json
from datetime import date
from pathlib import Path
import joblib
import pandas as pd
from fastapi import HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models import RouteSchedule, Station, TelemetryEvent, Train
from app.schemas import BacktestMetricsOut, StationEtaForecast, TrainEtaResponse, TrainOut,StationOut

ARTIFACT_DIR = Path(__file__).resolve().parents[2] / "ml" / "artifacts"
MODEL_PATH = ARTIFACT_DIR / "eta_quantile_bundle.joblib"
METRICS_PATH = ARTIFACT_DIR / "metrics.json"

_MODEL_BUNDLE = joblib.load(MODEL_PATH) if MODEL_PATH.exists() else None


def reload_ml_bundle() -> bool:
    global _MODEL_BUNDLE
    if MODEL_PATH.exists():
        _MODEL_BUNDLE = joblib.load(MODEL_PATH)
        return True
    return False

async def list_all_stations(db: AsyncSession) -> list[StationOut]:
    res = await db.execute(select(Station).order_by(Station.code))
    return [StationOut.model_validate(s) for s in res.scalars().all()]

async def list_all_trains(db: AsyncSession) -> list[TrainOut]:
    res = await db.execute(select(Train).order_by(Train.priority_rank, Train.train_no))
    return [TrainOut.model_validate(t) for t in res.scalars().all()]


async def get_backtest_metrics() -> BacktestMetricsOut:
    if METRICS_PATH.exists():
        with open(METRICS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return BacktestMetricsOut(model_loaded=_MODEL_BUNDLE is not None, **data)

    raise HTTPException(
        status_code=404,
        detail="ML metrics not found. Run `python -m ml.train_quantile` first.",
    )


async def _get_preceding_train_state(
    db: AsyncSession,
    run_date: date,
    train_no: str,
    station_code: str,
    target_arr_min: int,
) -> tuple[float, float, str | None]:
    """
    Checks if another train passed `station_code` within 90 minutes ahead of `train_no`
    and returns (lead_train_delay_min, headway_gap_min, lead_train_no).
    """
    sched_res = await db.execute(
        select(RouteSchedule).where(
            RouteSchedule.station_code == station_code,
            RouteSchedule.train_no != train_no,
        )
    )
    candidates = sched_res.scalars().all()

    best_lead_no: str | None = None
    best_gap = 999.0

    for cand in candidates:
        cand_ref = cand.scheduled_dep_min or cand.scheduled_arr_min
        if cand_ref is None:
            continue
        gap = float(target_arr_min - cand_ref)
        if 0.0 <= gap <= 90.0 and gap < best_gap:
            best_gap = gap
            best_lead_no = cand.train_no

    if not best_lead_no:
        return 0.0, 999.0, None

    ev_res = await db.execute(
        select(TelemetryEvent)
        .where(
            TelemetryEvent.train_no == best_lead_no,
            TelemetryEvent.run_date == run_date,
        )
        .order_by(desc(TelemetryEvent.id))
        .limit(1)
    )
    lead_ev = ev_res.scalar_one_or_none()
    lead_delay = float(lead_ev.delay_min) if lead_ev and lead_ev.delay_min > 0 else 0.0
    return lead_delay, best_gap, best_lead_no


async def get_train_dynamic_eta(
    db: AsyncSession,
    train_no: str,
    run_date: date,
) -> TrainEtaResponse:
    train_res = await db.execute(
        select(Train)
        .options(selectinload(Train.schedules))
        .where(Train.train_no == train_no)
    )
    train = train_res.scalar_one_or_none()
    if not train:
        raise HTTPException(status_code=404, detail=f"Train {train_no} not found")

    station_res = await db.execute(select(Station))
    station_map = {s.code: s for s in station_res.scalars().all()}

    events_res = await db.execute(
        select(TelemetryEvent)
        .where(TelemetryEvent.train_no == train_no, TelemetryEvent.run_date == run_date)
        .order_by(desc(TelemetryEvent.id))
    )
    events = events_res.scalars().all()

    latest_by_station: dict[str, TelemetryEvent] = {}
    for ev in events:
        if ev.station_code not in latest_by_station:
            latest_by_station[ev.station_code] = ev

    latest_event = events[0] if events else None
    current_delay = latest_event.delay_min if latest_event else 0
    last_station = latest_event.station_code if latest_event else None
    active_cause = (latest_event.cause or "") if latest_event else ""
    is_fog_window = 1.0 if "FOG" in active_cause.upper() else 0.0

    last_seq = 0
    for sched in train.schedules:
        if sched.station_code in latest_by_station:
            last_seq = max(last_seq, sched.seq_no)

    running_delay = float(current_delay)
    prev_dist_km = 0
    prev_dep_min = 0
    forecasts: list[StationEtaForecast] = []

    for sched in train.schedules:
        st = station_map.get(sched.station_code)
        st_name = st.name if st else sched.station_code

        if sched.seq_no <= last_seq and sched.station_code in latest_by_station:
            ev = latest_by_station[sched.station_code]
            prev_dist_km = sched.distance_km
            prev_dep_min = sched.scheduled_dep_min or sched.scheduled_arr_min or prev_dep_min
            forecasts.append(
                StationEtaForecast(
                    seq_no=sched.seq_no,
                    station_code=sched.station_code,
                    station_name=st_name,
                    distance_km=sched.distance_km,
                    status="COMPLETED",
                    scheduled_arr_min=sched.scheduled_arr_min,
                    baseline_eta_min=ev.actual_offset_min,
                    predicted_p10_min=ev.actual_offset_min,
                    predicted_p50_min=ev.actual_offset_min,
                    predicted_p90_min=ev.actual_offset_min,
                    predicted_delay_min=ev.delay_min,
                    reasons=[ev.cause] if ev.cause else ["Actual telemetry recorded"],
                )
            )
            continue

        if sched.scheduled_arr_min is None:
            prev_dist_km = sched.distance_km
            prev_dep_min = sched.scheduled_dep_min or 0
            forecasts.append(
                StationEtaForecast(
                    seq_no=sched.seq_no,
                    station_code=sched.station_code,
                    station_name=st_name,
                    distance_km=sched.distance_km,
                    status="UPCOMING",
                    scheduled_arr_min=None,
                    baseline_eta_min=None,
                    predicted_p10_min=None,
                    predicted_p50_min=None,
                    predicted_p90_min=None,
                    predicted_delay_min=int(round(running_delay)),
                    reasons=["Origin station"],
                )
            )
            continue

        baseline_eta = sched.scheduled_arr_min + current_delay
        seg_dist = max(10, sched.distance_km - prev_dist_km)
        seg_time = max(15, sched.scheduled_arr_min - prev_dep_min)
        is_junction = 1.0 if (st and st.is_major_junction) else 0.0

        lead_delay, headway_gap, lead_train_no = await _get_preceding_train_state(
            db=db,
            run_date=run_date,
            train_no=train_no,
            station_code=sched.station_code,
            target_arr_min=sched.scheduled_arr_min,
        )

        reasons: list[str] = []

        if _MODEL_BUNDLE is not None:
            row = pd.DataFrame(
                [
                    {
                        "current_delay_min": running_delay,
                        "segment_dist_km": float(seg_dist),
                        "scheduled_seg_min": float(seg_time),
                        "buffer_slack_min": float(sched.buffer_slack_min),
                        "priority_rank": float(train.priority_rank),
                        "is_major_junction": is_junction,
                        "lead_train_delay_min": lead_delay,
                        "headway_gap_min": headway_gap,
                        "is_fog_or_peak_window": is_fog_window,
                    }
                ]
            )[_MODEL_BUNDLE["feature_columns"]]

            models = _MODEL_BUNDLE["models"]
            raw_p10 = max(0.0, float(models["p10"].predict(row)[0]))
            raw_p50 = max(0.0, float(models["p50"].predict(row)[0]))
            raw_p90 = max(0.0, float(models["p90"].predict(row)[0]))

            # Enforce non-crossing quantiles
            d_p50 = raw_p50
            d_p10 = min(raw_p10, d_p50)
            d_p90 = max(raw_p90, d_p50)

            delta = d_p50 - running_delay
            if delta <= -2.0 and sched.buffer_slack_min > 0:
                reasons.append(f"ML slack recovery (-{int(round(abs(delta)))}m via {sched.buffer_slack_min}m buffer)")
            if lead_delay > 10 and headway_gap < 75:
                reasons.append(f"Headway behind delayed {lead_train_no} (+{int(round(lead_delay))}m delay, {int(headway_gap)}m gap)")
            if is_junction == 1.0 and running_delay > 15:
                reasons.append("Major junction platform re-sequencing risk")
            if is_fog_window == 1.0:
                reasons.append("Fog/caution speed restriction active")
            if not reasons:
                reasons.append("ML quantile forecast: nominal corridor flow")

            running_delay = d_p50
            p10_eta = sched.scheduled_arr_min + int(round(d_p10))
            p50_eta = sched.scheduled_arr_min + int(round(d_p50))
            p90_eta = sched.scheduled_arr_min + int(round(d_p90))
            pred_delay = int(round(d_p50))
        else:
            # Fallback heuristic if .joblib artifact has not been trained yet
            if running_delay > 0 and sched.buffer_slack_min > 0:
                recovery_rate = 0.85 if train.priority_rank == 1 else (0.65 if train.priority_rank == 2 else 0.45)
                recovered = min(running_delay, sched.buffer_slack_min * recovery_rate)
                running_delay -= recovered
                if recovered >= 1:
                    reasons.append(f"Recovered ~{int(round(recovered))}m using timetable buffer slack")
            if not reasons:
                reasons.append("Heuristic fallback (run `python -m ml.train_quantile` to enable ML)")

            pred_delay = int(round(running_delay))
            p50_eta = sched.scheduled_arr_min + pred_delay
            spread = max(3, int(round(0.2 * max(pred_delay, 10))))
            p10_eta = max(sched.scheduled_arr_min, p50_eta - spread)
            p90_eta = p50_eta + spread + 4

        prev_dist_km = sched.distance_km
        prev_dep_min = sched.scheduled_dep_min or sched.scheduled_arr_min

        forecasts.append(
            StationEtaForecast(
                seq_no=sched.seq_no,
                station_code=sched.station_code,
                station_name=st_name,
                distance_km=sched.distance_km,
                status="UPCOMING",
                scheduled_arr_min=sched.scheduled_arr_min,
                baseline_eta_min=baseline_eta,
                predicted_p10_min=p10_eta,
                predicted_p50_min=p50_eta,
                predicted_p90_min=p90_eta,
                predicted_delay_min=pred_delay,
                reasons=reasons,
            )
        )

    return TrainEtaResponse(
        train_no=train.train_no,
        train_name=train.train_name,
        category=train.category,
        priority_rank=train.priority_rank,
        run_date=run_date,
        last_reported_station=last_station,
        current_delay_min=current_delay,
        stops=forecasts,
    )