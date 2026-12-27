# Crawl server

The scheduled jobs that keep the data fresh, and how to run them on any server. The
server hosts no website or API, so if it stops, nothing goes down, but its data gets old.

## How it fits together

| Piece | Where |
|---|---|
| What each job runs, when, for how long, with which settings | `sportscanner/crawlers/jobs.py` |
| The code and every dependency | the Docker image `ghcr.io/sportscanner/app-crawlers:latest` |
| Secrets | `/etc/sportscanner/crawler.env` on the server |
| Install, start, stop, logs | `crawl-host` in this folder, one script |
| Moving between servers | `move` in this folder, run from your own computer |

A server needs x86_64 Linux with systemd, 2 vCPU and 4 GB of memory for today's server
jobs, 4 vCPU and 8 GB for every job. Nothing depends on the host company, the user name
or the clock's time zone.

## What runs where today

| Where | What |
|---|---|
| Render | the API |
| GitHub Actions | the jobs marked `github` in `jobs.py`, and the Places Leisure court counts |
| Crawl server | the jobs marked `server` in `jobs.py` |
| Laptop (launchd) | Playtomic, Mytime Active, Gladstone Go. Steps in for Matchi, UEL and Places Leisure when their data goes stale |

If the server is retired without a replacement, only the laptop refreshes Matchi.

## Settings

`/etc/sportscanner/crawler.env`, plain `NAME=value` lines with no quotes:

```ini
DB_CONNECTION_STRING=postgresql://...
GITHUB_TOKEN=ghp_...
CRAWL_JOBS=server
```

- `DB_CONNECTION_STRING`: from the Aiven console. Aiven shows `postgres://`, change it to
  `postgresql://`.
- `GITHUB_TOKEN`: a classic token with `repo`, `workflow` and `read:packages`. It
  downloads the private image, publishes planning snapshots and starts Places Leisure.
- `CRAWL_JOBS`: `server` (default, what GitHub does not run), `all`, or job names separated
  by commas. `python -m sportscanner.crawlers.jobs list` shows every job.

## First server

Save the settings in a file outside this repo, then:

```bash
deploy/crawl-host/move --to root@NEW --settings path/to/crawler.env
```

## Move to another server

```bash
deploy/crawl-host/move --to root@NEW --from root@OLD
```

This installs the new server, copies the secrets and saved feed positions straight from
the old one, tests the database, checks that Matchi accepts the new address, runs one real
crawl, switches the new schedule on and only then switches the old one off. If a step
fails it stops there and the old server carries on. Both running at once for a moment is
safe: writes are upserts.

Both logins need `sudo` without a password, or be root.

**The server from before December 2026** (code in `~/services/sportscanner-crawler`) works
as `--from` too, once a `GITHUB_TOKEN` line is added to its settings file. Its Bookteq
position is not carried over, so the first Bookteq run takes about 20 minutes.

## Move the GitHub jobs here

1. Set `CRAWL_JOBS=all` in the settings file, then run `crawl-host update`.
2. Watch `crawl-host status` for an hour.
3. Turn off the GitHub copies:

   ```bash
   gh workflow disable crawler-pipeline.yml
   gh workflow disable demand-model.yml
   ```

To go back, enable both and set `CRAWL_JOBS=server`. Leave `places-leisure-pipeline.yml`
enabled: the provider limits each address, so that crawl needs GitHub's eight machines.
Tests and image builds stay on GitHub as well: this repo is public, and a pull request
must never run code on the server.

## Day to day

```bash
crawl-host status            # last and next runs, failures
crawl-host logs matchi-uel   # recent output
crawl-host run matchi-uel    # run now
crawl-host stop              # everything off
crawl-host update            # after a change to schedules or to crawl-host itself
```

Code changes arrive by themselves: every run fetches the newest image first.

If a venue goes quiet while the crawl looks healthy, its booking code has probably
changed. See `docs/clubs/`, in particular `active-lambeth.md`.

## Which providers accept which address

Measured on 2026-12-21. Providers judge the IP address, so **a new server can get
a different answer**, even with the same host. Test before moving.

| Provider | GitHub Actions | The server (AWS Stockholm) | Home connection |
|---|---|---|---|
| Matchi | blocked | works | works |
| UEL SportsDock | works | works | works |
| Playtomic, ClubSpark, Mytime Active | blocked | blocked | works |
| Gladstone Go, the 19 hosts in `CLOUD_BLOCKED_HOSTS` | blocked | blocked | works |
| Gladstone Go, every other host | works, except from Canada East runners (502), which `crawler-pipeline.yml` retries on another runner | works | works |
| Durham (Leisure Hub, 11 centres) | connection times out | connection times out | not tested |
| PlanIt (planning data) | rate limited, never finished | works, rate limited on large downloads | not tested |

## Planning snapshots

The `planning` job updates the data from PlanIt and uploads whichever sports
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
- Announcements cannot be posted until `ADMIN_USER_IDS` is set in Render (a Render
  setting, not a server one).
