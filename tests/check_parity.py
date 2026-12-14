"""Check every visible time and neighbouring day against the server using only local fixtures."""

import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from booking.calendar import (  # noqa: E402
    CLOSE, MOSCOW, OPEN, ROOMS, WINDOW, Change, Conflict, NewBooking, Schedule, Slot, first_day,
)

BROWSER_RULES = """
import {readFileSync} from "node:fs";
import {applyChange, windowDays} from "./docs/schedule.mjs";
const {now, rows, cases} = JSON.parse(readFileSync(0, "utf8"));
const rooms = JSON.parse(readFileSync("docs/rooms.json", "utf8"));
const result = cases.map(([entry, omit]) => {
  const prior = rows.find(row => row.id === omit);
  try {
    return applyChange(rows, entry, rooms, now, prior).amount;
  } catch (error) {
    return error.message;
  }
});
process.stdout.write(JSON.stringify([windowDays(now), result]));
"""


def compare(database, moment):
    schedule = Schedule(database, lambda: moment)
    first = first_day(moment)
    tomorrow = first + timedelta(days=1)

    def book(room, start):
        return schedule.create(NewBooking(
            room=room, day=tomorrow, start=start, hours=2, request_id=uuid4(),
        ))

    moving = book("sun", 10)
    cancelled = book("sky", 11)
    schedule.cancel(cancelled["id"], Change(revision=1))
    book("loft", 16)
    cases, expected = [], []
    grid = product(ROOMS, range(-1, WINDOW + 1), range(OPEN, CLOSE), range(1, 5), [-1, moving["id"]])
    with schedule.transaction() as db:
        for room, offset, start, hours, omit in grid:
            slot = Slot(room=room, day=first + timedelta(days=offset), start=start, hours=hours)
            cases.append((slot.model_dump(mode="json"), omit))
            try:
                expected.append(schedule._values(db, slot, omit)[-1])
            except Conflict as exc:
                expected.append(str(exc))
    payload = {"now": int(moment.timestamp() * 1000), "rows": schedule.snapshot()["bookings"], "cases": cases}
    result = subprocess.run(
        ["node", "--input-type=module", "--eval", BROWSER_RULES],
        input=json.dumps(payload), cwd=ROOT, capture_output=True, encoding="utf-8", check=True, timeout=30,
    )
    visible_days, actual = json.loads(result.stdout)
    assert visible_days == [(first + timedelta(days=n)).isoformat() for n in range(WINDOW)]
    for case, api, browser in zip(cases, expected, actual, strict=True):
        assert api == browser, (moment, case, api, browser)
    return Counter("available" if isinstance(value, int) else value for value in expected)


def main():
    counts = Counter()
    moments = [
        datetime(2026, 12, 31, 8, 59, 59, tzinfo=MOSCOW),
        datetime(2026, 12, 31, 9, 0, tzinfo=MOSCOW),
        datetime(2026, 12, 31, 19, 59, 59, tzinfo=MOSCOW),
        datetime(2026, 12, 31, 20, 0, tzinfo=MOSCOW),
        datetime(2028, 2, 28, 23, 59, tzinfo=MOSCOW),
    ]
    with TemporaryDirectory() as work:
        for index, moment in enumerate(moments):
            counts.update(compare(Path(work) / f"day-{index}.db", moment))
    assert {"available", "blocked", "outside_window", "outside_hours", "past", "unavailable"} == set(counts)
    print(f"{sum(counts.values()):,} matching decisions across {len(moments)} clock boundaries")
    print(dict(sorted(counts.items())))


if __name__ == "__main__":
    main()
