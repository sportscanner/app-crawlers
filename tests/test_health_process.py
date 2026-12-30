from fastapi import FastAPI
from fastapi.testclient import TestClient

from sportscanner.api.routers.health.endpoints import router


def test_process_health_reports_memory_and_start():
    app = FastAPI()
    app.include_router(router, prefix="/health")
    body = TestClient(app).get("/health/process").json()
    assert set(body) == {"started_at", "memory_mb", "memory_peak_mb"}
    assert body["memory_mb"] is None or body["memory_peak_mb"] >= body["memory_mb"] > 0
