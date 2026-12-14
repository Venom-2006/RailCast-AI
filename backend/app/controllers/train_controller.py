from datetime import date
from fastapi import HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models import Station, TelemetryEvent, Train
from app.schemas import StationEtaForecast, TrainEtaResponse, TrainOut


async def list_all_trains(db: AsyncSession) -> list[TrainOut]:
    res = await db.execute(select(Train).order_by(Train.priority_rank, Train.train_no))
    return [TrainOut.model_validate(t) for t in res.scalars().all()]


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

    # Determine sequence index of last reported station
    last_seq = 0
    for sched in train.schedules:
        if sched.station_code in latest_by_station:
            last_seq = max(last_seq, sched.seq_no)

    running_delay = float(current_delay)
    forecasts: list[StationEtaForecast] = []

    for sched in train.schedules:
        st = station_map.get(sched.station_code)
        st_name = st.name if st else sched.station_code

        if sched.seq_no <= last_seq and sched.station_code in latest_by_station:
            ev = latest_by_station[sched.station_code]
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

        # Upcoming stop calculation
        if sched.scheduled_arr_min is None:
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

        # 1. Naive Baseline: scheduled_arr + current_delay (no recovery, no congestion)
        baseline_eta = sched.scheduled_arr_min + current_delay

        # 2. Heuristic Sectional Model (replaceable with LightGBM quantile predictor in Phase 2)
        reasons: list[str] = []
        if running_delay > 0 and sched.buffer_slack_min > 0:
            recovery_rate = 0.85 if train.priority_rank == 1 else (0.65 if train.priority_rank == 2 else 0.45)
            recovered = min(running_delay, sched.buffer_slack_min * recovery_rate)
            running_delay -= recovered
            if recovered >= 1:
                reasons.append(f"Recovered ~{int(round(recovered))}m using timetable buffer slack")

        if st and st.is_major_junction and running_delay > 15:
            junction_penalty = 3.0 if train.priority_rank == 1 else 7.0
            running_delay += junction_penalty
            reasons.append(f"Major junction platform re-sequencing (+{int(junction_penalty)}m)")

        if not reasons:
            reasons.append("Nominal sectional run speed" if running_delay == 0 else "Carrying upstream delay")

        pred_delay = int(round(running_delay))
        p50_eta = sched.scheduled_arr_min + pred_delay
        spread = max(3, int(round(0.2 * max(pred_delay, 10))))

        forecasts.append(
            StationEtaForecast(
                seq_no=sched.seq_no,
                station_code=sched.station_code,
                station_name=st_name,
                distance_km=sched.distance_km,
                status="UPCOMING",
                scheduled_arr_min=sched.scheduled_arr_min,
                baseline_eta_min=baseline_eta,
                predicted_p10_min=max(sched.scheduled_arr_min, p50_eta - spread),
                predicted_p50_min=p50_eta,
                predicted_p90_min=p50_eta + spread + 4,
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