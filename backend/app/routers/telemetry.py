from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.sim_controller import record_telemetry_event
from app.db import get_db
from app.schemas import TelemetryIn, TelemetryOut

router = APIRouter(prefix="/api/telemetry", tags=["Telemetry"])


@router.post("/event", response_model=TelemetryOut)
async def ingest_event(payload: TelemetryIn, db: AsyncSession = Depends(get_db)):
    return await record_telemetry_event(db=db, payload=payload)