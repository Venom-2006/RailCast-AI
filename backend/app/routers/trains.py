from datetime import date
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.train_controller import (
    get_backtest_metrics,
    get_train_dynamic_eta,
    list_all_trains,
)
from app.db import get_db
from app.schemas import BacktestMetricsOut, TrainEtaResponse, TrainOut

router = APIRouter(prefix="/api/trains", tags=["Trains & ETA"])


@router.get("", response_model=list[TrainOut])
async def get_trains(db: AsyncSession = Depends(get_db)):
    return await list_all_trains(db)


@router.get("/backtest", response_model=BacktestMetricsOut)
async def get_model_backtest():
    return await get_backtest_metrics()


@router.get("/{train_no}/eta", response_model=TrainEtaResponse)
async def get_eta_forecast(
    train_no: str,
    run_date: date = Query(default_factory=date.today),
    db: AsyncSession = Depends(get_db),
):
    return await get_train_dynamic_eta(db=db, train_no=train_no, run_date=run_date)