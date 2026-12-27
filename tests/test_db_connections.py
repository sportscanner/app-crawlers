"""The database allows few connections: jobs hold none, the API waits for one."""

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.pool import NullPool, QueuePool

from sportscanner.storage.postgres import database


class _Refused(Exception):
    pass


class _Dialect:
    class dbapi:
        OperationalError = _Refused

    def __init__(self, *failures):
        self.failures = list(failures)
        self.attempts = 0

    def connect(self, *_args, **_kwargs):
        self.attempts += 1
        if self.failures:
            raise _Refused(self.failures.pop(0))
        return "connection"


FULL = "FATAL:  remaining connection slots are reserved for roles with the SUPERUSER attribute"


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(database, "sleep", lambda _seconds: None)


def test_crawl_jobs_hold_no_connection():
    engine = create_engine("sqlite://", **database._pool_options(1, 1))
    assert isinstance(engine.pool, NullPool)


def test_the_api_keeps_its_pool():
    engine = create_engine("postgresql://u:p@localhost/x", **database._pool_options(3, 2))
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == 3


def test_retries_while_the_database_is_full():
    dialect = _Dialect(FULL, FULL)
    assert database._connect_with_retry(dialect, None, [], {}) == "connection"
    assert dialect.attempts == 3


@pytest.mark.parametrize("pool_size, most_seconds", [(3, 3), (1, 90)])
def test_visitors_wait_briefly_and_jobs_wait_longer(monkeypatch, pool_size, most_seconds):
    waited = []
    monkeypatch.setattr(database, "sleep", waited.append)
    monkeypatch.setattr(database.settings, "DB_POOL_SIZE", pool_size)
    with pytest.raises(_Refused):
        database._connect_with_retry(_Dialect(*[FULL] * 20), None, [], {})
    assert most_seconds / 6 < sum(waited) <= most_seconds


def test_gives_up_when_it_stays_full():
    dialect = _Dialect(*[FULL] * 10)
    with pytest.raises(_Refused):
        database._connect_with_retry(dialect, None, [], {})
    assert dialect.attempts == 1 + len(database._retry_delays(database.settings.DB_POOL_SIZE))


def test_other_failures_are_not_retried():
    dialect = _Dialect("password authentication failed")
    with pytest.raises(_Refused):
        database._connect_with_retry(dialect, None, [], {})
    assert dialect.attempts == 1


def test_the_retry_is_attached():
    assert event.contains(database.engine, "do_connect", database._connect_with_retry)


def test_connections_notice_when_the_network_is_gone(monkeypatch):
    """Without these a crawl waited ten hours for a reply that could not arrive."""
    used = {}

    def connect(_dialect, *_args, **params):
        used.update(params)
        raise RuntimeError("not connecting")

    monkeypatch.setattr(type(database.engine.dialect), "connect", connect)
    with pytest.raises(RuntimeError):
        database.engine.connect()
    assert 0 < used["connect_timeout"] <= 30
    assert used["keepalives"] == 1
    silent = used["keepalives_idle"] + used["keepalives_interval"] * used["keepalives_count"]
    assert silent <= 120
    assert used["tcp_user_timeout"] <= 120_000
