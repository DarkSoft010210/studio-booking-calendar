from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from booking.api import create_app
from booking.calendar import Change, Conflict, MOSCOW, Move, NewBooking, Schedule, first_day

NOW = datetime(2026, 12, 31, 7, 45, tzinfo=MOSCOW)


@pytest.fixture()
def store(tmp_path: Path):
    return Schedule(tmp_path / "calendar.db", lambda: NOW)


def new(**overrides):
    data = {"room": "sun", "day": "2027-01-01", "start": 10, "hours": 2, "request_id": uuid4()}
    return NewBooking.model_validate(data | overrides)


def change(**overrides):
    data = {"room": "sun", "day": "2027-01-01", "start": 14, "hours": 1, "revision": 1}
    return Move.model_validate(data | overrides)


def test_same_event_is_one_booking_even_after_restart_and_cancel(store):
    request = new()
    first = store.create(request)
    assert first["amount"] == 4800
    assert "request_id" not in first
    other = Schedule(store.path, lambda: NOW)
    assert other.snapshot()["calendar_id"] == store.snapshot()["calendar_id"]
    assert other.create(request) == first
    with pytest.raises(Conflict, match="changed_request"):
        other.create(new(start=14, request_id=request.request_id))
    cancelled = other.cancel(first["id"], Change(revision=1))
    assert cancelled["status"] == "cancelled"
    assert store.create(request) == cancelled
    assert store.create(new())["id"] != first["id"]


def test_move_into_busy_time_rolls_back(store):
    item = store.create(new())
    store.create(new(start=15, hours=2))
    with pytest.raises(Conflict, match="unavailable"):
        store.move(item["id"], change(start=14, hours=2))
    assert store.snapshot()["bookings"][0] == item
    with pytest.raises(Conflict):
        store.create(new())
    moved = store.move(item["id"], change(room="sky", start=11, hours=3))
    assert moved["revision"] == 2 and moved["amount"] == 5700
    assert store.create(new())["start"] == 10
    with pytest.raises(Conflict, match="stale"):
        store.cancel(item["id"], Change(revision=1))


def test_part_of_existing_interval_can_be_kept_during_move(store):
    booking = store.create(new(start=9, hours=2))
    moved = store.move(booking["id"], change(start=10, hours=2))
    assert moved["start"] == 10
    assert store.create(new(start=9, hours=1))["id"] != booking["id"]


def test_adjacent_hours_other_rooms_and_different_dates_do_not_collide(store):
    store.create(new())
    store.create(new(start=9, hours=1))
    store.create(new(room="loft"))
    store.create(new(day="2027-01-02"))
    store.create(new(start=20, hours=1))
    assert len(store.snapshot()["bookings"]) == 5


@pytest.mark.parametrize(("start", "hours"), [(9, 2), (9, 3), (10, 1), (10, 2), (11, 1)])
def test_partial_or_complete_overlap_is_blocked(store, start, hours):
    store.create(new())
    with pytest.raises(Conflict, match="unavailable"):
        store.create(new(start=start, hours=hours))


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"start": 11}, "blocked"),
        ({"start": 13}, "blocked"),
        ({"start": 20}, "outside_hours"),
        ({"room": "bogus"}, "outside_hours"),
        ({"day": "2027-01-14"}, "outside_window"),
        ({"day": "2026-12-30"}, "outside_window"),
    ],
)
def test_studio_rules_and_real_calendar_dates(store, fields, reason):
    with pytest.raises(Conflict, match=reason):
        store.create(new(**fields))
    assert store.snapshot()["bookings"] == []


@pytest.mark.parametrize(
    "fields",
    [
        {"hours": 0},
        {"hours": 5},
        {"hours": True},
        {"hours": 1.5},
        {"start": 8},
        {"start": 21},
        {"day": "2027-02-29"},
        {"fee": 1},
    ],
)
def test_invalid_input_never_reaches_storage(fields):
    with pytest.raises(ValidationError):
        new(**fields)


def test_first_open_day_tracks_moscow_across_new_year():
    assert first_day(datetime(2026, 12, 31, 16, 59, tzinfo=timezone.utc)).isoformat() == "2026-12-31"
    assert first_day(datetime(2026, 12, 31, 17, tzinfo=timezone.utc)).isoformat() == "2027-01-01"


def test_recheck_clock_at_confirmation_and_edit(store):
    item = store.create(new(day="2026-12-31"))
    store.clock = lambda: NOW + timedelta(hours=2, minutes=15)
    with pytest.raises(Conflict, match="past"):
        store.create(new(room="loft", day="2026-12-31"))
    with pytest.raises(Conflict, match="past"):
        store.move(item["id"], change())
    with pytest.raises(Conflict, match="past"):
        store.cancel(item["id"], Change(revision=1))


def test_two_operators_cannot_take_the_same_time(store):
    def attempt(_):
        try:
            return store.create(new())["id"]
        except Conflict as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert results.count(1) == 1
    assert results.count("unavailable") == 7


def test_api_flow_and_stale_tabs(tmp_path):
    with TestClient(create_app(tmp_path / "test.db", lambda: NOW)) as client:
        assert client.get("/api/schedule").json()["bookings"] == []
        body = new().model_dump(mode="json")
        created = client.post("/api/bookings", json=body).json()
        assert created["id"] == 1
        assert client.post("/api/bookings", json=body).json() == created
        second = client.post("/api/bookings", json=new().model_dump(mode="json"))
        assert (second.status_code, second.json()["error"]) == (409, "unavailable")
        revision = change().model_dump(mode="json")
        assert client.put("/api/bookings/1", json=revision).json()["start"] == 14
        assert client.put("/api/bookings/1", json=revision).status_code == 409
        assert client.post("/api/bookings/1/cancel", json={"revision": 1}).status_code == 409
        assert client.post("/api/bookings/1/cancel", json={"revision": 2}).json()["status"] == "cancelled"
        assert client.post("/api/bookings/45/cancel", json={"revision": 4}).status_code == 404
        assert client.post("/api/bookings/0/cancel", json={"revision": 1}).status_code == 422
