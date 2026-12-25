# Crawl server

Everything Sportscanner runs on its own Linux server, and how to move it to
another one. The server only runs scheduled jobs: it hosts no website or API, so
if it stops, nothing goes down, but the data below gets old.

## What runs where

| Where | What | When |
|---|---|---|
| Render | the API | always |
| GitHub Actions | every provider that accepts GitHub's addresses (`crawler-pipeline.yml`), Places Leisure (started by this server), the nightly demand model | every 15 minutes, every 2 hours, nightly |
| This server | Everyone Active, Matchi, UEL SportsDock | :10, :25, :40, :55 |
| This server | Leisure Hub councils (badminton, pickleball, squash) | :18 every hour |
| This server | Bookteq schools and community halls | :05, :20, :35, :50 |
| This server | real court prices for Gladstone venues (the crawls look them up) | 03:35 nightly |
| This server | starts the Places Leisure crawl on GitHub | :47 every 2 hours |
| This server | planning snapshots for `/insights/planning` | 02:20 |
| Laptop (launchd) | Playtomic, Mytime Active, Gladstone Go. Steps in for the server's three providers and Places Leisure only when their data goes stale | 15 minutes to hourly, only while awake |

Server times use the server's clock, which is UTC. The crawl is offset from the
GitHub runs (:00, :15, :30, :45) so they do not compete for database connections.

`crawler-pipeline.yml` sets `CRAWL_SKIP_PROVIDERS` for the five providers that
answer 403 to every GitHub request: Everyone Active, Matchi, Playtomic, ClubSpark
and Mytime Active. `gladstonego-blocked` in the same list skips the 24 Gladstone Go
operators (82 venues) that refuse GitHub and this server. If this server is retired without a replacement, nothing but
the laptop refreshes the first two.

## Which providers accept which address

Measured on 2026-12-21. Providers judge the IP address, so **a new server can get
a different answer**, even with the same host. Test before moving.

| Provider | GitHub Actions | This server (AWS Stockholm) | Home connection |
|---|---|---|---|
| Everyone Active | blocked | works | works |
| Matchi | blocked | works | works |
| UEL SportsDock | works | works | works |
| Playtomic, ClubSpark, Mytime Active | blocked | blocked | works |
| Gladstone Go, the 24 hosts in `CLOUD_BLOCKED_HOSTS` | blocked | blocked | works |
| Gladstone Go, every other host | works, except from Canada East runners (502), which `crawler-pipeline.yml` retries on another runner | works | works |
| Durham (Leisure Hub, 11 centres) | connection times out | connection times out | not tested |
| PlanIt (planning data) | rate limited, never finished | works, rate limited on large downloads | not tested |

## What is on the server

| Path | Purpose | In git? |
|---|---|---|
| `~/services/sportscanner-crawler` | clone of this repo on `main`, with its own `.venv`. Do not edit here: each crawl pulls `main` first | yes |
| `/etc/systemd/system/sportscanner-*.{service,timer}` | copies of the unit files in this folder | yes |
| `/etc/sportscanner/crawler.env` | settings, including the database password. Root only, mode 600 | **no** |
| `/var/lib/sportscanner-bookteq` | where each Bookteq feed was left. No need to copy: without it the next run takes about 20 minutes instead of 30 seconds | no |
| `/var/lib/sportscanner-crawler` | run state and locks. Recreated by itself, no need to copy | no |
| `gh` login of the `ubuntu` user | uploads the planning files to the `planning-data` release, starts the Places Leisure crawl | **no** |

The two rows marked **no** are the only things to carry over by hand. The unit
files assume the user `ubuntu` and the path above; edit them if either differs.

## Set up a new server

Built on Ubuntu 24.04 with Python 3.11 and 16 GB of memory.

1. Install `git`, [`uv`](https://docs.astral.sh/uv/) and
   [`gh`](https://cli.github.com/), then run `gh auth login` as `ubuntu`. The
   login needs write access to this repo (`repo` and `workflow` scopes).

2. Install the code:

   ```bash
   git clone https://github.com/sportscanner/app-crawlers ~/services/sportscanner-crawler
   cd ~/services/sportscanner-crawler
   uv venv --python 3.11 .venv && uv pip install -r requirements.txt -e .
   ```

3. Create the settings file:

   ```bash
   sudo install -d -m 700 /etc/sportscanner
   sudo install -m 600 /dev/null /etc/sportscanner/crawler.env
   sudoedit /etc/sportscanner/crawler.env
   ```

   ```ini
   ENV=prod
   DB_CONNECTION_STRING=postgresql://...   # the only real secret
   DB_POOL_SIZE=1
   DB_MAX_OVERFLOW=1
   HTTPX_CLIENT_MAX_CONNECTIONS=20
   HTTPX_CLIENT_MAX_KEEPALIVE_CONNECTIONS=10
   HTTPX_CLIENT_TIMEOUT=20
   # Required by the settings class, unused by these jobs:
   CLOUD_FIRESTORE_CREDENTIALS_PATH=unused
   CLOUD_FIRESTORE_PROJECT_ID=unused
   JWT_SECRET=unused
   JWT_ALGORITHM=HS256
   KINDE_DOMAIN=https://unused.invalid
   KINDE_CLIENT_ID=unused
   ```

   Get the connection string from the Aiven console. It must start with
   `postgresql://`; Aiven shows `postgres://`, which SQLAlchemy rejects. Keep
   `DB_POOL_SIZE=1`: it makes the job connect only while it reads or writes, and
   the database allows 20 connections in total.

4. Check that the providers accept the new address. This never touches the
   database and does not read the settings file:

   ```bash
   .venv/bin/python scripts/probe_providers.py
   ```

   If Everyone Active or Matchi is blocked, stop here and try another host or
   region.

5. Stop the timers on the old server (last section), then start them on the new
   one:

   ```bash
   sudo cp deploy/server-crawler/*.{service,timer} /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl start sportscanner-crawl    # one run, about 1 minute
   sudo systemctl enable --now sportscanner-crawl.timer sportscanner-leisurehub.timer sportscanner-bookteq.timer sportscanner-gladstone-prices.timer sportscanner-placesleisure.timer sportscanner-planning.timer
   ```

6. Confirm it worked:

   ```bash
   journalctl -u sportscanner-crawl -n 200 | grep "crawl finished"
   ```

   A healthy run lists roughly 13,900 badminton, 13,700 pickleball and 10,300
   squash slots for Everyone Active, and 7,400 padel for Matchi. Zeros mean the
   address is blocked.

7. Delete `/etc/sportscanner/crawler.env` and run `gh auth logout` on the old
   server.

## Day to day

```bash
systemctl list-timers 'sportscanner*'            # last and next runs
journalctl -u sportscanner-crawl -n 50           # recent crawl output
journalctl -u sportscanner-leisurehub -n 50      # last council crawl
journalctl -u sportscanner-bookteq -n 50         # last Bookteq crawl
journalctl -u sportscanner-planning -n 50        # last planning refresh
sudo systemctl start sportscanner-crawl          # crawl now
sudo systemctl disable --now sportscanner-crawl.timer sportscanner-leisurehub.timer sportscanner-bookteq.timer sportscanner-gladstone-prices.timer sportscanner-placesleisure.timer sportscanner-planning.timer   # stop everything
```

Code changes arrive by themselves with the next crawl. Two things do not: after a
change to `requirements.txt`, repeat the `uv pip install` line; after a change to
the unit files, repeat the `cp` and `daemon-reload` lines.

If a venue goes quiet while the crawl looks healthy, its booking code has probably
changed. See `docs/clubs/`, in particular `everyone-active.md` and
`active-lambeth.md`.

## Planning snapshots

`refresh-planning.sh` updates the data from PlanIt and uploads whichever sports
finished to the `planning-data` release, where the API picks it up.

Each run starts from the newest snapshot it can find (the published one, or the
copy bundled in the repo) and asks PlanIt only for applications that changed since
that snapshot, with three days of overlap. That is a page or two per sport instead
of the full history, so a normal run is short. PlanIt can still ask for a wait of
up to an hour if this server's address has used its allowance. The script waits as
long as asked and gives up after 90 minutes in total. A run that gives up loses
nothing: the next one covers the longer gap.

To download everything again, for example after changing the search terms, run
`python -m sportscanner.insights.refresh_planning --full --output-dir <folder>`.
An incremental run never drops an application that PlanIt has since deleted, so a
full run once in a while is worthwhile.

## Known gaps (2026-12-21)

- ClubSpark is paused until they consent (`docs/clubs/clubspark.md`).
- Playtomic, Mytime Active and most of Gladstone Go depend on the
  laptop being awake. They need a home connection or another address that is not
  blocked.
- Durham's 11 centres have no data from any machine tried so far.
- Tennis planning data dates from October 2026. It is about 43 pages, and PlanIt
  rate-limits it before it finishes.
- Everyone Active reads one booking code per venue, so Harrow courts 11 to 15
  (`091BADM060SH001`) and Watford Woodside's after-5pm code (`056BADM06SH002`)
  are missing.
- Announcements cannot be posted until `ADMIN_USER_IDS` is set in Render (a Render
  setting, not a server one).
