from sqlalchemy import Boolean ,Numeric,String 
from sqlalchemy.orm import Mapped,  mapped_column
from app.db import Base 

class Station(Base):
    __tablename__ ="stations"

    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    lat: Mapped[float] = mapped_column(Numeric(9, 6), nullable=False)
    lon: Mapped[float] = mapped_column(Numeric(9, 6), nullable=False)
    is_major_junction: Mapped[bool] = mapped_column(Boolean, default=False)