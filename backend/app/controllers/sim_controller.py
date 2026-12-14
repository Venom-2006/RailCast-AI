from datetime import date
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.cascade_controller import propagate_downstream_delays
from app.models import RouteSchedule, TelemetryEvent
from app.schemas import DisruptionRequest, DisruptionResponse, TelemetryIn, TelemetryOut


async def record_telemetry_event(db: AsyncSession, payload: TelemetryIn) -> TelemetryOut:
    event = TelemetryEvent(**payload.model_dump())
    db.add(event)
    await db.commit()
    await db.refresh(event)

    await propagate_downstream_delays(
        db=db,
        run_date=payload.run_date,
        lead_train_no=payload.train_no,
        station_code=payload.station_code,
        lead_delay_min=payload.delay_min,
    )
    return TelemetryOut.model_validate(event)


async def inject_corridor_disruption(
    db: AsyncSession,
    req: DisruptionRequest,
) -> DisruptionResponse:
    sched_res = await db.execute(
        select(RouteSchedule).where(
            RouteSchedule.train_no == req.lead_train_no,
            RouteSchedule.station_code == req.station_code,
        )
    )
    sched = sched_res.scalar_one_or_none()
    if not sched:
        raise HTTPException(
            status_code=404,
            detail=f"Station {req.station_code} not found on route for train {req.lead_train_no}",
        )

    base_offset = sched.scheduled_dep_min or sched.scheduled_arr_min or 0
    lead_event = TelemetryEvent(
        run_date=req.run_date,
        train_no=req.lead_train_no,
        station_code=req.station_code,
        event_type="DEPARTURE",
        actual_offset_min=base_offset + req.added_delay_min,
        delay_min=req.added_delay_min,
        cause=req.cause,
    )
    db.add(lead_event)
    await db.commit()
    await db.refresh(lead_event)

    cascaded = await propagate_downstream_delays(
        db=db,
        run_date=req.run_date,
        lead_train_no=req.lead_train_no,
        station_code=req.station_code,
        lead_delay_min=req.added_delay_min,
    )

    return DisruptionResponse(
        lead_event=TelemetryOut.model_validate(lead_event),
        cascaded_trains=cascaded,
    )


async def reset_run_telemetry(db: AsyncSession, run_date: date) -> int:
    result = await db.execute(
        delete(TelemetryEvent).where(TelemetryEvent.run_date == run_date)
    )
    await db.commit()
    return result.rowcount or 0