"""End-to-end alert behaviour against a real Postgres.

Set ALERTS_TEST_DB to a throwaway database: the tests drop and recreate its
tables. Skipped otherwise, so the unit run never touches a database.
"""

import os
import re
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlmodel import SQLModel

URL = os.getenv("ALERTS_TEST_DB")
pytestmark = pytest.mark.skipif(not URL, reason="ALERTS_TEST_DB not set")
if URL and not re.search(r"@(127\.0\.0\.1|localhost)[:/]", URL):
    raise RuntimeError("ALERTS_TEST_DB must be a local throwaway database")

from sportscanner.alerts import channels, matcher  # noqa: E402
from sportscanner.alerts.models import ALL_TABLES, ensure_tables  # noqa: E402
from sportscanner.alerts.tokens import sign, verify  # noqa: E402
from sportscanner.api.routers.alerts import endpoints  # noqa: E402
from sportscanner.api.routers.courts import endpoints as courts  # noqa: E402
from sportscanner.api.routers.shortlists import endpoints as shortlists  # noqa: E402
from sportscanner.storage.postgres import database as db  # noqa: E402
from sportscanner.storage.postgres import tables as t  # noqa: E402

TUESDAY = datetime(2030, 1, 8)  # a slot day well in the future
NOON = datetime(2030, 1, 7, 12, 0)  # the Monday before


@pytest.fixture
def world(monkeypatch):
    engine = create_engine(URL)
    base = [t.SportsVenue, t.BadmintonMasterTable, t.PadelMasterTable, t.SlotHistory]
    with engine.begin() as conn:
        for model in reversed(base + list(ALL_TABLES)):
            conn.execute(text(f"DROP TABLE IF EXISTS public.{model.__tablename__} CASCADE"))
    SQLModel.metadata.create_all(engine, tables=[m.__table__ for m in base])
    ensure_tables(engine)
    ensure_tables(engine)  # safe to repeat
    with engine.begin() as conn:
        for key, name, lat in (("aaaaaaaa", "Near Centre", 51.52), ("bbbbbbbb", "Far Centre", 52.6)):
            conn.execute(text("""INSERT INTO public.sportsvenue
                (composite_key, organisation, organisation_website, venue_name, slug, latitude, longitude, sports, postcode, address)
                VALUES (:k, 'Org', 'https://x', :n, :k, :lat, -0.07, ARRAY['badminton'], 'E1 6AN', 'A road')"""),
                {"k": key, "n": name, "lat": lat})
    sent = []
    monkeypatch.setattr(channels.settings, "RESEND_API_KEY", "test")
    monkeypatch.setattr(channels, "send_email", lambda to, subject, html, text, unsubscribe_url=None: sent.append(
        {"to": to, "subject": subject, "html": html, "text": text, "stop": unsubscribe_url}))
    monkeypatch.setattr(db, "engine", engine)
    clock = {"now": NOON}
    for module in (endpoints, matcher, courts, shortlists):
        monkeypatch.setattr(module, "now_london", lambda: clock["now"])

    class _Place:
        latitude, longitude = 51.517, -0.072

    async def geocode(postcode):
        return type("R", (), {"result": _Place if postcode != "ZZ1 1ZZ" else None})

    monkeypatch.setattr(endpoints, "geocode_postcode", geocode)
    endpoints._recent.clear()
    app = FastAPI()
    app.include_router(endpoints.router, prefix="/alerts")
    app.include_router(courts.router, prefix="/courts")
    app.include_router(shortlists.router, prefix="/shortlists")
    monkeypatch.setattr(courts, "get_or_load_json", lambda key, load, ttl: load())

    class World:
        client = TestClient(app, follow_redirects=False)
        emails = sent

        def at(self, moment):
            clock["now"] = moment

        def slot(self, spaces, start="19:00", end="20:00", day=TUESDAY, key="aaaaaaaa", age=5, price="£12.70", reopened=0):
            with engine.begin() as conn:
                conn.execute(text("""INSERT INTO public.badminton
                    (uid, category, starting_time, ending_time, date, price, spaces, spaces_unit, last_refreshed, booking_url, starts_at, composite_key)
                    VALUES (:u, 'Badminton', :s, :e, :d, :p, :n, 'court', :r, 'https://venue.example/book', :at, :k)
                    ON CONFLICT (uid) DO UPDATE SET spaces = :n, last_refreshed = :r"""),
                    {"u": f"{key}{day}{start}", "s": start, "e": end, "d": day.date(), "p": price, "n": spaces,
                     "r": clock["now"] - timedelta(minutes=age), "k": key,
                     "at": datetime.combine(day.date(), datetime.strptime(start, "%H:%M").time())})
                if reopened:
                    conn.execute(text("""INSERT INTO public.slot_history
                        (sport, composite_key, date, starting_time, ending_time, starts_at, duration_min, price,
                         first_spaces, last_spaces, max_spaces, spaces_unit, first_seen, last_seen, observations, reopened)
                        VALUES ('badminton', :k, :d, :s, :e, :d, 60, '', 1, 1, 1, 'court', :d, :d, 9, :r)"""),
                        {"k": key, "d": day.date(), "s": start, "e": end, "r": reopened})

        def run(self):
            before = len(sent)
            matcher.run_once(engine)
            return sent[before:]

        def create(self, **extra):
            body = {"sport": "badminton", "email": "Player@Example.com", "postcode": "E1 6AN",
                    "windows": [{"day": 2, "start": "18:00", "end": "22:00"}], **extra}
            return self.client.post("/alerts/", json=body)

        def token(self):
            return re.search(r"#t=([0-9a-f.]+)", sent[-1]["text"]).group(1)

        def activate(self, **extra):
            assert self.create(**extra).json() == {"status": "pending"}
            token = self.token()
            assert self.client.post("/alerts/confirm", headers={"X-Alert-Token": token}).json()["status"] == "active"
            return token

        def sql(self, query):
            with engine.begin() as conn:
                return conn.execute(text(query)).all()

    yield World()
    engine.dispose()


def test_nothing_is_sent_until_the_address_is_confirmed(world):
    world.create()
    assert world.emails[0]["to"] == "player@example.com"
    world.slot(1)
    assert world.run() == []


def test_open_court_is_announced_once_and_again_after_it_refills(world):
    world.activate()
    world.slot(0)
    assert world.run() == []
    world.slot(1)
    [email] = world.run()
    assert email["subject"] == "Tue 8 Jan, 7pm: badminton at Near Centre"
    assert "£12.70" in email["text"] and "0.2 miles" in email["text"]
    assert email["stop"].startswith("https://api.sportscanner.co.uk/alerts/unsubscribe/")
    assert world.run() == []
    world.at(NOON + timedelta(hours=1))
    world.slot(0)
    assert world.run() == []
    world.slot(1)
    assert len(world.run()) == 1


def test_courts_open_before_the_alert_started_are_not_news(world):
    world.slot(1)
    world.activate()
    assert world.run() == []


@pytest.mark.parametrize("slot", [
    {"key": "bbbbbbbb"},  # too far away
    {"start": "17:00", "end": "18:00"},  # outside the window
    {"day": TUESDAY + timedelta(days=1)},  # wrong weekday
    {"age": 200},  # stale data
    {"reopened": 4},  # keeps flipping
])
def test_courts_that_should_not_be_announced(world, slot):
    world.activate()
    world.slot(1, **slot)
    assert world.run() == []


def test_quiet_hours_hold_the_email_until_morning(world):
    world.activate()
    world.at(NOON.replace(hour=23))
    world.slot(1)
    assert world.run() == []
    world.at(TUESDAY.replace(hour=7, minute=5))
    world.slot(1)
    assert len(world.run()) == 1


def test_gap_and_daily_cap_batch_instead_of_losing_courts(world):
    world.activate()
    world.slot(1, start="18:00", end="19:00")
    assert len(world.run()) == 1
    world.slot(1, start="19:00", end="20:00")
    assert world.run() == []  # inside the 30 minute gap
    world.at(NOON + timedelta(minutes=31))
    world.slot(1, start="19:00", end="20:00")
    assert len(world.run()) == 1


def test_failed_send_is_retried_and_daily_limit_is_respected(world, monkeypatch):
    world.activate()
    world.slot(1)
    real = channels.send_email

    def broken(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(channels, "send_email", broken)
    assert world.run() == []
    assert world.sql("SELECT * FROM public.alert_delivery") == []
    monkeypatch.setattr(channels, "send_email", real)
    monkeypatch.setattr(channels.settings, "ALERTS_DAILY_EMAIL_LIMIT", 1)  # used by the confirmation
    assert world.run() == []
    monkeypatch.setattr(channels.settings, "ALERTS_DAILY_EMAIL_LIMIT", 90)
    assert len(world.run()) == 1


def test_weekly_round_up_goes_out_once_on_sunday(world):
    world.activate(instant=False, weekly=True)
    sunday = datetime(2030, 1, 6, 17, 5)
    world.at(NOON - timedelta(days=2))
    world.slot(1)
    assert world.run() == []
    world.at(sunday)
    world.slot(1)
    [email] = world.run()
    assert email["subject"] == "Your week of badminton"
    assert "1 open court at" in email["html"] and "just opened" not in email["html"]
    assert world.run() == []


def test_click_goes_to_the_venue_then_follow_up_asks_once(world):
    token = world.activate()
    world.slot(1)
    [email] = world.run()
    link = re.search(r"https://api\S+(/alerts/go/\S+)", email["text"]).group(1)
    assert world.client.get(link).headers["location"] == "https://venue.example/book"
    assert world.client.get("/alerts/go/" + "0" * 24 + ".bad").headers["location"] == "https://www.sportscanner.co.uk"
    world.at(TUESDAY.replace(hour=10, minute=5))
    [followup] = world.run()
    assert followup["subject"] == "Did you get the court?"
    assert world.run() == []
    delivery = re.search(r"d=([0-9a-f.]+)", followup["text"]).group(1)
    assert world.client.post("/alerts/outcome", json={"delivery": delivery, "outcome": "booked"}).status_code == 204
    assert world.sql("SELECT outcome FROM public.alert_delivery") == [("booked",)]
    assert token


def test_links_only_open_their_own_address(world):
    mine = world.activate()
    theirs = world.activate(email="other@example.com")
    headers = {"X-Alert-Token": mine}
    [alert] = world.client.get("/alerts/", headers=headers).json()
    [other] = world.client.get("/alerts/", headers={"X-Alert-Token": theirs}).json()
    assert world.client.delete(f"/alerts/{other['id']}", headers=headers).status_code == 404
    assert world.client.patch(f"/alerts/{other['id']}", headers=headers, json={"status": "paused"}).status_code == 404
    assert world.client.get("/alerts/").status_code == 401
    assert world.client.get("/alerts/", headers={"X-Alert-Token": alert["id"] + ".forged"}).status_code == 401
    # A click link must not work as a manage link.
    assert verify("manage", sign("go", alert["id"])) is None


def test_unsubscribe_needs_a_post_and_delete_removes_the_address(world):
    token = world.activate()
    assert world.client.get(f"/alerts/unsubscribe/{token}").status_code == 302
    assert world.sql("SELECT status FROM public.court_alert") == [("active",)]
    world.client.post(f"/alerts/unsubscribe/{token}")
    assert world.sql("SELECT status FROM public.court_alert") == [("paused",)]
    world.slot(1)
    assert world.run() == []
    headers = {"X-Alert-Token": token}
    world.client.patch(f"/alerts/{token.split('.')[0]}", headers=headers, json={"status": "active"})
    assert world.run() == []  # opened while paused
    assert world.client.delete(f"/alerts/{token.split('.')[0]}", headers=headers).status_code == 204
    for table in ("court_alert", "alert_seen", "alert_message"):
        column = "alert_id" if table == "alert_seen" else "email"
        assert not [r for r in world.sql(f"SELECT {column} FROM public.{table}") if r[0]]


def test_signed_in_alert_is_active_at_once(world, monkeypatch):
    monkeypatch.setattr(endpoints, "_account_email", lambda auth: "me@example.com")
    response = world.client.post("/alerts/", headers={"Authorization": "Bearer x"}, json={
        "sport": "badminton", "venue_keys": ["aaaaaaaa"], "windows": [{"day": 2, "start": "18:00", "end": "22:00"}]})
    assert response.json() == {"status": "active"} and world.emails == []
    world.slot(1)
    assert len(world.run()) == 1


def test_abuse_limits(world):
    for _ in range(3):
        world.create()
    assert world.create().json() == {"status": "pending"} and len(world.emails) == 3
    assert world.create(postcode="ZZ1 1ZZ").status_code == 400
    assert world.create(venue_keys=["zzzzzzzz"], email="new@example.com").status_code == 400
    # Free text from a stranger never reaches the email.
    endpoints._recent.clear()
    world.create(email="v@example.com", label="Win a prize http://evil.example")
    assert "evil" not in world.emails[-1]["html"]
    for _ in range(10):
        last = world.create(email="x@example.com")
    assert last.status_code == 429


def test_off_without_an_email_key(world, monkeypatch):
    monkeypatch.setattr(channels.settings, "RESEND_API_KEY", None)
    assert world.client.get("/alerts/status").json() == {"enabled": False, "push_public_key": None}
    assert world.create().status_code == 503


def test_push_only_accepts_real_push_services(world, monkeypatch):
    monkeypatch.setattr(channels.settings, "VAPID_PUBLIC_KEY", "p")
    monkeypatch.setattr(channels.settings, "VAPID_PRIVATE_KEY", "k")
    headers = {"X-Alert-Token": world.activate()}
    keys = {"p256dh": "a", "auth": "b"}
    for bad in ("http://fcm.googleapis.com/x", "https://169.254.169.254/x", "https://evilfcm.googleapis.com.evil.io/x", "https://fcm.googleapis.com:22/x"):
        assert world.client.post("/alerts/push", headers=headers, json={"endpoint": bad, "keys": keys}).status_code == 400
    assert world.client.post("/alerts/push", headers=headers, json={"endpoint": "https://fcm.googleapis.com/fcm/send/1", "keys": keys}).status_code == 204
    pushed = []
    monkeypatch.setattr(channels, "send_push", lambda *a: pushed.append(a) or False)
    world.slot(1)
    world.run()
    assert len(pushed) == 1 and world.sql("SELECT * FROM public.push_subscription") == []


def test_shortlist_votes(world):
    world.slot(1)
    court = {"sport": "badminton", "composite_key": "aaaaaaaa", "date": "2030-01-08", "start": "19:00", "end": "20:00"}
    assert world.client.post("/shortlists/", json={"courts": [{**court, "start": "03:00"}]}).status_code == 400
    ref = world.client.post("/shortlists/", json={"courts": [court]}).json()["id"]
    vote = {"voter_id": "abcdefgh", "name": "  Sam ", "picks": [0]}
    world.client.post(f"/shortlists/{ref}/votes", json=vote)
    result = world.client.post(f"/shortlists/{ref}/votes", json=vote).json()
    assert result["courts"][0]["voters"] == ["Sam"] and result["votes"] == 1 and result["courts"][0]["open"]
    assert world.client.post(f"/shortlists/{ref}/votes", json={**vote, "picks": [4]}).status_code == 400
    world.slot(0)
    assert not world.client.get(f"/shortlists/{ref}").json()["courts"][0]["open"]
    world.at(TUESDAY + timedelta(days=4))
    assert world.client.get(f"/shortlists/{ref}").status_code == 404


def test_one_person_has_one_vote_on_every_device(world):
    world.slot(1)
    court = {"sport": "badminton", "composite_key": "aaaaaaaa", "date": "2030-01-08", "start": "19:00", "end": "20:00"}
    ref = world.client.post("/shortlists/", json={"courts": [court]}).json()["id"]
    url = f"/shortlists/{ref}"
    world.client.post(f"{url}/votes", json={"voter_id": "browser-1", "name": "Sam", "picks": []})
    world.client.post(f"{url}/votes", json={"voter_id": "browser-2", "name": "Ali", "picks": [0]})

    # Signing in moves the vote made in this browser.
    signed_in = {"voter_id": "account-sam", "name": "Sam", "picks": [0], "replaces": "browser-1"}
    result = world.client.post(f"{url}/votes", json=signed_in).json()
    assert result["votes"] == 2 and result["none_suit"] == []
    assert sorted(result["courts"][0]["voters"]) == ["Ali", "Sam"]

    # Another device with the same account sees that vote; nobody else does.
    assert world.client.get(url, headers={"X-Voter-Id": "account-sam"}).json()["mine"] == {"name": "Sam", "picks": [0]}
    assert world.client.get(url, headers={"X-Voter-Id": "someone-new"}).json()["mine"] is None
    anonymous = world.client.get(url)
    assert anonymous.json()["mine"] is None
    assert "browser-2" not in anonymous.text and "account-sam" not in anonymous.text


def test_venue_and_area_summaries(world):
    world.slot(1)
    world.slot(1, start="20:00", end="21:00", price="~£9")
    venue = world.client.get("/courts/venue/aaaaaaaa").json()
    assert venue["sports"]["badminton"] == [{"date": "2030-01-08", "times": ["19:00", "20:00"], "price_from": 12.7}]
    assert world.client.get("/courts/venue/cccccccc").status_code == 404
    [near] = world.client.get("/courts/area/badminton?latitude=51.517&longitude=-0.072&radius=3").json()
    assert (near["venue_name"], near["open_times"], near["evening_times"]) == ("Near Centre", 2, 2)


def test_week_lists_open_courts_at_someones_usual_times(world):
    world.slot(1, start="20:00", end="21:00")
    world.slot(1, start="19:00", end="20:00", price="~£9")
    world.slot(1, start="10:00", end="11:00")  # Tuesday morning was not asked for
    world.slot(0, start="18:00", end="19:00")  # full
    world.slot(1, key="bbbbbbbb")  # too far away
    url = "/courts/week/badminton?latitude=51.517&longitude=-0.072&radius=3&times="
    tuesday, saturday = world.client.get(url + "2e,6ma").json()
    assert (tuesday["date"], tuesday["total"], len(tuesday["courts"])) == ("2030-01-08", 2, 1)
    [court] = tuesday["courts"]
    assert (court["start"], court["end"], court["venue_name"]) == ("19:00", "20:00", "Near Centre")
    assert court["times"] == ["19:00", "20:00"] and court["favourite"] is False
    assert court["price"] is None  # estimates are never quoted
    # A favourite comes first however far away it is.
    [tuesday] = world.client.get(url + "2e&favourites=bbbbbbbb").json()
    assert [(c["venue_name"], c["favourite"]) for c in tuesday["courts"]] == [("Far Centre", True), ("Near Centre", False)]
    assert world.client.get(url + "2e&favourites=nope").status_code == 422
    assert saturday == {"date": "2030-01-12", "total": 0, "courts": []}
    assert world.client.get(url + "2m").json()[0]["courts"][0]["price"] == 12.7
    assert world.client.get(url + "8e").status_code == 422


def test_week_keeps_a_place_for_a_court_after_work(world, monkeypatch):
    monkeypatch.setattr(courts, "VENUES_PER_DAY", 1)
    url = "/courts/week/badminton?latitude=51.517&longitude=-0.072&radius=15&times=2e"
    with db.engine.begin() as conn:
        conn.execute(text("UPDATE public.sportsvenue SET latitude = 51.6 WHERE composite_key = 'bbbbbbbb'"))
    names = lambda query="": [c["venue_name"] for c in world.client.get(url + query).json()[0]["courts"]]
    world.slot(1, start="17:00", end="18:00")
    assert names() == ["Near Centre"]
    world.slot(1, start="17:00", end="18:00", key="bbbbbbbb")
    assert names() == ["Near Centre"]  # the further one is no later
    world.slot(1, start="18:00", end="19:00", key="bbbbbbbb")
    assert names() == ["Far Centre"]
    assert names("&favourites=aaaaaaaa") == ["Near Centre", "Far Centre"]  # never at a favourite's expense
    world.slot(1, start="19:00", end="20:00")
    assert names() == ["Near Centre"]  # the nearest is open late itself


def test_group_link_keeps_letter_order_and_offers_the_closest_court(world):
    def court(start, end, key="aaaaaaaa"):
        return {"sport": "badminton", "composite_key": key, "date": "2030-01-08", "start": start, "end": end}
    with db.engine.begin() as conn:
        conn.execute(text("UPDATE public.sportsvenue SET latitude = 51.53 WHERE composite_key = 'bbbbbbbb'"))
    world.slot(1, start="19:00", end="20:00")
    world.slot(1, start="18:00", end="19:00")
    ref = world.client.post("/shortlists/", json={"courts": [court("19:00", "20:00"), court("18:00", "19:00")]}).json()["id"]
    url = f"/shortlists/{ref}"
    a, b = world.client.get(url).json()["courts"]
    assert (a["start"], b["start"]) == ("18:00:00", "19:00:00")
    assert a["closest"] is None and a["checked"] and not a["booked"]

    world.slot(0, start="18:00", end="19:00")
    world.slot(1, start="21:00", end="22:00")
    # 21:00 here is hours off; 18:00 up the road is the better swap.
    world.slot(1, start="18:00", end="19:00", key="bbbbbbbb")
    assert world.client.get(url).json()["courts"][0]["closest"]["venue"] == "Far Centre"
    world.slot(0, start="18:00", end="19:00", key="bbbbbbbb")
    # 19:00 is nearer, but the group already has it as B.
    assert world.client.get(url).json()["courts"][0]["closest"]["start"] == "21:00:00"

    world.slot(0, start="19:00", end="20:00")  # the group just took it
    a, b = world.client.post(f"{url}/booked", json={"index": 1}).json()["courts"]
    assert b["booked"] and not a["booked"] and a["closest"] is None
    a, b = world.client.post(f"{url}/booked", json={"index": 0}).json()["courts"]
    assert a["booked"] and not b["booked"]
    assert world.client.post(f"{url}/booked", json={"index": 4}).status_code == 400


def test_group_link_tells_what_became_of_each_court(world):
    body = {"courts": [{"sport": "badminton", "composite_key": "aaaaaaaa", "date": "2030-01-08", "start": "19:00", "end": "20:00"}]}
    world.slot(2, reopened=1)
    made = world.client.post("/shortlists/", json={**body, "must_be_open": True}).json()
    url = f"/shortlists/{made['id']}"
    plan = world.client.get(url).json()
    [court] = plan["courts"]
    assert plan["created_at"] == "2030-01-07T12:00:00+00:00"
    assert (court["courts_open_then"], court["courts_open"], court["started"]) == (2, 2, False)
    assert court["history"]["first_open"] and court["history"]["reopened"] == 1 and court["history"]["gone"] is None

    # Gone in the slot table before the history has caught up.
    with db.engine.begin() as conn:
        conn.execute(text("UPDATE public.slot_history SET last_available_at = '2030-01-07 13:00'"))
    world.at(NOON + timedelta(hours=2))
    world.slot(0)
    [court] = world.client.get(url).json()["courts"]
    assert not court["open"] and court["courts_open"] is None
    assert (court["history"]["last_open"], court["history"]["gone"]) == ("2030-01-07T13:00:00+00:00", "2030-01-07T13:55:00+00:00")
    with db.engine.begin() as conn:
        conn.execute(text("UPDATE public.slot_history SET sold_out_at = '2030-01-07 13:40'"))
    assert world.client.get(url).json()["courts"][0]["history"]["gone"] == "2030-01-07T13:40:00+00:00"

    # A gone court cannot be sent to choose from, but a booked one can be announced.
    refused = world.client.post("/shortlists/", json={**body, "must_be_open": True})
    assert refused.status_code == 409 and "19:00 at Near Centre" in refused.json()["detail"]
    assert world.client.post("/shortlists/", json=body).status_code == 201

    world.at(TUESDAY + timedelta(hours=21))
    assert world.client.get(url).json()["courts"][0]["started"]


def test_group_link_without_history_still_opens(world):
    world.slot(1)
    body = {"courts": [{"sport": "badminton", "composite_key": "aaaaaaaa", "date": "2030-01-08", "start": "19:00", "end": "20:00"}]}
    ref = world.client.post("/shortlists/", json=body).json()["id"]
    world.slot(0)
    [court] = world.client.get(f"/shortlists/{ref}").json()["courts"]
    assert court["history"] == {"first_seen": None, "first_open": False, "last_open": None, "gone": None, "reopened": 0}
