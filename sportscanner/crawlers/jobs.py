"""Every scheduled job, described once, so any machine can run it.

GitHub Actions and the crawl server both start jobs through this file. Nothing here
knows which machine it is on: the command, its settings, how often it runs and how long
it may take live in `JOBS`, and secrets come from the environment.

    python -m sportscanner.crawlers.jobs list
    python -m sportscanner.crawlers.jobs run badminton
    python -m sportscanner.crawlers.jobs check
    python -m sportscanner.crawlers.jobs units OUT_DIR --jobs server

See deploy/crawl-host/README.md. This module must not import the crawlers or
`sportscanner.variables`: `run` sets their environment first, then starts a new process.
"""

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

_PIPELINE = "sportscanner/crawlers/pipeline.py"
_ROOT = Path(__file__).resolve().parents[2]

# Settings every job needs. The environment wins, so a machine only has to supply
# DB_CONNECTION_STRING.
DEFAULTS = {
    "HTTPX_CLIENT_MAX_CONNECTIONS": "20",
    "HTTPX_CLIENT_MAX_KEEPALIVE_CONNECTIONS": "10",
    "HTTPX_CLIENT_TIMEOUT": "20",
    # Required by the settings class, unused by crawl jobs.
    "CLOUD_FIRESTORE_CREDENTIALS_PATH": "unused",
    "CLOUD_FIRESTORE_PROJECT_ID": "unused",
    "JWT_SECRET": "unused",
    "JWT_ALGORITHM": "HS256",
    "KINDE_DOMAIN": "https://unused.invalid",
    "KINDE_CLIENT_ID": "unused",
}

# Connect to the database only while reading or writing. Aiven allows 20 connections in
# total, shared with the API.
_ONE_CONNECTION = {"DB_POOL_SIZE": "1", "DB_MAX_OVERFLOW": "1"}

# Left out of the sport crawls wherever they run: Matchi has its own job below, and the
# rest refuse data centre addresses and are crawled from a home connection.
_SPORT_ENV = {
    **_ONE_CONNECTION,
    "CRAWL_SKIP_PROVIDERS": "matchi,playtomic,clubspark,mytimeactive,gladstonego-blocked",
}


@dataclass(frozen=True)
class Job:
    name: str
    description: str
    args: Sequence[str]
    # systemd OnCalendar, always UTC whatever the machine's clock is set to.
    schedule: str
    timeout_minutes: int
    # Where it runs today: "server" or "github".
    home: str = "server"
    # Fixed settings. These win over the environment.
    env: Mapping[str, str] = field(default_factory=lambda: _ONE_CONNECTION)


def _sport(name: str) -> Job:
    return Job(
        name=name,
        description=f"{name.capitalize()} crawl",
        args=[_PIPELINE, "--task", name],
        schedule="*:00/15",
        timeout_minutes=14,
        home="github",
        env=_SPORT_ENV,
    )


JOBS: List[Job] = [
    _sport("badminton"),
    _sport("squash"),
    _sport("pickleball"),
    _sport("padel"),
    _sport("tennis"),
    Job(
        "opendata",
        "Operators with an open data feed",
        [_PIPELINE, "--task", "opendata"],
        "*:02/15",
        25,
        home="github",
    ),
    Job(
        "demand",
        "Nightly demand model",
        ["-m", "sportscanner.demand.refresh"],
        "*-*-* 03:40",
        30,
        home="github",
        env={"DB_POOL_SIZE": "1", "DB_MAX_OVERFLOW": "0"},
    ),
    # Offset from the sport crawls so they do not compete for database connections.
    Job(
        "matchi-uel",
        "Matchi and UEL SportsDock crawl",
        [
            "-m",
            "sportscanner.crawlers.local_residential",
            "--only",
            "matchi,uelsportsdock",
        ],
        "*:10/15",
        12,
        env={
            **_ONE_CONNECTION,
            # local_residential defaults to 8 to protect a home connection.
            "CRAWLER_MAX_CONCURRENT_REQUESTS_PER_PROVIDER": "20",
        },
    ),
    Job(
        "bookteq",
        "Bookteq schools and halls",
        [_PIPELINE, "--task", "bookteq"],
        "*:05/15",
        50,
    ),
    # Legend feeds rate-limit bursts; paced pages and a resumable first pass need
    # the crawl server's persistent state directory.
    Job(
        "legend",
        "Legend OpenActive feeds",
        [_PIPELINE, "--task", "legend"],
        "*:06/15",
        25,
    ),
    Job(
        "leisurehub",
        "Leisure Hub councils",
        [_PIPELINE, "--task", "leisurehub"],
        "*:18",
        50,
    ),
    Job(
        "gladstone-prices",
        "Gladstone Go court prices",
        [_PIPELINE, "--task", "gladstoneprices"],
        "*-*-* 03:35",
        120,
    ),
    Job(
        "planning",
        "Planning snapshots from PlanIt",
        ["-m", "sportscanner.crawlers.github", "planning"],
        "*-*-* 02:20",
        150,
    ),
    Job(
        "placesleisure-feed",
        "Places Leisure open data feed",
        [_PIPELINE, "--task", "placesleisurefeed"],
        "*:08/15",
        12,
    ),
    # Its feed often drops the connection from GitHub's machines.
    Job(
        "courtside",
        "Courtside open data feed",
        [_PIPELINE, "--task", "courtside"],
        "*:12/15",
        14,
    ),
    # Counts the free courts, which the Places Leisure feed does not. The provider allows about
    # 30 requests a minute per address, so the crawl needs GitHub's eight machines. This
    # job only starts it.
    Job(
        "placesleisure",
        "Start the Places Leisure crawl on GitHub",
        ["-m", "sportscanner.crawlers.github", "placesleisure"],
        "00/2:47",
        2,
    ),
]


def select(names: str) -> List[Job]:
    """`server`, `github`, `all` or job names, comma separated."""
    wanted = {name.strip() for name in names.split(",") if name.strip()}
    known = {job.name for job in JOBS} | {job.home for job in JOBS} | {"all"}
    unknown = wanted - known
    if unknown or not wanted:
        raise SystemExit(
            f"Unknown job(s): {', '.join(sorted(unknown)) or '(none given)'}. "
            f"Choose from: {', '.join(sorted(known))}"
        )
    return [job for job in JOBS if {"all", job.home, job.name} & wanted]


def environment(job: Job, base: Mapping[str, str]) -> Dict[str, str]:
    return {**DEFAULTS, "PYTHONUNBUFFERED": "1", **base, **job.env}


def run(name: str) -> int:
    job = next((job for job in JOBS if job.name == name), None)
    if job is None:
        raise SystemExit(
            f"Unknown job: {name}. Choose from: {', '.join(j.name for j in JOBS)}"
        )
    return subprocess.call(
        [sys.executable, *job.args], cwd=_ROOT, env=environment(job, os.environ)
    )


def units(job: Job) -> Dict[str, str]:
    """systemd service and timer, by file name."""
    name = f"sportscanner-{job.name}"
    return {
        f"{name}.service": f"""# Written by crawl-host. Edit sportscanner/crawlers/jobs.py instead.
[Unit]
Description=Sportscanner: {job.description}
Wants=network-online.target
After=network-online.target docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/crawl-host _run {job.name}
# After a timeout the container would otherwise carry on.
ExecStopPost=-/bin/sh -c 'docker rm --force {name} >/dev/null 2>&1'
TimeoutStartSec={job.timeout_minutes}min
""",
        f"{name}.timer": f"""# Written by crawl-host. Edit sportscanner/crawlers/jobs.py instead.
[Unit]
Description=Schedule for {name}

[Timer]
OnCalendar={job.schedule} UTC
AccuracySec=15s
Persistent=true

[Install]
WantedBy=timers.target
""",
    }


def check() -> int:
    """Read-only: can this machine reach the database and GitHub with its settings?"""
    for key, value in DEFAULTS.items():
        os.environ.setdefault(key, value)
    from sqlalchemy import create_engine, text

    ok = True
    url = os.environ.get("DB_CONNECTION_STRING", "")
    if not url.startswith("postgresql://"):
        print("database: DB_CONNECTION_STRING must start with postgresql://, no quotes")
        ok = False
    else:
        try:
            with create_engine(
                url, connect_args={"connect_timeout": 15}
            ).connect() as connection:
                venues = connection.execute(text("SELECT count(*) FROM sportsvenue"))
                print(f"database: ok, {venues.scalar()} venues")
        except Exception as exc:
            # Only the type: the message can repeat the connection string.
            print(f"database: FAILED ({type(exc).__name__})")
            ok = False

    chosen = select(os.environ.get("CRAWL_JOBS") or "server")
    if any("sportscanner.crawlers.github" in job.args for job in chosen):
        from sportscanner.crawlers.github import check as check_github

        problem = check_github()
        print(f"github: {problem or 'ok'}")
        ok = ok and not problem
    return 0 if ok else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Show every job")
    commands.add_parser("check", help="Test the settings without changing anything")
    commands.add_parser("run", help="Run one job now").add_argument("job")
    write = commands.add_parser("units", help="Write systemd units")
    write.add_argument("directory", type=Path)
    write.add_argument("--jobs", default="server")
    args = parser.parse_args(argv)

    if args.command == "run":
        return run(args.job)
    if args.command == "check":
        return check()
    if args.command == "units":
        for job in select(args.jobs):
            for filename, content in units(job).items():
                (args.directory / filename).write_text(content)
        return 0
    for job in JOBS:
        print(f"{job.name:<17} {job.home:<7} {job.schedule:<12} {job.description}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
