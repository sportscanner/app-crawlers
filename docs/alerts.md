# Court alerts

Emails (and optionally pushes) people when a court matching their saved search
opens. Code: `sportscanner/alerts/`, routes in `sportscanner/api/routers/alerts/`.

## How a pass works

`matcher.run_forever` starts with the API and runs every `ALERTS_POLL_SECONDS`
(300). It lives in the API because crawls run in three places (GitHub Actions,
the crawl server, a laptop) and all of them write to the same tables.

1. `alert_seen` holds the open slots each alert already knows about. Rows for
   slots that have since filled are dropped, so a court that reopens is news again.
2. Open courts in the sport's table are matched on weekday, time window and
   distance (or named venues).
3. Whatever is not in `alert_seen` is emailed, then recorded. A failed send is
   not recorded, so the next pass retries.

Courts already open when the alert starts or resumes are recorded silently.
Newly released days count as opened, once the crawl can see them.

| Rule | Value |
|---|---|
| Quiet hours | 22:00 to 07:00 London, sent in the morning if still open |
| Per alert | 30 minutes between emails, 4 a day |
| All email | `ALERTS_DAILY_EMAIL_LIMIT` (90) a day, confirmations included |
| Not announced | data over 2 hours old, starts within 45 minutes, slot reopened more than 3 times |
| Weekly round-up | Sunday from 17:00, next 7 days |
| Follow-up | the morning after someone opens a court link, at most weekly |

Limits hold courts back for a later email, they do not drop them.

## Access

No account is needed. An address must be confirmed before anything but the
confirmation is sent. Signed-in users skip that, because Kinde verified theirs.
The link in each email is a signed token for that address's alerts; it sits after
`#` so it stays out of logs and analytics. Unsubscribe by link is POST only,
because mail scanners open links.

Unconfirmed alerts are deleted after 7 days, one-off alerts 7 days after their
date, and the send log after 90. Deleting the last alert removes the address.

## Settings (Render)

| Variable | Effect |
|---|---|
| `RESEND_API_KEY` | turns alerts on. Without it `/alerts/status` says so and the website hides them |
| `ALERTS_FROM_EMAIL` | sender, on a domain verified in Resend |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | turn on browser push |
| `MIXPANEL_TOKEN` | sends `Alert Sent` and `Alert Clicked` for people who accepted analytics |

Local testing: never set `RESEND_API_KEY` against the production database, or
your machine will send real alerts.

## Tests

`tests/alerts` needs a throwaway database:

```bash
docker run -d --rm --name alerts-test -e POSTGRES_PASSWORD=t -p 127.0.0.1:55439:5432 postgres:16-alpine
ALERTS_TEST_DB=postgresql://postgres:t@127.0.0.1:55439/postgres pytest tests/alerts
```

# Shortlists and page data

- `POST /shortlists/`, `GET /shortlists/{id}`, `POST /shortlists/{id}/votes`:
  courts someone picked for friends to vote on. Venue names, prices and booking
  links come from our tables, never the request. Deleted two days after the last court.
  Each court carries `checked` and `history` (first seen, last seen open, first seen
  gone, times it came back) from `slot_history`, which the link shows as a timeline.
  `must_be_open` on create refuses courts that have gone.
- `GET /courts/venue/{composite_key}` and
  `GET /courts/area/{sport}?latitude=&longitude=&radius=`: open courts for the next
  7 days, one request per public page, cached for 10 minutes.
