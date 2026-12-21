# Server crawler

Runs the providers that block GitHub Actions but answer from this server:
Everyone Active, Matchi and UEL SportsDock. ClubSpark, Playtomic, Mytime Active
and most Gladstone Go sites block this server too, so they stay on the laptop
worker. Check again at any time with `python scripts/probe_providers.py`, which
never touches the database.

## Install

```bash
git clone https://github.com/sportscanner/app-crawlers ~/services/sportscanner-crawler
cd ~/services/sportscanner-crawler
uv venv --python 3.11 .venv && uv pip install -r requirements.txt -e .
sudo cp deploy/server-crawler/*.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sportscanner-crawl.timer sportscanner-planning.timer
```

Settings live in `/etc/sportscanner/crawler.env` (root only, mode 600). It needs
the variables in `.example.env`. Only `DB_CONNECTION_STRING` has to be real: the
crawler does not use the Kinde, JWT or Firestore values. Set `DB_POOL_SIZE=1` and
`DB_MAX_OVERFLOW=1`, because the database allows 20 connections in total.

Each run pulls `main` first. If `requirements.txt` changes, or these unit files
do, repeat the matching install step.

## Planning snapshots

`sportscanner-planning.timer` rebuilds the `/insights/planning` data from PlanIt
every night and uploads it to the `planning-data` release with the `gh` login of
the `ubuntu` user. It runs here because PlanIt rate-limits GitHub's shared runner
addresses. PlanIt may also ask this server to wait up to an hour between pages;
the script waits exactly as long as asked and gives up after 90 minutes in total,
in which case the sports that did finish are still published.

## Operate

```bash
systemctl list-timers sportscanner-crawl.timer   # next and last run
journalctl -u sportscanner-crawl -n 50           # recent output
sudo systemctl start sportscanner-crawl          # run now
sudo systemctl disable --now sportscanner-crawl.timer   # stop
```
