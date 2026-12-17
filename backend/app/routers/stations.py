from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.train_controller import list_all_stations
from app.db import get_db
from app.schemas import StationOut

router = APIRouter(prefix="/api/stations", tags=["Stations"])


@router.get("", response_model=list[StationOut])
async def get_stations(db: AsyncSession = Depends(get_db)):
    return await list_all_stations(db)