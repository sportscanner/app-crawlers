# Crawlers

## Architecture

```mermaid
classDiagram
    class BaseCrawler {
        +request_strategy
        +response_parser_strategy
        +organisation_website
        _fetch_and_transform()
        _send_concurrent_requests()
        _auth_token()
        _extract_content()
        _on_empty_response()
    }
    class AbstractRequestStrategy {
        +generate_request_details()
    }
    class AbstractResponseParserStrategy {
        +parse()
    }
    class CircuitBreaker {
        +completed
        +failures
        +tripped
        +record()
    }

    BaseCrawler --> AbstractRequestStrategy : uses
    BaseCrawler --> AbstractResponseParserStrategy : uses
    BaseCrawler --> CircuitBreaker : tracks per run
```

A provider (Better, Decathlon, Matchi, and so on) supplies a request strategy
(how to build the HTTP request for a venue and date) and a response parser (how to
map the raw response into the unified slot schema). `BaseCrawler` owns everything
else: the fetch loop, concurrency capping, fallback URLs, and the circuit breaker.
This used to be a third strategy class per provider (`AbstractAsyncTaskCreationStrategy`),
duplicated near-identically across every provider; it is now one implementation in
`core/interfaces.py`.

Several providers don't fit the per-venue request loop and override
`ScraperCoroutines` directly instead of forcing their shape through the standard
strategies: Playtomic and Matchi, since their APIs return all venues for a date
in one call; CitySport, which needs a TLS-impersonating client instead of httpx
(see `docs/clubs/citysport.md`). Everyone Active, Tower Hamlets, Southwark and Bookteq have no crawler at all:
they are read from their open data feeds.

## Concurrency: the semaphore

Each provider crawl fires one HTTP request per (venue, activity, date) combination,
which can be several hundred for a single pipeline run. Firing all of them in one
burst caused a random fraction to fail with connection resets or timeouts as the
origin server rate-limited or dropped connections under load.

`CRAWLER_MAX_CONCURRENT_REQUESTS_PER_PROVIDER` (default 20) caps how many requests
for one provider are in flight at once, via an `asyncio.Semaphore`. Requests queue
behind the semaphore rather than firing immediately; this alone removed most of the
transient connection failures.

## Retries

`httpx.AsyncHTTPTransport(retries=2)` retries connection-level failures (DNS
blips, resets, dropped connections) transparently inside the HTTP client. It does
not retry HTTP error status codes: a 422 or 500 is a real response from the server,
not a transient failure, and retrying it would just repeat the same error.

Separately, `fallback_urls` on a request lets a provider try a second URL if the
first returns an HTTP error. This is used for Better/GLL's staggered v1/v2 API
migration: a venue that has not yet migrated 422s on the v2 endpoint and must fall
back to v1, and vice versa. This is a fallback between two different endpoints
for the same slot, not a retry of the same request.

### Rate limits (429)

A 429 is the one status code that is retried. The request waits for the time in
`Retry-After` (20 seconds if it is missing, 65 at most) and tries again, up to
three times. If the 429 lasts, the request counts as a failure. It is never read as
"no courts", which would overwrite real availability with blanks.

Better/GLL allows 3,000 requests a minute per IP address (`x-ratelimit-limit`).
A fast badminton crawl can reach that, so keep it in mind before adding dates,
durations or venues there.

## Blank rows are written in one query

When a venue has nothing for a date, the crawler rewrites that venue's existing
rows as unavailable. This used to be one database query per empty response, 685 in
one badminton crawl, each blocking every other request while it ran. Crawlers now
collect the empty venue and date pairs and look them all up in one query at the
end. Do not add a database call inside a request handler.

## Circuit breaker

The semaphore and retries handle transient failures. Neither one helps when a
provider is fully down: a semaphore still schedules every one of several hundred
queued requests, and a connection retry still retries against a host that is not
going to answer. Without something to stop the run, a dead provider burns its full
request budget and the pipeline's wall-clock time only to return nothing.

Each `_send_concurrent_requests` run tracks a per-provider `CircuitBreaker`: after
at least 20 requests have completed, if 50% or more of them failed (connection error
or 5xx from the origin), the breaker trips. Any request still queued behind the
semaphore short-circuits to an empty result instead of hitting the network, and
requests already in flight are cancelled.

A 4xx response does not count as a failure. Better/GLL returning "this venue does
not offer this activity" for one duration is expected, per-request behaviour, not a
signal that the provider is down; only connection-level errors and 5xx responses
count against the breaker.

The 20-request minimum sample exists so a provider with only a handful of venues
(CitySports has 6 requests in a typical run) is never circuit-broken on a small
sample; a real outage that empties its entire batch still shows up in the per-provider
health summary log line, just without tripping the breaker.

## Diagnosing 429s: fingerprint block or IP budget?

These need opposite fixes, so identify which one you have before touching
anything. Transport-level work (HTTP/2, `curl_cffi` impersonation, browser
header sets) only helps against a fingerprint block. Against an IP budget it
buys exactly nothing.

The reliable test is an **interleaved A/B**, not sequential blocks. Fire the
same request through every candidate transport round-robin, one request per
variant per round, with a fixed global gap. Sequential blocks are worthless
here because the provider's window state drifts, so whichever block runs
during a 429 burst looks like the guilty variant.

Read the result two ways:

- **Different 429 ratios per variant** means a fingerprint signal. Pick the
  variant that survives and keep it.
- **Identical status sequences and burst-aligned 429s** means an IP-scoped
  rolling window. Nothing in the client matters; only the request count per
  unit time does.

Worked example, Places Leisure, 2026-10-28: five transports (httpx HTTP/1.1,
httpx HTTP/2, curl_cffi chrome136, curl_cffi safari180, and a full browser
header set) produced byte-identical sequences, `......44......44....`, with
every variant's first 429 landing on its own request 7. The 429s arrived in
10-request bursts 60 seconds apart, and no 429 ever occurred below 31
requests in the trailing minute. That is a 30 request per 60 second IP
budget, so the fix was request reduction and the transport was left alone.

Two things worth checking once you suspect a budget:

- **Which endpoints share it.** Places Leisure's HTML centre pages returned
  200 while availability calls were still 429ing, so page fetches are free and
  only the API calls need pacing.
- **The exact ceiling, from bursts, not from a single slow run.** Ask for 30
  requests at a candidate interval and step down until the success rate drops.
  A run whose duration is under the window length will look perfect at an
  interval that cannot actually be sustained.

If a provider sends `ETag`, `Last-Modified` or `Cache-Control` on the polled
endpoint, test conditional requests before writing any pacing logic. Places
Leisure sends none, so 304 revalidation is not available there.

## Timeouts and pool sizing

`HTTPX_CLIENT_TIMEOUT`, `HTTPX_CLIENT_MAX_CONNECTIONS`, and
`HTTPX_CLIENT_MAX_KEEPALIVE_CONNECTIONS` are set per environment (`.env` for prod,
`.dev.env` for local). Prod runs a longer timeout and a larger connection pool
(60s, 50 connections) than local dev (15s, 5 connections), since prod crawls the
full venue set on a schedule while dev runs are smaller, ad hoc test crawls.

## Scheduling: GitHub Actions, not Kubernetes

Providers that block GitHub's addresses run elsewhere. For the full picture of
what runs on GitHub, the crawl server and the laptop, see
[the crawl server runbook](../deploy/crawl-host/README.md). Every scheduled job is
described once, in `sportscanner/crawlers/jobs.py`: change its command, settings or
schedule there.

Each sport's pipeline runs as a `workflow_dispatch` GitHub Actions job (triggered on
a schedule by an external caller), pulling the published Docker image and running
`python sportscanner/crawlers/pipeline.py --task {sport}`. A heartbeat webhook is
pinged after each run for dead-man's-switch monitoring.

There is no Kubernetes cluster. At the current data volume (a few thousand rows
per sport table) and request rate, there is nothing that needs pod autoscaling, a
service mesh, or multi-node orchestration: a container that runs on a schedule and
exits is a complete description of the workload. Running a Kubernetes control plane
for this would be pure overhead, not a capability the system currently lacks. This
is worth revisiting if the number of providers or the crawl frequency grows by an
order of magnitude.
