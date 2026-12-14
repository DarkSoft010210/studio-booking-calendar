/** Times in the studio are wall-clock hours at the fixed demo offset UTC+03. */
export const opening = 9;
export const closing = 21;
const msDay = 86_400_000;
const moscow = 10_800_000;

export const digit = n => String(n).padStart(2, "0");
export const time = hour => digit(hour) + ":00";
export const duration = hours => hours + (hours === 1 ? " час" : " часа");
export const rub = amount => amount.toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " ₽";
export const stamp = (day, hour) => Date.parse(day + "T" + time(hour) + ":00+03:00");
export const asDate = day => new Date(day + "T12:00:00Z");
export const dayLabel = (day, format = { day: "numeric", month: "long" }) =>
  new Intl.DateTimeFormat("ru-RU", { timeZone: "UTC", ...format }).format(asDate(day));

export function windowDays(now) {
  const wall = new Date(now + moscow);
  const first = wall.getTime() + (wall.getUTCHours() >= closing - 1 ? msDay : 0);
  return Array.from({ length: 14 }, (_, i) => new Date(first + i * msDay).toISOString().slice(0, 10));
}

export function reason({ room, day, start, hours }, rooms, bookings, now, omit = null) {
  const studio = rooms.find(studio => studio.id === room);
  if (!studio || !Number.isInteger(hours) || hours < 1 || hours > 4
    || !Number.isInteger(start) || start < opening || start + hours > closing) return "outside_hours";
  if (!windowDays(now).includes(day)) return "outside_window";
  if (stamp(day, start) <= now) return "past";
  const overlap = (a, b) => a < start + hours && start < b;
  if (studio.blocks.some(([a, b]) => overlap(a, b))) return "blocked";
  return bookings.some(row => row.status === "active" && row.id !== omit && row.room === room
    && row.day === day && overlap(row.start, row.start + row.hours)) ? "unavailable" : "";
}

export function slots(booking, rooms, rows, now, omit) {
  return Array.from({ length: closing - opening }, (_, i) => {
    const start = opening + i;
    return { start, blocked: reason({ ...booking, start }, rooms, rows, now, omit) };
  });
}

export function applyChange(rows, entry, rooms, now, prior = null) {
  if (prior) {
    const old = rows.find(row => row.id === prior.id);
    if (!old || old.revision !== prior.revision || old.status !== "active") throw new Error("stale");
    if (stamp(old.day, old.start) <= now) throw new Error("past");
  }
  if (entry === null && prior) {
    return { ...prior, revision: prior.revision + 1, status: "cancelled" };
  }
  const problem = reason(entry, rooms, rows, now, prior?.id);
  if (problem) throw new Error(problem);
  const room = rooms.find(room => room.id === entry.room);
  return {
    ...entry,
    amount: room.hourly * entry.hours,
    status: "active",
    revision: prior ? prior.revision + 1 : 1,
    id: prior ? prior.id : rows.reduce((id, row) => Math.max(id, row.id + 1), 1),
  };
}

export function proposalURL(base, {room, day, start, hours}) {
  const url = new URL(base);
  url.search = new URLSearchParams({room, day, start, hours});
  url.hash = "";
  return url.href;
}

export function readProposal(search, rooms, rows, now) {
  const params = new URLSearchParams(search);
  if (!["day","hours","start"].some(key => params.has(key))) return null;
  const keys = ["room","day","hours","start"];
  if (keys.some(key => params.getAll(key).length !== 1)
      || !/^[1-4]$/.test(params.get("hours")) || !/^(9|1[0-9]|20)$/.test(params.get("start"))) {
    return { error: "invalid_proposal" };
  }
  const entry = {
    room: params.get("room"), day: params.get("day"),
    start: Number(params.get("start")), hours: Number(params.get("hours")),
  };
  const problem = reason(entry, rooms, rows, now);
  return problem ? {error: problem} : {entry};
}

// A response can be lost after the server commits. Replay only the same creation request.
export async function createWithRetry(post, entry, requestId) {
  const payload = Object.freeze({ ...entry, request_id: requestId });
  try {
    return await post(payload);
  } catch (error) {
    if (!error.transient) throw error;
    return post(payload);
  }
}

function compact(timestamp) {
  return new Date(timestamp).toISOString().slice(0, 19).replace(/[-:]/g, "") + "Z";
}

function fold(line) {
  const encoder = new TextEncoder();
  const segments = [];
  let row = "";
  for (const char of line) {
    if (encoder.encode(row + char).length > 75) {
      segments.push(row);
      row = " ";
    }
    row += char;
  }
  return [...segments, row].join("\r\n");
}

function escapeText(value) {
  return value.replaceAll("\\", "\\\\").replace(/[;,]/g, match => "\\" + match)
    .replace(/\r\n?|\n/g, "\\n");
}

export function calendarEvent(row, room, namespace, now) {
  const begin = stamp(row.day, row.start);
  const end = begin + row.hours * 3_600_000;
  return [
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Prosvet//Booking demo//RU",
    "CALSCALE:GREGORIAN", "BEGIN:VEVENT", "UID:" + namespace + "-" + row.id + "@prosvet.example",
    "DTSTAMP:" + compact(now), "DTSTART:" + compact(begin), "DTEND:" + compact(end),
    "SEQUENCE:" + (row.revision - 1),
    "STATUS:" + (row.status === "active" ? "CONFIRMED" : "CANCELLED"),
    "SUMMARY:" + escapeText("Демо съёмки в студии «Просвет» — зал «" + room.name + "»"),
    "DESCRIPTION:" + escapeText("Тестовая бронь №" + row.id + ". Реального бронирования нет."),
    "END:VEVENT", "END:VCALENDAR", "",
  ].map(fold).join("\r\n");
}
