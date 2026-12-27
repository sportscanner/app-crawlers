import gzip
import json
import os
import subprocess
import sys

import httpx
import pytest

from sportscanner.crawlers import github, jobs


def test_groups_cover_every_job_once():
    names = [job.name for job in jobs.JOBS]
    assert len(names) == len(set(names))
    assert jobs.select("all") == jobs.JOBS
    assert {j.name for j in jobs.select("server,github")} == set(names)
    assert [j.name for j in jobs.select("tennis, bookteq")] == ["tennis", "bookteq"]


@pytest.mark.parametrize("names", ["", "badmington", "server,nope"])
def test_a_typo_is_refused(names):
    with pytest.raises(SystemExit):
        jobs.select(names)


def test_environment_order():
    job = jobs.select("badminton")[0]
    env = jobs.environment(
        job, {"HTTPX_CLIENT_TIMEOUT": "60", "DB_POOL_SIZE": "9", "SECRET": "x"}
    )
    assert env["HTTPX_CLIENT_TIMEOUT"] == "60"  # a machine may override a default
    assert env["DB_POOL_SIZE"] == "1"  # but not the database limit
    assert env["SECRET"] == "x"


def test_sport_jobs_skip_clubspark_everywhere():
    """ClubSpark answers only residential IPs and runs from local_residential.py.
    Every sport crawl (GitHub Actions and the crawl server) must skip it so it never
    sends a doomed 403 request from a data centre."""
    sports = {"badminton", "squash", "tennis", "padel", "pickleball"}
    sport_jobs = [j for j in jobs.JOBS if set(j.args) & sports and "--task" in j.args]
    assert sport_jobs  # guard against the shape changing silently
    for job in sport_jobs:
        skip = jobs.environment(job, {}).get("CRAWL_SKIP_PROVIDERS", "")
        names = {name.strip() for name in skip.split(",")}
        assert "clubspark" in names, f"{job.name} would attempt ClubSpark"


def test_a_database_address_is_the_only_setting_a_machine_must_supply(tmp_path):
    env = jobs.environment(
        jobs.select("badminton")[0],
        {
            "PATH": os.environ["PATH"],
            "ENV": "prod",
            "PYTHONPATH": str(jobs._ROOT),
            "DB_CONNECTION_STRING": "postgresql://x:x@127.0.0.1:1/x",
        },
    )
    code = "from sportscanner.variables import settings; print(settings.DB_POOL_SIZE)"
    done = subprocess.run(
        [sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True, text=True
    )
    assert done.stdout.strip() == "1", done.stderr


def test_every_pipeline_task_exists():
    pipeline = (jobs._ROOT / jobs._PIPELINE).read_text()
    for job in jobs.JOBS:
        if "--task" in job.args:
            assert f'"{job.args[-1]}"' in pipeline


def test_units_are_written_for_the_chosen_jobs_only(tmp_path):
    assert jobs.main(["units", str(tmp_path), "--jobs", "bookteq,demand"]) == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "sportscanner-bookteq.service",
        "sportscanner-bookteq.timer",
        "sportscanner-demand.service",
        "sportscanner-demand.timer",
    ]
    assert (
        "OnCalendar=*-*-* 03:40 UTC"
        in (tmp_path / "sportscanner-demand.timer").read_text()
    )


def test_publish_replaces_an_existing_file(tmp_path):
    path = tmp_path / "padel.json.gz"
    path.write_bytes(gzip.compress(json.dumps({}).encode()))
    calls = []

    def answer(request):
        calls.append((request.method, request.url.host, request.url.path))
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "assets": [{"name": "padel.json.gz", "id": 7}],
                    "upload_url": "https://uploads.github.com/r/1/assets{?name,label}",
                },
            )
        return httpx.Response(204 if request.method == "DELETE" else 201)

    client = httpx.Client(
        base_url="https://api.github.com/repos/a/b",
        transport=httpx.MockTransport(answer),
    )
    github.publish([path], client)
    assert calls == [
        ("GET", "api.github.com", "/repos/a/b/releases/tags/planning-data"),
        ("DELETE", "api.github.com", "/repos/a/b/releases/assets/7"),
        ("POST", "uploads.github.com", "/r/1/assets"),
    ]


def test_a_stopped_refresh_publishes_only_whole_files(monkeypatch):
    from sportscanner.insights import refresh_planning

    def stop_early(output_dir):
        (output_dir / "padel.json.gz").write_bytes(gzip.compress(b"{}"))
        (output_dir / "tennis.json.gz").write_bytes(gzip.compress(b"{}" * 500)[:20])
        raise RuntimeError("rate limited")

    published = []
    monkeypatch.setattr(refresh_planning, "main", stop_early)
    monkeypatch.setattr(
        github, "publish", lambda files: published.extend(f.name for f in files)
    )
    assert github.refresh_planning() == 1
    assert published == ["padel.json.gz"]


def test_every_open_data_operator_has_exactly_one_job(monkeypatch):
    from sportscanner.crawlers import pipeline
    from sportscanner.crawlers.parsers.leisurecloud.sources import COURTSIDE, SOURCES

    read = []
    monkeypatch.setattr(pipeline, "get_all_sports_venues", lambda _engine: [])
    monkeypatch.setattr(
        pipeline, "_load_open_data", lambda source, *_: read.append(source.name) or True
    )
    assert pipeline.open_data_scraping_pipeline()
    assert COURTSIDE.name not in read
    assert pipeline.open_data_scraping_pipeline([COURTSIDE])
    assert sorted(read) == sorted(source.name for source in SOURCES)
