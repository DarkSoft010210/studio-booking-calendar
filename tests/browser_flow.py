"""Exercise a proposed slot and a lost acknowledgement against a disposable local calendar."""

import os
import socket
import sqlite3
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from booking.api import create_app  # noqa: E402
from booking.calendar import MOSCOW  # noqa: E402


@contextmanager
def local_calendar(database):
    moment = datetime(2026, 12, 31, 7, 45, tzinfo=MOSCOW)
    app = create_app(database, lambda: moment)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, ws="none", loop="asyncio"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("The local calendar did not start")
                time.sleep(0.02)
            yield f"http://127.0.0.1:{port}/"
        finally:
            server.should_exit = True
            thread.join(5)


def verify(browser, base, db):
    desktop = browser.new_page(viewport={"width": 1280, "height": 850}, timezone_id="America/New_York")
    phone = browser.new_page(viewport={"width": 360, "height": 800}, timezone_id="Asia/Tokyo")
    for page in [desktop, phone]:
        page.set_default_timeout(7000)
        page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:undefined})")
    desktop.goto(base + "?room=sun&ignored=1")
    desktop.locator("#dates button").nth(1).click()
    desktop.click('#hours [data-value="10"]')
    desktop.click("#share")
    proposal = desktop.input_value("#link-field")
    assert proposal == base + "?room=sun&day=2027-01-01&start=10&hours=2"
    assert desktop.inner_text("#counter") == "0"
    phone.goto(proposal)
    phone.wait_for_selector("#workspace:not([hidden])")
    assert "Бронь пока не создана" in phone.inner_text("#feedback")
    assert "1 января, 10:00–12:00" in phone.inner_text("#when")
    assert phone.inner_text("#amount") == "4 800 ₽"
    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    requests = []

    def lost_response(route):
        requests.append(route.request.post_data_json)
        response = route.fetch()
        assert response.status == 200
        if len(requests) == 1:
            # The first response is lost only after the actual database transaction succeeded.
            route.abort("failed")
        else:
            route.fulfill(response=response)

    phone.route("**/api/bookings", lost_response)
    phone.click("#confirm")
    phone.wait_for_selector("#records[open]")
    assert len(requests) == 2 and requests[0] == requests[1]
    assert "№1 подтверждена" in phone.inner_text("#success")
    assert phone.inner_text("#counter") == "1"
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT id, revision, start, hours FROM bookings").fetchall() == [(1, 1, 10, 2)]
    desktop.click("#confirm")
    desktop.get_by_text("Этот интервал уже занят.", exact=False).wait_for()
    assert desktop.is_disabled("#confirm")
    assert desktop.locator("#hours [aria-pressed=true]").count() == 0
    assert desktop.is_hidden("#proposal")
    desktop.click('#lengths [data-value="1"]')
    assert desktop.is_disabled("#confirm")
    desktop.click('#hours [data-value="14"]')
    assert desktop.is_enabled("#confirm")
    desktop.goto(proposal)
    desktop.wait_for_selector("#workspace:not([hidden])")
    assert desktop.is_disabled("#confirm")
    assert "недоступно" in desktop.inner_text("#error")
    assert desktop.inner_text("#error").count("Выберите другое время.") == 1
    assert desktop.locator("#hours [aria-pressed=true]").count() == 0
    desktop.click('#dates [data-value="2027-01-01"]')
    desktop.click('#hours [data-value="14"]')
    assert desktop.is_enabled("#confirm")
    assert "1 января, 14:00–16:00" in desktop.inner_text("#when")

    # A move in the other tab takes the time the desktop user just chose.
    phone.click("#bookings .move")
    assert phone.is_disabled("#confirm")
    phone.click('#hours [data-value="14"]')
    phone.click("#confirm")
    phone.wait_for_selector("#records[open]")
    assert "№1 перенесена" in phone.inner_text("#success")
    desktop.click("#mine")
    desktop.wait_for_selector("#records[open]")
    assert "14:00–16:00" in desktop.inner_text("#bookings")
    back = desktop.get_by_role("button", name="Вернуться к расписанию")
    back.click()
    assert desktop.is_disabled('#hours [data-value="14"]')
    assert desktop.is_enabled('#hours [data-value="10"]')
    assert desktop.is_disabled("#confirm"), desktop.inner_text("#when")
    assert "Этот интервал уже занят" in desktop.inner_text("#error")
    assert desktop.is_hidden("#proposal")
    assert desktop.locator("#hours [aria-pressed=true]").count() == 0
    desktop.click('#hours [data-value="10"]')
    assert desktop.is_enabled("#confirm")
    assert desktop.inner_text("#error") == ""
    assert desktop.is_visible("#proposal")

    # A refresh must keep a selection that is still available.
    desktop.click("#mine")
    back.click()
    assert "1 января, 10:00–12:00" in desktop.inner_text("#when")
    assert desktop.is_enabled("#confirm")

    desktop.goto(base + "?room=sun&day=2026-01-01&start=10&hours=2")
    desktop.wait_for_selector("#workspace:not([hidden])")
    assert desktop.is_disabled("#confirm")
    assert "Даты обновились" in desktop.inner_text("#error")
    desktop.click("#next")
    assert desktop.is_disabled("#confirm")
    desktop.click('#hours [data-value="14"]')
    assert desktop.is_enabled("#confirm")
    desktop.close()
    phone.close()


def main():
    with TemporaryDirectory() as work, sync_playwright() as pw:
        db = Path(work) / "bookings.db"
        with local_calendar(db) as base:
            browser = pw.chromium.launch(executable_path=os.getenv("BROWSER_EXECUTABLE"))
            verify(browser, base, db)
            browser.close()
    print("Passed: shared Moscow time, lost response, single booking, overlap, move in another tab and expired link")


if __name__ == "__main__":
    main()
