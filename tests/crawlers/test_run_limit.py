"""A stuck laptop crawl ends itself, or launchd never starts another."""

import os
import socket
import subprocess
import sys
import threading

import pytest

from sportscanner.crawlers import local_residential

STUCK_RUN = """
import sys
from sqlalchemy import text
from sportscanner.crawlers import local_residential
from sportscanner.storage.postgres.database import engine

def stuck(_args, _providers):
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))

local_residential._run = stuck
local_residential._max_run_seconds = lambda _names: 2
sys.exit(local_residential.main(["--only", "gladstonego"]))
"""


@pytest.fixture
def silent_database():
    """Accepts a login, then never answers a query."""
    listener = socket.create_server(("127.0.0.1", 0))
    queried = threading.Event()
    held = []

    def serve():
        connection, _ = listener.accept()
        held.append(connection)
        size = int.from_bytes(connection.recv(4), "big")
        body = connection.recv(size - 4)
        if body == (80877103).to_bytes(4, "big"):  # asks for SSL first
            connection.sendall(b"N")
            size = int.from_bytes(connection.recv(4), "big")
            connection.recv(size - 4)
        settings = [b"client_encoding\0UTF8\0", b"DateStyle\0ISO, DMY\0"]
        messages = [(b"R", bytes(4)), *((b"S", value) for value in settings), (b"Z", b"I")]
        for kind, body in messages:
            connection.sendall(kind + (len(body) + 4).to_bytes(4, "big") + body)
        if connection.recv(1024):
            queried.set()

    threading.Thread(target=serve, daemon=True).start()
    yield listener.getsockname()[1], queried
    for connection in held:
        connection.close()
    listener.close()


def test_a_run_stuck_on_the_database_is_ended(silent_database, tmp_path):
    port, queried = silent_database
    result = subprocess.run(
        [sys.executable, "-c", STUCK_RUN],
        env={
            **os.environ,
            "DB_CONNECTION_STRING": f"postgresql://u:p@127.0.0.1:{port}/x",
            "CRAWL_STATE_DIR": str(tmp_path),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert queried.is_set(), result.stderr
    assert result.returncode == 1
    assert "stopping it" in result.stdout
    assert "in stuck" in result.stderr  # says where it was waiting


def test_a_finished_run_is_left_alone(monkeypatch, tmp_path):
    ended = []
    monkeypatch.setattr(local_residential, "LOG_DIR", tmp_path)
    monkeypatch.setattr(local_residential, "_stop_stuck_run", ended.append)
    monkeypatch.setattr(local_residential, "_max_run_seconds", lambda _names: 0.2)
    monkeypatch.setattr(local_residential, "_run", lambda _args, _names: 0)
    assert local_residential.main(["--only", "gladstonego"]) == 0
    threading.Event().wait(0.5)
    assert ended == []


@pytest.mark.parametrize(
    "providers, minutes",
    [(["gladstonego", "matchi"], 45), (["playtomic"], 90), (["matchi", "placesleisure"], 110)],
)
def test_slow_providers_get_longer(providers, minutes):
    assert local_residential._max_run_seconds(providers) == minutes * 60
