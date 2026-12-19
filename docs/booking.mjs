import { applyChange, asDate, calendarEvent, dayLabel, duration, reason, rub, slots, stamp, time, windowDays } from "./schedule.mjs";
import { createWithRetry, proposalURL, readProposal } from "./schedule.mjs";

const el = id => document.getElementById(id);
const shared = document.body.dataset.mode === "shared";
let namespace = crypto.randomUUID();
const messages = {
  outside_hours: "Выберите время, чтобы съёмка закончилась до закрытия зала.",
  outside_window: "Даты обновились. Уточните день съёмки.",
  blocked: "В это время зал готовят к съёмке.",
  past: "Выбранное время уже прошло.",
  unavailable: "Этот интервал уже занят. Выберите другое время.",
  changed_request: "Параметры записи изменились. Уточните время в списке записей.",
  stale: "Запись уже изменили. Проверьте расписание перед переносом.",
  not_found: "Запись не найдена. Откройте список заново.",
  storage_unavailable: "Не удалось получить подтверждение. Сначала проверьте «Мои записи».",
  invalid_proposal: "В ссылке не хватает данных или время указано неверно.",
};
let rooms = [];
let rows = [];
let days = [];
let choice;
let editing = null;
let cancelling = null;
let offset = 0;
let working = false;
let replayKey = null;
let chooseStart = false;
let linkVersion = 0;

const now = () => Date.now() + offset;
const room = id => rooms.find(studio => studio.id === id);
const slotLabel = row => dayLabel(row.day) + ", " + time(row.start) + "–" + time(row.start + row.hours);
const name = row => "Зал «" + room(row.room).name + "»";
const bookable = () => slots(choice, rooms, rows, now(), editing?.id);
const ahead = row => row.status === "active" && stamp(row.day, row.start) > now();

function text(tag, value = "", css = "") {
  const part = document.createElement(tag);
  part.textContent = value;
  part.className = css;
  return part;
}

function icon(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + id);
  svg.append(use);
  return svg;
}

function button(label, fn, css = "") {
  const part = text("button", label, css);
  part.type = "button";
  part.addEventListener("click", fn);
  return part;
}

function options(id, values, active, selected, titleFor = null) {
  const parent = el(id);
  const focused = parent.contains(document.activeElement) ? document.activeElement.dataset.value : null;
  parent.replaceChildren();
  for (const [value, label, why] of values) {
    const item = button("", () => {
      if (working) return;
      replayKey = null;
      if (id === "hours") chooseStart = false;
      el("error").textContent = "";
      selected(value);
      refresh();
    });
    item.dataset.value = String(value);
    item.setAttribute("aria-pressed", String(value === active));
    if (typeof label === "string") item.textContent = label;
    else item.append(...label);
    if (titleFor) item.setAttribute("aria-label", titleFor(value));
    if (why) {
      item.disabled = true;
      item.title = messages[why];
      item.setAttribute("aria-label", label + ". " + messages[why]);
    }
    parent.append(item);
    if (focused === String(value)) item.focus({ preventScroll: true });
  }
}

function weekTitle(week) {
  const first = asDate(week[0]);
  const last = asDate(week.at(-1));
  if (first.getUTCMonth() === last.getUTCMonth()) {
    return dayLabel(week[0], { month: "long", year: "numeric" }).replace(/\s*г\.$/, "");
  }
  return dayLabel(week[0], { month: "long" }) + " — " + dayLabel(week.at(-1), { month: "long" });
}

function syncWindow() {
  const next = windowDays(now());
  const rolled = choice && !next.includes(choice.day);
  days = next;
  if (rolled) {
    choice.day = days[0];
    choice.start = null;
    chooseStart = true;
    replayKey = null;
  }
  return rolled;
}

function refresh() {
  syncWindow();
  linkVersion++;
  el("feedback").textContent = "";
  el("link-field").hidden = true;
  const studio = room(choice.room);
  const offset = days.indexOf(choice.day) < 7 ? 0 : 7;
  const week = days.slice(offset, offset + 7);
  const times = bookable();
  if (chooseStart) choice.start = null;
  else if (!times.some(t => !t.blocked && t.start === choice.start)) {
    choice.start = times.find(t => !t.blocked)?.start ?? null;
    replayKey = null;
  }
  el("heading").textContent = editing ? "Перенести запись" : "Забронировать зал";
  el("editing").hidden = !editing;
  if (editing) el("edit-note").textContent = "№" + editing.id + " · " + slotLabel(editing);
  el("counter").textContent = rows.filter(ahead).length;
  el("prev").disabled = offset === 0;
  el("next").disabled = offset === 7;
  el("month").textContent = weekTitle(week);
  el("room-name").textContent = name(choice);
  el("about").textContent = studio.about;
  el("capacity").textContent = "до " + studio.capacity + " человек";
  el("area-text").textContent = studio.area + " м²";
  el("rate").textContent = rub(studio.hourly) + " / час";
  const path = "rooms/" + studio.image;
  if (el("scene").getAttribute("src") !== path) el("scene").src = path;
  el("scene").alt = studio.alt;

  options("choices", rooms.map(r => [r.id, r.name]), choice.room, v => {
    choice.room = v;
    const url = new URL(location.href);
    url.searchParams.set("room", v);
    history.replaceState(null, "", url);
  });
  options("dates", week.map(day => [day, [
    text("span", dayLabel(day, { weekday: "short" })),
    text("strong", asDate(day).getUTCDate()),
  ]]), choice.day, v => { choice.day = v; }, day => dayLabel(day, { weekday: "long", day: "numeric", month: "long" }));
  options("lengths", [1,2,3,4].map(n => [n, duration(n)]), choice.hours, v => { choice.hours = v; });
  options("hours", times.map(t => [t.start, time(t.start), t.blocked]), choice.start, v => { choice.start = v; });

  const unchanged = editing && ["day","room","hours","start"].every(key => choice[key] === editing[key]);
  el("when").textContent = choice.start !== null ? slotLabel(choice)
    : times.some(t => !t.blocked) ? "Укажите время начала" : "На эту дату нет подходящих часов";
  el("proposal").hidden = Boolean(editing) || choice.start === null;
  el("amount").textContent = choice.start === null ? "" : rub(studio.hourly * choice.hours);
  el("confirm").disabled = working || choice.start === null || Boolean(unchanged);
  el("confirm").textContent = working ? "Проверяем время…" : editing
    ? unchanged ? "Измените дату, зал или время" : "Подтвердить перенос"
    : "Забронировать";
}

function moveWeek(delta) {
  if (working) return;
  const next = days[days.indexOf(choice.day) + delta];
  if (!next) return;
  choice.day = next;
  replayKey = null;
  el("error").textContent = "";
  refresh();
  el(delta === 7 ? "prev" : "next").focus({ preventScroll: true });
}

function download(row) {
  const content = calendarEvent(row, room(row.room), namespace, now());
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([content], { type: "text/calendar;charset=utf-8" }));
  link.download = "prosvet-" + row.id + "-v" + row.revision + ".ics";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1500);
}

function edit(row) {
  if (working) return;
  chooseStart = false;
  editing = row;
  choice = { room: row.room, day: row.day, start: row.start, hours: row.hours };
  replayKey = null;
  el("error").textContent = "";
  el("records").close();
  refresh();
  el("dates").querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
  el("editing").scrollIntoView({ block: "nearest" });
}

function requestCancellation(row) {
  cancelling = row;
  el("cancel-note").textContent = name(row) + ", " + slotLabel(row) + ". После отмены часы снова станут доступны.";
  el("cancel").showModal();
}

function records(message = "") {
  const target = el("bookings");
  target.replaceChildren();
  el("success").replaceChildren();
  el("dialog-error").textContent = "";
  if (message) el("success").append(icon("check"), text("span", message));
  const ordered = [...rows].sort((a,b) => Number(ahead(b)) - Number(ahead(a))
    || stamp(a.day,a.start) - stamp(b.day,b.start) || a.id-b.id);
  if (!ordered.length) target.append(text("p", "Записей пока нет. Выберите зал, дату и свободное время."));
  for (const row of ordered) {
    const article = text("article");
    const top = text("div", "", "event-top");
    top.append(text("h3", name(row) + " · №" + row.id), text("strong", rub(row.amount)));
    const status = row.status === "cancelled" ? "Отменена" : ahead(row) ? "Подтверждена" : "Время начала прошло";
    const meta = text("p", slotLabel(row) + " МСК · " + status, "event-meta");
    const actions = text("div", "", "event-actions");
    const save = button(row.status === "cancelled" ? "Отмена в .ics" : "В календарь", () => download(row));
    save.prepend(icon("save"));
    save.dataset.booking = String(row.id);
    actions.append(save);
    if (ahead(row)) {
      actions.append(button("Перенести", () => edit(row), "move"),
        button("Отменить", () => requestCancellation(row), "remove"));
    }
    article.append(top,meta,actions);
    target.append(article);
  }
  el("calendar-note").hidden = !ordered.length;
  if (!el("records").open) el("records").showModal();
  el("records").scrollTop = 0;
}

async function api(path, method = "GET", data = null) {
  let response, result;
  try {
    response = await fetch(path, {
      method, cache: "no-store", signal: AbortSignal.timeout(10000),
      ...(data ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) } : {}),
    });
    result = await response.json();
  } catch {
    throw Object.assign(new Error("storage_unavailable"), {transient: !response || response.ok || response.status >= 500});
  }
  if (!response.ok) throw Object.assign(new Error(result.error || "storage_unavailable"), {transient: response.status >= 500});
  return result;
}

async function synchronize() {
  if (!shared) return;
  const state = await api("api/schedule");
  namespace = state.calendar_id;
  offset = Date.parse(state.now) - Date.now();
  rows = state.bookings;
}

function disableActions(busy) {
  working = busy;
  for (const key of ["mine","stop","cancel-confirm","share"]) el(key).disabled = busy;
  for (const item of document.querySelectorAll(".event-actions button")) item.disabled = busy;
}

async function save(cancel = false) {
  if (working) return;
  const prior = cancel ? cancelling : editing;
  const entry = cancel ? null : { ...choice };
  if (!cancel) {
    const problem = reason(entry, rooms, rows, now(), prior?.id);
    if (problem) {
      chooseStart = true;
      el("error").textContent = messages[problem];
      refresh();
      return;
    }
  }
  disableActions(true);
  el("error").textContent = "";
  el("confirm").disabled = true;
  el("confirm").textContent = "Проверяем время…";
  try {
    let saved;
    if (shared) {
      if (cancel) saved = await api("api/bookings/" + prior.id + "/cancel", "POST", { revision: prior.revision });
      else if (prior) saved = await api("api/bookings/" + prior.id, "PUT", { ...entry, revision: prior.revision });
      else {
        replayKey ??= crypto.randomUUID();
        saved = await createWithRetry(data => api("api/bookings", "POST", data), entry, replayKey);
      }
    } else saved = applyChange(rows, entry, rooms, now(), prior);
    rows = [...rows.filter(row => row.id !== saved.id), saved];
    const label = saved.status === "cancelled" ? "отменена" : prior ? "перенесена" : "подтверждена";
    editing = null;
    replayKey = null;
    records("Запись №" + saved.id + " " + label + ".");
  } catch (error) {
    const known = messages[error.message];
    // A second click must never confirm a replacement time chosen by refresh().
    if (!cancel) chooseStart = true;
    const failure = known || messages.storage_unavailable;
    const target = cancel ? el("dialog-error") : el("error");
    if (error.message === "stale" || error.message === "not_found") editing = null;
    try {
      await synchronize();
      if (cancel) records();
    } catch { /* Keep the same request ID until the result is known. */ }
    target.textContent = failure;
    if (cancel && !el("records").open) el("error").textContent = failure;
  } finally {
    cancelling = null;
    disableActions(false);
    refresh();
  }
}

async function main() {
  const response = await fetch("rooms.json");
  if (!response.ok) throw new Error("Missing room data");
  rooms = await response.json();
  await synchronize();
  syncWindow();
  const url = new URL(location.href);
  const id = url.searchParams.get("room");
  const proposal = readProposal(url.search, rooms, rows, now());
  choice = { room: room(id)?.id ?? rooms[0].id, day: days[0], start: null, hours: 2 };
  if (!bookable().some(t => !t.blocked)) choice.day = days[1];
  if (proposal) {
    if (proposal.entry) choice = proposal.entry;
    else {
      chooseStart = true;
      const guidance = proposal.error === "unavailable" ? "" : " Выберите другое время.";
      el("error").textContent = "Время по ссылке недоступно. " + messages[proposal.error] + guidance;
    }
    url.search = new URLSearchParams({room: choice.room});
    history.replaceState(null, "", url);
  }
  if (shared) el("mode").textContent = "Общий локальный календарь. Все вкладки видят одни и те же тестовые записи.";
  el("workspace").hidden = false;
  el("mine").disabled = false;
  el("loading").hidden = true;
  refresh();
  if (proposal?.entry) el("feedback").textContent = "Время выбрано по ссылке. Бронь пока не создана.";
}

el("next").onclick = () => moveWeek(7);
el("share").onclick = async () => {
  const version = ++linkVersion;
  const issue = reason(choice, rooms, rows, now());
  if (issue) {
    chooseStart = true;
    refresh();
    el("error").textContent = messages[issue];
    return;
  }
  const link = proposalURL(location.href, choice);
  const field = el("link-field");
  try {
    await navigator.clipboard.writeText(link);
    if (version !== linkVersion) return;
    field.hidden = true;
    el("feedback").textContent = "Ссылка скопирована. Время останется свободным до подтверждения.";
  } catch {
    if (version !== linkVersion) return;
    field.value = link;
    field.hidden = false;
    field.focus();
    field.select();
    el("feedback").textContent = "Скопируйте ссылку. Она не создаёт бронь.";
  }
};
el("prev").onclick = () => moveWeek(-7);
el("stop").onclick = () => {
  editing = null;
  replayKey = null;
  el("error").textContent = "";
  refresh();
};
el("mine").onclick = async () => {
  if (working) return;
  disableActions(true);
  try {
    await synchronize();
    // Another tab may have taken this slot. Don't substitute the first free hour on refresh.
    if (choice.start !== null) {
      const issue = reason(choice, rooms, rows, now(), editing?.id);
      if (issue) {
        chooseStart = true;
        el("error").textContent = messages[issue];
      }
    }
    records();
  } catch {
    el("error").textContent = "Не удалось обновить список. Повторите попытку.";
  } finally {
    disableActions(false);
    refresh();
  }
};
el("confirm").onclick = () => save(false);
el("cancel-confirm").onclick = () => {
  el("cancel").close();
  save(true);
};
for (const item of document.querySelectorAll("[data-close]")) {
  item.onclick = () => item.closest("dialog").close();
}
main().catch(() => {
  el("loading").hidden = false;
  el("loading").textContent = "Не удалось открыть календарь. Обновите страницу или проверьте локальный сервер.";
});
