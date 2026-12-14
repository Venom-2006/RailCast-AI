import asyncio
from sqlalchemy import select
from app.db import AsyncSessionLocal, Base, engine
from app.models import RouteSchedule, Station, Train

STATIONS = [
    {"code": "NDLS", "name": "New Delhi", "lat": 28.642892, "lon": 77.219089, "is_major_junction": True},
    {"code": "CNB", "name": "Kanpur Central", "lat": 26.453874, "lon": 80.351166, "is_major_junction": True},
    {"code": "PRYJ", "name": "Prayagraj Jn", "lat": 25.435801, "lon": 81.830444, "is_major_junction": True},
    {"code": "DDU", "name": "Pt. DD Upadhyaya Jn", "lat": 25.280411, "lon": 83.119736, "is_major_junction": True},
    {"code": "GAYA", "name": "Gaya Jn", "lat": 24.803581, "lon": 84.999443, "is_major_junction": False},
    {"code": "HWH", "name": "Howrah Jn", "lat": 22.583889, "lon": 88.342500, "is_major_junction": True},
]

TRAINS = [
    {"train_no": "12302", "train_name": "Howrah Rajdhani Express", "category": "RAJDHANI", "priority_rank": 1},
    {"train_no": "22302", "train_name": "NDLS - HWH Vande Bharat", "category": "VANDE_BHARAT", "priority_rank": 1},
    {"train_no": "12314", "train_name": "Sealdah Rajdhani Express", "category": "RAJDHANI", "priority_rank": 1},
    {"train_no": "12382", "train_name": "Poorva Express", "category": "SUPERFAST", "priority_rank": 2},
]

# Format: (train_no, seq, station_code, dist_km, arr_min, dep_min, buffer_slack_min)
SCHEDULES = [
    # 12302 Howrah Rajdhani (departs NDLS at 0)
    ("12302", 1, "NDLS", 0, None, 0, 0),
    ("12302", 2, "CNB", 440, 290, 295, 12),
    ("12302", 3, "PRYJ", 635, 425, 428, 8),
    ("12302", 4, "DDU", 788, 535, 545, 15),
    ("12302", 5, "GAYA", 991, 680, 683, 10),
    ("12302", 6, "HWH", 1451, 1015, None, 20),

    # 12314 Sealdah Rajdhani (runs 25 mins behind 12302 -> prime candidate for cascade!)
    ("12314", 1, "NDLS", 0, None, 25, 0),
    ("12314", 2, "CNB", 440, 315, 320, 12),
    ("12314", 3, "PRYJ", 635, 450, 453, 8),
    ("12314", 4, "DDU", 788, 560, 570, 15),
    ("12314", 5, "GAYA", 991, 705, 708, 10),
    ("12314", 6, "HWH", 1451, 1045, None, 20),

    # 12382 Poorva Express (runs 50 mins behind 12302, lower priority_rank=2)
    ("12382", 1, "NDLS", 0, None, 50, 0),
    ("12382", 2, "CNB", 440, 360, 368, 10),
    ("12382", 3, "PRYJ", 635, 515, 520, 8),
    ("12382", 4, "DDU", 788, 645, 655, 12),
    ("12382", 5, "GAYA", 991, 815, 820, 8),
    ("12382", 6, "HWH", 1451, 1210, None, 15),

    # 22302 Vande Bharat (earlier morning wave)
    ("22302", 1, "NDLS", 0, None, -180, 0),
    ("22302", 2, "CNB", 440, 85, 88, 10),
    ("22302", 3, "PRYJ", 635, 205, 207, 6),
    ("22302", 4, "DDU", 788, 305, 310, 10),
    ("22302", 5, "GAYA", 991, 440, 442, 8),
    ("22302", 6, "HWH", 1451, 740, None, 15),
]


async def seed():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        for s in STATIONS:
            exists = await db.get(Station, s["code"])
            if not exists:
                db.add(Station(**s))

        for t in TRAINS:
            exists = await db.get(Train, t["train_no"])
            if not exists:
                db.add(Train(**t))

        await db.commit()

        existing_sched = await db.execute(select(RouteSchedule).limit(1))
        if not existing_sched.scalar_one_or_none():
            for row in SCHEDULES:
                db.add(
                    RouteSchedule(
                        train_no=row[0],
                        seq_no=row[1],
                        station_code=row[2],
                        distance_km=row[3],
                        scheduled_arr_min=row[4],
                        scheduled_dep_min=row[5],
                        buffer_slack_min=row[6],
                    )
                )
            await db.commit()

    print("Corridor seeded successfully.")


if __name__ == "__main__":
    asyncio.run(seed())