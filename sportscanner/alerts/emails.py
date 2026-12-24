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


def _button(label: str, url: str, solid: bool = True) -> str:
    look = "background:#2563EB;color:#ffffff" if solid else "background:#EFF6FF;color:#1D4ED8"
    return (
        f'<a href="{escape(url)}" style="display:inline-block;padding:11px 18px;border-radius:999px;'
        f'{look};text-decoration:none;font-size:15px">{escape(label)}</a>'
    )


def _page(heading: str, body: str, footer: str) -> str:
    return (
        '<!doctype html><html lang="en-GB"><body style="margin:0;background:#F7F9FC;'
        'font-family:Inter,Arial,sans-serif;color:#0A0C10">'
        '<div style="max-width:520px;margin:0 auto;padding:28px 18px">'
        '<p style="margin:0 0 18px;font-size:15px;color:#2563EB">Sportscanner</p>'
        f'<h1 style="margin:0 0 16px;font-size:23px;font-weight:500;line-height:1.25">{escape(heading)}</h1>'
        f'{body}<p style="margin:28px 0 0;font-size:13px;line-height:1.6;color:#5B6675">{footer}</p>'
        "</div></body></html>"
    )


def _footer(alert_id: str, label: str) -> str:
    return (
        f"You asked for {escape(label)}. "
        f'<a href="{escape(manage_url(alert_id))}" style="color:#5B6675">Change or stop this alert</a>. '
        "Courts are booked on the venue's own site and can go quickly."
    )


def day_label(value) -> str:
    return f"{value:%a} {value.day} {value:%b}"


def confirm_email(alert_id: str, label: str) -> Email:
    url = manage_url(alert_id, "confirm")
    return Email(
        subject="Confirm your court alert",
        html=_page(
            "Turn on your court alert",
            f'<p style="font-size:16px;line-height:1.55">We will email you when a court opens for {escape(label)}.</p>'
            f'<p>{_button("Turn on alert", url)}</p>',
            "If you did not ask for this, ignore this email and nothing will be sent.",
        ),
        text=f"Turn on your court alert for {label}:\n{url}\n\nIf you did not ask for this, ignore this email.",
    )


def courts_email(alert_id: str, label: str, sport: str, courts: List[dict], weekly: bool, more: int) -> Email:
    """`courts` rows: delivery_id, venue, date, start, end, price, distance."""
    first = courts[0]
    when = f"{day_label(first['date'])}, {first['start']:%H:%M}"
    if weekly:
        subject = f"Open {sport} courts for your week"
        heading = subject
    elif len(courts) + more == 1:
        subject = f"{when}: {sport} at {first['venue']}"
        heading = "A court just opened"
    else:
        subject = f"{len(courts) + more} {sport} courts opened, from {when}"
        heading = f"{len(courts) + more} courts just opened"
    rows, lines = "", []
    for court in courts:
        details = [f"{court['start']:%H:%M} to {court['end']:%H:%M}"]
        if court["distance"] is not None:
            details.append(f"{court['distance']:.1f} miles")
        if court["price"]:
            details.append(court["price"])
        url = booking_url(court["delivery_id"])
        rows += (
            '<div style="background:#ffffff;border:1px solid #E3E5E8;border-radius:14px;padding:15px;margin:0 0 10px">'
            f'<p style="margin:0;font-size:16px">{escape(day_label(court["date"]))}, {escape(court["venue"])}</p>'
            f'<p style="margin:4px 0 12px;font-size:14px;color:#5B6675">{escape(" · ".join(details))}</p>'
            f'{_button("Book at the venue", url, solid=False)}</div>'
        )
        lines.append(f"{day_label(court['date'])}, {court['venue']}: {', '.join(details)}\n{url}")
    if more:
        rows += f'<p style="font-size:14px;color:#5B6675">And {more} more that match.</p>'
        lines.append(f"And {more} more that match.")
    stop = unsubscribe_url(alert_id)
    return Email(
        subject=subject,
        html=_page(heading, rows, _footer(alert_id, label)),
        text="\n\n".join(lines) + f"\n\nChange or stop this alert: {manage_url(alert_id)}",
        unsubscribe_url=stop,
    )


def followup_email(alert_id: str, label: str, venue: str, when: str, delivery_id: str) -> Email:
    def link(outcome: str) -> str:
        fragment = urlencode({
            "t": sign("manage", alert_id), "a": outcome, "d": sign("go", delivery_id),
        })
        return f"{settings.WEBSITE_URL}/alerts#{fragment}"

    return Email(
        subject="Did you get the court?",
        html=_page(
            "Did you get the court?",
            f'<p style="font-size:16px;line-height:1.55">{escape(venue)}, {escape(when)}.</p>'
            f'<p>{_button("Yes, booked it", link("booked"))} &nbsp; {_button("No, it had gone", link("missed"), solid=False)}</p>',
            _footer(alert_id, label),
        ),
        text=f"{venue}, {when}\n\nYes, booked it: {link('booked')}\nNo, it had gone: {link('missed')}",
        unsubscribe_url=unsubscribe_url(alert_id),
    )
