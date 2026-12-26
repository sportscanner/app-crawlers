"""The two jobs that need GitHub: publish planning snapshots, start Places Leisure.

Uses the API with GITHUB_TOKEN, so a server needs no `gh` login of its own.
"""

import os
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

import httpx

REPO = "sportscanner/app-crawlers"
_RELEASE = "planning-data"


def _client() -> httpx.Client:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("GITHUB_TOKEN is not set, see deploy/crawl-host/README.md")
    return httpx.Client(
        base_url=f"https://api.github.com/repos/{REPO}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        },
        timeout=60,
        follow_redirects=True,
    )


def check() -> Optional[str]:
    """What is wrong with the token, or None."""
    if not os.environ.get("GITHUB_TOKEN"):
        return "GITHUB_TOKEN is not set (planning and placesleisure need it)"
    try:
        with _client() as client:
            response = client.get("")
    except httpx.HTTPError as exc:
        return f"FAILED ({type(exc).__name__})"
    if response.status_code != 200:
        return f"FAILED (GitHub answered {response.status_code})"
    if not response.json().get("permissions", {}).get("push"):
        return "FAILED (the token cannot write to this repository)"
    return None


def start_workflow(filename: str, client: Optional[httpx.Client] = None) -> None:
    with client or _client() as api:
        api.post(
            f"/actions/workflows/{filename}/dispatches", json={"ref": "main"}
        ).raise_for_status()
    print(f"Started {filename}")


def publish(files: List[Path], client: Optional[httpx.Client] = None) -> None:
    """Replace the files of the rolling planning release."""
    with client or _client() as api:
        found = api.get(f"/releases/tags/{_RELEASE}")
        if found.status_code == 404:
            found = api.post(
                "/releases",
                json={
                    "tag_name": _RELEASE,
                    "name": "Planning snapshots",
                    "body": "Daily PlanIt snapshots for /insights/planning.",
                    "make_latest": "false",
                },
            )
        found.raise_for_status()
        release = found.json()
        existing = {asset["name"]: asset["id"] for asset in release["assets"]}
        upload_url = release["upload_url"].split("{")[0]
        for path in files:
            if path.name in existing:
                api.delete(f"/releases/assets/{existing[path.name]}").raise_for_status()
            api.post(
                upload_url,
                params={"name": path.name},
                content=path.read_bytes(),
                headers={"Content-Type": "application/gzip"},
            ).raise_for_status()
            print(f"Published {path.name}")


def refresh_planning() -> int:
    """Rebuild the snapshots and publish whichever sports finished."""
    from sportscanner.insights import refresh_planning as planning

    status = 0
    with tempfile.TemporaryDirectory() as folder:
        try:
            planning.main(output_dir=Path(folder))
        except Exception as exc:
            print(f"Planning refresh stopped early: {exc!r}", file=sys.stderr)
            status = 1
            # The sport it stopped on may be half written.
        files = [path for path in sorted(Path(folder).glob("*.json.gz")) if _whole(path)]
        if files:
            publish(files)
    return status


def _whole(path: Path) -> bool:
    import gzip
    import json

    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            json.load(handle)
        return True
    except (OSError, EOFError, ValueError):
        return False


if __name__ == "__main__":
    task = sys.argv[1] if len(sys.argv) == 2 else ""
    if task == "planning":
        sys.exit(refresh_planning())
    if task == "placesleisure":
        start_workflow("places-leisure-pipeline.yml")
        sys.exit(0)
    sys.exit("usage: python -m sportscanner.crawlers.github planning|placesleisure")
