import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { applyChange, calendarEvent, reason, slots, windowDays } from "../docs/schedule.mjs";
import { createWithRetry, proposalURL, readProposal } from "../docs/schedule.mjs";

const rooms = JSON.parse(readFileSync(new URL("../docs/rooms.json", import.meta.url), "utf8"));
const now = Date.parse("2026-12-31T17:01:00Z");
const slot = { room: "sun", day: "2027-01-01", start: 10, hours: 2 };

test("Moscow date rolls after the last possible start and spans leap days", () => {
  assert.equal(windowDays(now - 120000)[0], "2026-12-31");
  assert.equal(windowDays(now)[0], "2027-01-01");
  assert.equal(windowDays(now).length, 14);
  assert.equal(windowDays(Date.parse("2028-02-28T23:15:00Z"))[0], "2028-02-29");
});

test("neighbouring hours remain available but overlap and setup breaks do not", () => {
  const created = applyChange([], slot, rooms, now);
  const slotsOne = slots({ ...slot, hours: 1 }, rooms, [created], now);
  assert.deepEqual(slotsOne.filter(t => !t.blocked).map(t => t.start), [9, 14, 15, 16, 17, 19, 20]);
  for (const studio of rooms) {
    const long = slots({ ...slot, room: studio.id, hours: 4 }, rooms, [], now);
    assert.ok(long.some(t => !t.blocked));
  }
  assert.equal(reason({ ...slot, start: 9 }, rooms, [created], now), "unavailable");
  assert.equal(reason({ ...slot, start: 11 }, rooms, [], now), "blocked");
  assert.equal(reason({ ...slot, start: 20 }, rooms, [], now), "outside_hours");
  assert.equal(reason({ ...slot, day: "2027-01-16" }, rooms, [], now), "outside_window");
  assert.equal(reason({ ...slot, room: "loft" }, rooms, [created], now), "");
});

test("a move checks its revision and can overlap part of the old reservation", () => {
  const first = applyChange([], slot, rooms, now);
  assert.equal(first.amount, 4800);
  const changed = applyChange([first], { ...slot, start: 9, hours: 3 }, rooms, now, first);
  assert.equal(changed.id, first.id);
  assert.equal(changed.amount, 7200);
  assert.throws(() => applyChange([changed], null, rooms, now, first), /stale/);
  const cancelled = applyChange([changed], null, rooms, now, changed);
  assert.equal(cancelled.status, "cancelled");
  assert.equal(reason(slot, rooms, [cancelled], now), "");
});

test("ICS uses UTC instants, stable UID, increasing revision and UTF-8 byte folding", () => {
  const booking = applyChange([], slot, rooms, now);
  const moved = applyChange([booking], { ...slot, start: 14 }, rooms, now, booking);
  const a = calendarEvent(booking, rooms[0], "test", now);
  const b = calendarEvent(moved, rooms[0], "test", now);
  assert.match(a, /DTSTART:20270101T070000Z\r\nDTEND:20270101T090000Z/);
  assert.equal(a.match(/UID:.+/)[0], b.match(/UID:.+/)[0]);
  assert.match(b, /SEQUENCE:1/);
  assert.ok(a.split("\r\n").every(row => Buffer.byteLength(row) <= 75));
  assert.ok(a.endsWith("END:VCALENDAR\r\n"));
  assert.match(a.replaceAll("\r\n ", ""), /зал «Арка»/);
  const cancelled = applyChange([moved], null, rooms, now, moved);
  assert.match(calendarEvent(cancelled, rooms[0], "test", now), /STATUS:CANCELLED/);
});

test("a proposal shares only the room, day and time without reserving it", () => {
  const rows = [];
  const url = new URL(proposalURL("https://example.test/d/?other=1#data", { ...slot, id: 5, revision: 3 }));
  assert.equal(url.href, "https://example.test/d/?room=sun&day=2027-01-01&start=10&hours=2");
  assert.deepEqual(readProposal(url.search, rooms, rows, now), {entry: slot});
  assert.equal(rows.length, 0);
  assert.equal(readProposal("?room=loft", rooms, rows, now), null);
});

test("expired, overlapping and malformed proposals cannot silently select another time", () => {
  const url = new URL(proposalURL("https://example.test/d/", slot));
  const booked = applyChange([], slot, rooms, now);
  assert.deepEqual(readProposal(url.search, rooms, [booked], now), {error:"unavailable"});
  assert.deepEqual(readProposal(url.search, rooms, [], now+3*86400000), {error:"outside_window"});
  for (const search of [url.search+"&hours=3", "?day=2027-01-01", url.search.replace("10","9e0")]) {
    assert.deepEqual(readProposal(search, rooms, [], now), {error:"invalid_proposal"});
  }
  url.searchParams.set("start","11");
  assert.deepEqual(readProposal(url.search, rooms, [], now), {error:"blocked"});
});

test("a lost response replays exactly the same creation once", async () => {
  const requests = [];
  const send = async payload => {
    requests.push(payload);
    if (requests.length === 1) throw Object.assign(new Error("network"), {transient:true});
    return {id: 42, status:"active"};
  };
  const result = await createWithRetry(send, slot, "fixed");
  assert.equal(result.id,42);
  assert.deepEqual(requests,[{...slot,request_id:"fixed"},{...slot,request_id:"fixed"}]);
  assert.equal(requests[0],requests[1]);
});

test("definitive conflicts are never retried and an outage stops after one retry", async () => {
  for (const transient of [true,false]) {
    let attempts=0;
    await assert.rejects(createWithRetry(async () => {
      attempts++;
      throw Object.assign(new Error("not saved"), {transient});
    }, slot, "key"), /not saved/);
    assert.equal(attempts,transient?2:1);
  }
});
