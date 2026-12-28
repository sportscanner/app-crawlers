"""Alert emails. Plain wording, one job each, and a way out in every one."""

from dataclasses import dataclass
from html import escape
from typing import List, Optional
from urllib.parse import urlencode

from sportscanner.alerts.tokens import sign
from sportscanner.variables import settings


@dataclass
class Email:
    subject: str
    html: str
    text: str
    unsubscribe_url: Optional[str] = None


def manage_url(alert_id: str, action: str = "") -> str:
    """The token sits after `#`, so it never reaches server logs or analytics."""
    fragment = {"t": sign("manage", alert_id)}
    if action:
        fragment["a"] = action
    return f"{settings.WEBSITE_URL}/alerts#{urlencode(fragment)}"


def _api(path: str) -> str:
    return f"{settings.MCP_PUBLIC_BASE_URL.rstrip('/')}{path}"


def booking_url(delivery_id: str) -> str:
    return _api(f"/alerts/go/{sign('go', delivery_id)}")


def unsubscribe_url(alert_id: str) -> str:
    return _api(f"/alerts/unsubscribe/{sign('manage', alert_id)}")


# One look for every alert email: a blue poster with the sport's own court drawn
# to scale, then plain rows. Mail apps strip web fonts, SVG and most CSS, so this
# is tables, inline styles and system fonts. The court is a transparent PNG with
# no text in it; the email still reads with images off.
#
# Type is one scale: SMALL for notes, TEXT for nearly everything, LEAD for the
# place, TITLE for headlines, and TIME for the start time of a single court.
#
# Dark mode, three ways, because mail apps differ:
# - Apple Mail and others that follow the system: the media query below.
# - Outlook recolours the email itself and marks it: the data-ogsc/ogsb rules.
# - Gmail ignores both and flips colours. It leaves gradients alone, so the poster
#   is a one-colour gradient, and `_white` keeps white text white by blending.
SMALL, TEXT, LEAD, TITLE, TIME = 14, 16, 20, 28, 48
BLUE = "#2563EB"
FONT = "font-family:Inter,'Helvetica Neue',Helvetica,Arial,sans-serif"
COURT_ART = ("badminton", "squash", "pickleball", "padel", "tennis")

DEEP_BLUE = "#1E46B4"  # the poster in dark mode
BUTTON_INK = "#1E3A8A"  # dark enough to stay readable when Gmail flips it

_STYLE = """
:root{color-scheme:light dark;supported-color-schemes:light dark}
body{margin:0;padding:0;-webkit-text-size-adjust:100%}
a{text-decoration:none}
u + .body .blend-a{background:#000;mix-blend-mode:screen}
u + .body .blend-b{background:#000;mix-blend-mode:difference}
@media (max-width:480px){.pad{padding-left:24px!important;padding-right:24px!important}}
@media (prefers-color-scheme:dark){.page{background:#0A0C10!important}.poster{background:DEEP!important}.ink{color:#F2F4F7!important}.mut{color:#A3ACBA!important}.rule{border-color:#2A303A!important}.book{background:#1B2A4A!important;color:#A9C5FF!important}.more{color:#A9C5FF!important}.solid{color:DEEP!important}}
""".replace("DEEP", DEEP_BLUE)
# Kept apart: Gmail drops a whole style block when it meets a selector it dislikes.
_STYLE_OUTLOOK = """
[data-ogsb] .page{background:#0A0C10!important}
[data-ogsb] .poster{background:DEEP!important}
[data-ogsc] .white{color:#FFFFFF!important}
[data-ogsc] .ink{color:#F2F4F7!important}
[data-ogsc] .mut{color:#A3ACBA!important}
[data-ogsc] .more{color:#A9C5FF!important}
[data-ogsb] .book{background:#1B2A4A!important}
[data-ogsc] .book{color:#A9C5FF!important}
[data-ogsb] .solid{background:#FFFFFF!important}
[data-ogsc] .solid{color:DEEP!important}
""".replace("DEEP", DEEP_BLUE)


def _asset(name: str) -> str:
    return f"{settings.WEBSITE_URL}/email/{name}.png"


def _white(html: str) -> str:
    """White text on the poster, protected from Gmail's colour flipping."""
    return f'<div class="blend-a"><div class="blend-b">{html}</div></div>'


def _pill(label: str, url: str, solid: bool = True) -> str:
    """A button on the blue poster."""
    look = f"background:#FFFFFF;color:{BUTTON_INK};border:1px solid #FFFFFF" if solid else (
        "color:#FFFFFF;border:1px solid #A9C5FF"
    )
    return (
        f'<a class="{"solid" if solid else "white"}" href="{escape(url)}" style="display:inline-block;{look};'
        f'border-radius:999px;padding:11px 20px;font-size:{TEXT}px;line-height:20px;white-space:nowrap">{escape(label)}</a>'
    )


def _line(text: str, size: int = TEXT, gap: int = 0, css: str = "") -> str:
    return (
        f'<p class="white" style="margin:0;padding:{gap}px 0 0;font-size:{size}px;line-height:1.4;'
        f'color:#FFFFFF;{css}">{escape(text)}</p>'
    )


def _title(text: str) -> str:
    return _line(text, TITLE, css="line-height:1.2;letter-spacing:-0.025em")


def _poster(lines: str, action: str = "") -> str:
    return _white(lines) + (f'<div style="padding-top:22px">{action}</div>' if action else "")


def _page(preview: str, poster: str, body: str, footer: str, sport: Optional[str] = None) -> str:
    """`preview` is the grey text an inbox shows after the subject."""
    art = ""
    if sport in COURT_ART:
        art = (
            f'<tr><td style="font-size:0;line-height:0"><img src="{escape(_asset(f"court-{sport}"))}" '
            'width="560" alt="" style="display:block;width:100%;height:auto;border:0"></td></tr>'
        )
    rows = f'<tr><td class="pad" style="padding:4px 32px 0">{body}</td></tr>' if body else ""
    return (
        '<!doctype html><html lang="en-GB"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">'
        f"<style>{_STYLE}</style><style>{_STYLE_OUTLOOK}</style></head>"
        f'<body class="body page" style="margin:0;padding:0;background:#FFFFFF;{FONT}">'
        f'<div style="display:none;max-height:0;overflow:hidden">{escape(preview)}{"&#847;&zwnj;&nbsp;" * 60}</div>'
        '<table class="page" role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#FFFFFF"><tr><td align="center">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="max-width:560px;text-align:left">'
        f'<tr><td class="poster" bgcolor="{BLUE}" style="background:{BLUE} linear-gradient({BLUE},{BLUE});color:#FFFFFF">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        '<tr><td class="pad" style="padding:22px 32px 0"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td width="33" style="line-height:0"><img src="{escape(_asset("mark"))}" width="24" height="26" alt="" '
        f'style="display:block;border:0"></td><td>{_white(_line("Sportscanner", css="line-height:22px"))}</td></tr></table></td></tr>'
        f'<tr><td class="pad" style="padding:30px 32px 18px">{poster}</td></tr>{art}'
        "</table></td></tr>"
        f"{rows}"
        f'<tr><td class="pad mut" style="padding:24px 32px 40px;font-size:{SMALL}px;line-height:1.55;color:#59616E">{footer}</td></tr>'
        "</table></td></tr></table></body></html>"
    )


def _footer(alert_id: str, label: str) -> str:
    return (
        f"You asked us to watch {escape(label)}. "
        f'<a class="mut" href="{escape(manage_url(alert_id))}" style="color:#59616E;text-decoration:underline">'
        "Change or stop this alert</a>"
    )


def clock_label(value) -> str:
    """7pm, 6:20pm. The way people say it."""
    minutes = f":{value.minute:02d}" if value.minute else ""
    return f"{value.hour % 12 or 12}{minutes}{'am' if value.hour < 12 else 'pm'}"


def span_label(start, end) -> str:
    """7 to 7:40pm, but 11am to 12pm."""
    first = clock_label(start)
    if (start.hour < 12) == (end.hour < 12):
        first = first[:-2]
    return f"{first} to {clock_label(end)}"


def price_label(price: str) -> str:
    """Prices always show pence, as on the website: £18.0 reads £18.00."""
    try:
        return f"£{float(price.lstrip('£')):.2f}"
    except ValueError:
        return price


def _details(court: dict) -> List[str]:
    out = []
    if court["distance"] is not None:
        out.append(f"{court['distance']:.1f} miles")
    if court["price"]:
        out.append(price_label(court["price"]))
    return out


def full_day(value) -> str:
    return f"{value:%A} {value.day} {value:%B}"


def day_label(value) -> str:
    return f"{value:%a} {value.day} {value:%b}"


def confirm_email(alert_id: str, label: str) -> Email:
    url = manage_url(alert_id, "confirm")
    sport = label.split(" ", 1)[0]
    return Email(
        subject="Turn on your court alert",
        html=_page(
            f"One tap and we start watching {label}.",
            _poster(
                _title("Shall we keep watch?") + _line(f"We'll email you when a court opens for {label}.", gap=8),
                _pill("Turn on the alert", url),
            ),
            "",
            "Didn't ask for this? Ignore it and you won't hear from us again.",
            sport,
        ),
        text=f"Turn on your court alert for {label}:\n{url}\n\nDidn't ask for this? Ignore it and you won't hear from us again.",
    )


def _court_poster(court: dict, sport: str, url: str) -> str:
    """One court: the time is the headline."""
    return _poster(
        _line(f"A {sport} court just opened")
        + _line(clock_label(court["start"]), TIME, 6, "line-height:1.1;letter-spacing:-0.04em")
        + _line(full_day(court["date"]), LEAD, 8, "line-height:1.3;letter-spacing:-0.01em")
        + _line(court["venue"], LEAD, 0, "line-height:1.3;letter-spacing:-0.01em")
        + _line(", ".join([span_label(court["start"], court["end"]), *_details(court)]), gap=6),
        _pill("Book this court", url),
    )


def _court_rows(courts: List[dict]) -> str:
    """A timetable: days as headings, one line per court."""
    out, day = "", None
    for court in courts:
        rule = "border-top:1px solid #E3E5E8;"
        if court["date"] != day:
            day, rule = court["date"], ""
            out += (
                f'<p class="ink" style="margin:0;padding:24px 0 0;font-size:{TEXT}px;line-height:24px;'
                f'font-weight:600;color:#0A0C10">{escape(full_day(day))}</p>'
            )
        cell = f'class="rule" style="{rule}padding:14px 0;vertical-align:top;'
        out += (
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td width="88" {cell}"><span class="ink" style="font-size:{TEXT}px;line-height:24px;color:#0A0C10">'
            f'{escape(clock_label(court["start"]))}</span><br><span class="mut" style="font-size:{SMALL}px;line-height:20px;color:#59616E">'
            f'to {escape(clock_label(court["end"]))}</span></td>'
            f'<td {cell}padding-right:12px"><span class="ink" style="display:block;font-size:{TEXT}px;line-height:24px;color:#0A0C10">'
            f'{escape(court["venue"])}</span><span class="mut" style="display:block;font-size:{SMALL}px;line-height:20px;color:#59616E">'
            f'{escape(", ".join(_details(court)))}</span></td>'
            f'<td width="76" align="right" {cell}"><a class="book" href="{escape(booking_url(court["delivery_id"]))}" '
            f'style="display:inline-block;background:#EFF6FF;color:{BUTTON_INK};border-radius:999px;padding:12px 16px;'
            f'font-size:{SMALL}px;line-height:20px">Book</a></td></tr></table>'
        )
    return out


def results_url(sport: str, label: str, postcode: Optional[str], venue_keys: Optional[List[str]], on) -> str:
    """Where to see the rest: the alert's own venue, or its own place, on the day of
    the first court. A bare /search/{sport} asks whoever opens it where they are."""
    query = {"date": str(on)}
    if venue_keys and len(venue_keys) == 1:
        return f"{settings.WEBSITE_URL}/venue/{venue_keys[0]}?{urlencode({'sport': sport, **query})}"
    if postcode:
        # The label of an alert for several venues ("3 venues") is not a place.
        query = {"postcode": postcode, "label": postcode if venue_keys else label, **query}
    return f"{settings.WEBSITE_URL}/search/{sport}?{urlencode(query)}"


def courts_email(
    alert_id: str, label: str, sport: str, courts: List[dict], weekly: bool, more: int, search: Optional[str] = None,
) -> Email:
    """`courts` rows: delivery_id, venue, date, start, end, price, distance."""
    courts = sorted(courts, key=lambda c: (c["date"], c["start"]))
    first, total = courts[0], len(courts) + more
    when = f"{day_label(first['date'])}, {clock_label(first['start'])}"
    lines = [
        f"{day_label(c['date'])}, {c['venue']}: {', '.join([span_label(c['start'], c['end']), *_details(c)])}\n"
        f"{booking_url(c['delivery_id'])}" for c in courts
    ]
    search = search or f"{settings.WEBSITE_URL}/search/{sport}"
    if more:
        lines.append(f"{more} more on Sportscanner:\n{search}")
    if total == 1 and not weekly:
        subject = f"{when}: {sport} at {first['venue']}"
        preview = ", ".join([span_label(first["start"], first["end"]), *_details(first)])
        poster, body = _court_poster(first, sport, booking_url(first["delivery_id"])), ""
    else:
        venues = list(dict.fromkeys(c["venue"] for c in courts))
        subject = f"Your week of {sport}" if weekly else f"{total} {sport} courts opened, from {when}"
        preview = f"{when} at {first['venue']}" + (f", then {venues[1]}" if len(venues) > 1 else "")
        heading = f"Your week of {sport}" if weekly else f"{total} courts just opened"
        intro = (
            f"{total} open court{'' if total == 1 else 's'} at the times you play." if weekly
            else f"{sport.capitalize()}, {day_label(first['date'])}"
            + (f" to {day_label(courts[-1]['date'])}" if courts[-1]["date"] != first["date"] else "")
        )
        poster = _poster(_title(heading) + _line(intro, gap=8))
        body = _court_rows(courts)
        if more:
            body += (
                f'<p class="rule" style="margin:0;padding:18px 0 0;border-top:1px solid #E3E5E8;font-size:{TEXT}px;line-height:24px">'
                f'<a class="more" href="{escape(search)}" style="color:{BLUE}">See {more} more</a></p>'
            )
    return Email(
        subject=subject,
        html=_page(
            preview, poster, body,
            "You book on the venue's own site. Courts that reopen go quickly, so this may already be taken.<br><br>"
            + _footer(alert_id, label),
            sport,
        ),
        text="\n\n".join(lines) + f"\n\nChange or stop this alert: {manage_url(alert_id)}",
        unsubscribe_url=unsubscribe_url(alert_id),
    )


def followup_email(
    alert_id: str, label: str, venue: str, when: str, delivery_id: str, sport: Optional[str] = None
) -> Email:
    def link(outcome: str) -> str:
        fragment = urlencode({
            "t": sign("manage", alert_id), "a": outcome, "d": sign("go", delivery_id),
        })
        return f"{settings.WEBSITE_URL}/alerts#{fragment}"

    return Email(
        subject="Did you get the court?",
        html=_page(
            f"{venue}, {when}",
            _poster(
                _title("Did you get the court?") + _line(venue, gap=8) + _line(when),
                '<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
                f'<td style="padding-right:8px">{_pill("Yes, booked it", link("booked"))}</td>'
                f'<td>{_white(_pill("No, it had gone", link("missed"), solid=False))}</td></tr></table>',
            ),
            "",
            "Your answer shows us how quickly courts go.<br><br>"
            + _footer(alert_id, label),
            sport,
        ),
        text=f"{venue}, {when}\n\nYes, booked it: {link('booked')}\nNo, it had gone: {link('missed')}",
        unsubscribe_url=unsubscribe_url(alert_id),
    )
