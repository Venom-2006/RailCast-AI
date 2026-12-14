from datetime import date
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.sim_controller import inject_corridor_disruption, reset_run_telemetry
from app.db import get_db
from app.schemas import DisruptionRequest, DisruptionResponse

router = APIRouter(prefix="/api/sim", tags=["Disruption Simulator"])


@router.post("/disrupt", response_model=DisruptionResponse)
async def simulate_disruption(req: DisruptionRequest, db: AsyncSession = Depends(get_db)):
    return await inject_corridor_disruption(db=db, req=req)


@router.delete("/reset")
async def reset_simulation(
    run_date: date = Query(default_factory=date.today),
    db: AsyncSession = Depends(get_db),
):
    deleted_count = await reset_run_telemetry(db=db, run_date=run_date)
    return {"status": "cleared", "deleted_events": deleted_count}