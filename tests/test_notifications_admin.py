import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sportscanner.api.routers.notifications import endpoints

BODY = {"title": "Hello", "message": "World"}
HEADERS = {"Authorization": "Bearer token"}


class _Session:
    def __init__(self, engine):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def add(self, row):
        pass

    commit = lambda self: None
    refresh = lambda self, row: None


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(endpoints.router, prefix="/notifications")
    monkeypatch.setattr(endpoints, "_get_user_id", lambda token: "kp_member")
    monkeypatch.setattr(endpoints, "Session", _Session)
    return TestClient(app)


@pytest.mark.parametrize("admins", ["", " , ", "kp_owner"])
def test_signed_in_non_admin_cannot_write_announcements(client, monkeypatch, admins):
    monkeypatch.setattr(endpoints.settings, "ADMIN_USER_IDS", admins)

    created = client.post("/notifications/admin", json=BODY, headers=HEADERS)
    edited = client.patch("/notifications/admin/1", json=BODY, headers=HEADERS)

    assert (created.status_code, edited.status_code) == (403, 403)


def test_listed_admin_can_write_announcements(client, monkeypatch):
    monkeypatch.setattr(endpoints.settings, "ADMIN_USER_IDS", "kp_owner, kp_member")

    created = client.post("/notifications/admin", json=BODY, headers=HEADERS)

    assert created.status_code == 201
    assert created.json()["title"] == "Hello"
