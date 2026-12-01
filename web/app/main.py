from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import alerts, analyzer
from .api import router
from .config import SCHEDULER_ENABLED, STATIC_DIR, TZ
from .db import init_db

scheduler = None


def start_scheduler():
    global scheduler
    scheduler = BackgroundScheduler(timezone=TZ)
    scheduler.add_job(alerts.job_daily, CronTrigger(hour=23, minute=0, timezone=TZ), id="daily")
    scheduler.add_job(alerts.job_weekly, CronTrigger(day_of_week="sun", hour=20, minute=0, timezone=TZ), id="weekly")
    scheduler.add_job(alerts.job_backup, CronTrigger(hour=3, minute=0, timezone=TZ), id="backup")
    scheduler.add_job(alerts.job_checkin, CronTrigger(minute="*/10", timezone=TZ), id="checkin")
    scheduler.add_job(analyzer.job_analyze, CronTrigger(hour=22, minute=0, timezone=TZ), id="analyze")
    scheduler.start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if SCHEDULER_ENABLED:
        start_scheduler()
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Health", lifespan=lifespan)
app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")
