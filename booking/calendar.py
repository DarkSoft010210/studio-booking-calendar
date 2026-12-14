"""Single-operator scheduler. Times are integer studio hours in Moscow (UTC+03)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]
ROOMS = {room["id"]: room for room in json.loads((ROOT / "docs" / "rooms.json").read_text(encoding="utf-8"))}
MOSCOW = timezone(timedelta(hours=3))
OPEN, CLOSE, WINDOW = 9, 21, 14


class Conflict(ValueError):
    """The selected time or booking changed."""


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Slot(Input):
    room: str = Field(pattern=r"^[a-z]{2,12}$")
    day: date
    start: int = Field(strict=True, ge=OPEN, lt=CLOSE)
    hours: int = Field(strict=True, ge=1, le=4)

    @property
    def end(self) -> int:
        return self.start + self.hours


class NewBooking(Slot):
    request_id: UUID


class Change(Input):
    revision: int = Field(strict=True, ge=1, le=1_000_000)


class Move(Slot, Change):
    pass


def now_msk():
    return datetime.now(MOSCOW)


def first_day(now: datetime) -> date:
    here = now.astimezone(MOSCOW)
    return here.date() + timedelta(days=int(here.hour >= CLOSE - 1))


def guard(slot: Slot, now: datetime) -> None:
    if slot.room not in ROOMS or slot.end > CLOSE:
        raise Conflict("outside_hours")
    today = first_day(now)
    if not today <= slot.day < today + timedelta(days=WINDOW):
        raise Conflict("outside_window")
    when = datetime.combine(slot.day, datetime.min.time(), tzinfo=MOSCOW).replace(hour=slot.start)
    if when <= now:
        raise Conflict("past")
    for start, end in ROOMS[slot.room]["blocks"]:
        if start < slot.end and slot.start < end:
            raise Conflict("blocked")


def public(row) -> dict:
    return {key: row[key] for key in ("id", "room", "day", "start", "hours", "amount", "revision", "status")}


class Schedule:
    def __init__(self, path: Path, clock=now_msk):
        self.path = path
        self.clock = clock
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS calendar_info (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    calendar_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS bookings (
                    id INTEGER PRIMARY KEY,
                    request_id TEXT UNIQUE NOT NULL,
                    original TEXT NOT NULL,
                    room TEXT NOT NULL,
                    day TEXT NOT NULL,
                    start INTEGER NOT NULL,
                    hours INTEGER NOT NULL CHECK(hours BETWEEN 1 AND 4),
                    amount INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('active', 'cancelled')),
                    revision INTEGER NOT NULL DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS bookings_window ON bookings(room,day,status,start);
            """)

            with db:
                db.execute("INSERT OR IGNORE INTO calendar_info VALUES (1, ?)", (uuid4().hex,))
                self.identifier = db.execute("SELECT calendar_id FROM calendar_info").fetchone()[0]

    @contextmanager
    def transaction(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def snapshot(self) -> dict:
        now = self.clock()
        first = first_day(now)
        with self.transaction() as db:
            rows = db.execute(
                "SELECT * FROM bookings WHERE day >= ? AND day < ? ORDER BY day, start, id",
                (first.isoformat(), (first + timedelta(days=WINDOW)).isoformat()),
            )
            return {"calendar_id": self.identifier, "now": now.isoformat(), "bookings": [public(r) for r in rows]}

    def _values(self, db, slot: Slot, omit: int = -1):
        guard(slot, self.clock())
        day = slot.day.isoformat()
        hit = db.execute(
            "SELECT 1 FROM bookings WHERE room=? AND day=? AND id<>? AND status='active' "
            "AND start<? AND start+hours>? LIMIT 1",
            (slot.room, day, omit, slot.end, slot.start),
        ).fetchone()
        if hit:
            raise Conflict("unavailable")
        return (slot.room, day, slot.start, slot.hours, ROOMS[slot.room]["hourly"] * slot.hours)

    @staticmethod
    def _read(db, booking_id: int):
        row = db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
        if row is None:
            raise LookupError("not_found")
        return row

    def create(self, booking: NewBooking) -> dict:
        key = str(booking.request_id)
        original = booking.model_dump_json(exclude={"request_id"})
        with self.transaction(write=True) as db:
            existing = db.execute("SELECT * FROM bookings WHERE request_id=?", (key,)).fetchone()
            if existing:
                if existing["original"] != original:
                    raise Conflict("changed_request")
                # A retry cannot resurrect an appointment that was moved or cancelled.
                return public(existing)
            values = self._values(db, booking)
            result = db.execute(
                "INSERT INTO bookings (request_id,original,room,day,start,hours,amount,status) "
                "VALUES (?,?,?,?,?,?,?,'active')",
                (key, original, *values),
            )
            return public(self._read(db, result.lastrowid))

    def _editable(self, db, booking_id: int, revision: int):
        original = self._read(db, booking_id)
        if original["revision"] != revision or original["status"] != "active":
            raise Conflict("stale")
        start = datetime.fromisoformat(original["day"]).replace(tzinfo=MOSCOW, hour=original["start"])
        if start <= self.clock():
            raise Conflict("past")

    def move(self, booking_id: int, slot: Move) -> dict:
        with self.transaction(write=True) as db:
            self._editable(db, booking_id, slot.revision)
            values = self._values(db, slot, omit=booking_id)
            db.execute(
                "UPDATE bookings SET room=?,day=?,start=?,hours=?,amount=?,revision=revision+1 WHERE id=?",
                (*values, booking_id),
            )
            return public(self._read(db, booking_id))

    def cancel(self, booking_id: int, change: Change) -> dict:
        with self.transaction(write=True) as db:
            self._editable(db, booking_id, change.revision)
            db.execute(
                "UPDATE bookings SET status='cancelled', revision=revision+1 WHERE id=?",
                (booking_id,),
            )
            return public(self._read(db, booking_id))
