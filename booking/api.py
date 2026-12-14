"""A local single-operator schedule shared by browser tabs."""

import sqlite3
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Path as RoutePath
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .calendar import Change, Conflict, Move, NewBooking, ROOT, Schedule, now_msk

BookingID = Annotated[int, RoutePath(ge=1, le=9_007_199_254_740_991)]


def create_app(database: Path = ROOT / "data" / "schedule.db", clock=now_msk) -> FastAPI:
    app = FastAPI(title="Prosvet · studio calendar")
    store = Schedule(database, clock)
    web = ROOT / "docs"

    @app.exception_handler(Conflict)
    async def conflict(_request, exc):
        return JSONResponse({"error": str(exc)}, status_code=409)

    @app.exception_handler(LookupError)
    async def missing(_request, _exc):
        return JSONResponse({"error": "not_found"}, status_code=404)

    @app.exception_handler(sqlite3.OperationalError)
    async def busy(_request, _exc):
        return JSONResponse({"error": "storage_unavailable"}, status_code=503)

    @app.get("/", response_class=HTMLResponse)
    def home():
        return (web / "index.html").read_text(encoding="utf-8").replace('data-mode="preview"', 'data-mode="shared"', 1)

    @app.get("/api/schedule")
    def schedule():
        return store.snapshot()

    @app.post("/api/bookings")
    def book(data: NewBooking):
        return store.create(data)

    @app.put("/api/bookings/{booking_id}")
    def move(booking_id: BookingID, data: Move):
        return store.move(booking_id, data)

    @app.post("/api/bookings/{booking_id}/cancel")
    def cancel(booking_id: BookingID, data: Change):
        return store.cancel(booking_id, data)

    app.mount("/", StaticFiles(directory=web), name="assets")
    return app
