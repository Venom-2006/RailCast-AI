from datetime import date
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import RouteSchedule, TelemetryEvent, Train
from app.schemas import AffectedTrainSummary


async def propagate_downstream_delays(
    db: AsyncSession,
    run_date: date,
    lead_train_no: str,
    station_code: str,
    lead_delay_min: int,
) -> list[AffectedTrainSummary]:
    """
    Finds trailing trains scheduled through the same station within 90 minutes
    behind the delayed lead train and injects headway ripple delays.
    """
    lead_sched_res = await db.execute(
        select(RouteSchedule).where(
            RouteSchedule.train_no == lead_train_no,
            RouteSchedule.station_code == station_code,
        )
    )
    lead_sched = lead_sched_res.scalar_one_or_none()
    if not lead_sched or lead_delay_min <= 10:
        return []

    lead_ref_min = lead_sched.scheduled_dep_min or lead_sched.scheduled_arr_min or 0

    # Find other trains passing this station shortly after the lead train
    trailing_res = await db.execute(
        select(RouteSchedule, Train)
        .join(Train, RouteSchedule.train_no == Train.train_no)
        .where(
            RouteSchedule.station_code == station_code,
            RouteSchedule.train_no != lead_train_no,
        )
    )

    cascaded: list[AffectedTrainSummary] = []

    for sched, train in trailing_res.all():
        trail_ref_min = sched.scheduled_dep_min or sched.scheduled_arr_min or 0
        headway_gap = trail_ref_min - lead_ref_min

        # Trailing train arrives within 0..90 mins after lead train's scheduled slot
        if 0 <= headway_gap <= 90:
            # Higher priority trains get overtaken less; lower priority trains absorb more ripple
            priority_factor = 0.35 if train.priority_rank == 1 else (0.55 if train.priority_rank == 2 else 0.75)
            ripple_delay = max(5, int((lead_delay_min - headway_gap * 0.3) * priority_factor))

            if ripple_delay <= 0:
                continue

            event = TelemetryEvent(
                run_date=run_date,
                train_no=train.train_no,
                station_code=station_code,
                event_type="ARRIVAL",
                actual_offset_min=trail_ref_min + ripple_delay,
                delay_min=ripple_delay,
                cause=f"CASCADE_BEHIND_{lead_train_no}",
            )
            db.add(event)

            cascaded.append(
                AffectedTrainSummary(
                    train_no=train.train_no,
                    train_name=train.train_name,
                    propagated_delay_min=ripple_delay,
                    reason=f"Headway congestion ({headway_gap}m gap) behind {lead_train_no} at {station_code}",
                )
            )

    if cascaded:
        await db.commit()

    return cascaded