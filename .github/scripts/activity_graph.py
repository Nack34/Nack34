#!/usr/bin/env python3
"""Render a contribution activity graph (last N days) as a self-contained SVG.

Replaces the public github-readme-activity-graph.vercel.app service, which is
paused, so the profile README no longer depends on a third-party server.

Data source, in order:
  1. GitHub GraphQL API (contributionCalendar), using $GITHUB_TOKEN.
  2. The public contributions page (github.com/users/<user>/contributions).

Standard library only, so it runs on a bare GitHub Actions runner.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request

UA = "activity-graph-action (+https://github.com)"

# Theme (same colors the README used with the old service)
BG = "#0b1020"
TEXT = "#a78bfa"
LINE = "#22d3ee"
POINT = "#f8fafc"
AREA = "#22d3ee"
GRID = "#a78bfa"
RADIUS = 12


# --------------------------------------------------------------------------- data

def fetch_graphql(user: str, token: str) -> dict[str, int]:
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            weeks { contributionDays { date contributionCount } }
          }
        }
      }
    }"""
    body = json.dumps({"query": query, "variables": {"login": user}}).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": UA,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        payload = json.load(r)
    if payload.get("errors"):
        raise RuntimeError(payload["errors"])
    weeks = payload["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    return {d["date"]: int(d["contributionCount"]) for w in weeks for d in w["contributionDays"]}


def fetch_html(user: str) -> dict[str, int]:
    req = urllib.request.Request(
        f"https://github.com/users/{user}/contributions", headers={"User-Agent": UA}
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        page = r.read().decode("utf-8", "replace")
    return parse_contributions_html(page)


def _attr(tag: str, name: str) -> str | None:
    m = re.search(rf'\b{name}="([^"]*)"', tag)
    return m.group(1) if m else None


def parse_contributions_html(page: str) -> dict[str, int]:
    """Parse GitHub's contribution calendar markup (attribute order agnostic)."""
    tips: dict[str, str] = {}
    for m in re.finditer(r"<tool-tip\b([^>]*)>(.*?)</tool-tip>", page, re.S):
        target = _attr(m.group(1), "for")
        if target:
            tips[target] = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()

    days: dict[str, int] = {}
    for m in re.finditer(r"<td\b[^>]*\bdata-date=\"[^\"]*\"[^>]*>", page):
        tag = m.group(0)
        date = _attr(tag, "data-date")
        tip = tips.get(_attr(tag, "id") or "", "")
        n = re.match(r"\s*([\d,]+)\s+contribution", tip)
        if n:
            days[date] = int(n.group(1).replace(",", ""))
        elif tip.lower().startswith("no contribution"):
            days[date] = 0
        elif (lvl := _attr(tag, "data-level")) is not None:
            days[date] = int(lvl)  # last resort: intensity level, not a count
    return days


def get_days(user: str) -> dict[str, int]:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    errors = []
    if token:
        try:
            days = fetch_graphql(user, token)
            if days:
                return days
        except Exception as e:  # noqa: BLE001
            errors.append(f"graphql: {e}")
    try:
        days = fetch_html(user)
        if days:
            return days
        errors.append("html: no days parsed")
    except Exception as e:  # noqa: BLE001
        errors.append(f"html: {e}")
    raise SystemExit("Could not fetch contributions -> " + " | ".join(errors))


# ------------------------------------------------------------------------ render

def nice_max(v: int) -> int:
    if v <= 4:
        return 4
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        top = -(-v // step) * step
        if top / step <= 6:
            return top
    return v


def render(user: str, series: list[tuple[dt.date, int]]) -> str:
    W, H = 1200, 420
    left, right, top, bottom = 72, 36, 92, 64
    pw, ph = W - left - right, H - top - bottom
    n = len(series)
    ymax = nice_max(max(c for _, c in series))
    ticks = 4 if ymax % 4 == 0 else (5 if ymax % 5 == 0 else 4)

    def x(i: int) -> float:
        return left + (pw * i / (n - 1) if n > 1 else pw / 2)

    def y(v: float) -> float:
        return top + ph - ph * v / ymax

    pts = [(x(i), y(c)) for i, (_, c) in enumerate(series)]
    line_d = "M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in pts)
    area_d = f"{line_d} L{pts[-1][0]:.1f},{top + ph:.1f} L{pts[0][0]:.1f},{top + ph:.1f} Z"
    total = sum(c for _, c in series)
    start, end = series[0][0], series[-1][0]
    span = f"{start:%b %d} – {end:%b %d, %Y}"

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="{html.escape(user)} contribution graph: {total} contributions, {span}">',
        "<defs>",
        '<linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">',
        f'<stop offset="0" stop-color="{AREA}" stop-opacity="0.35"/>',
        f'<stop offset="1" stop-color="{AREA}" stop-opacity="0"/>',
        "</linearGradient>",
        "<style>text{font-family:'Segoe UI',Ubuntu,'Helvetica Neue',Arial,sans-serif}</style>",
        "</defs>",
        f'<rect width="{W}" height="{H}" rx="{RADIUS}" fill="{BG}"/>',
        f'<text x="{W / 2}" y="44" text-anchor="middle" font-size="24" font-weight="600" fill="{TEXT}">'
        f"{html.escape(user)}'s Contribution Graph</text>",
        f'<text x="{W / 2}" y="70" text-anchor="middle" font-size="14" fill="{TEXT}" fill-opacity="0.7">'
        f"{total} contributions · {span}</text>",
    ]
    for k in range(ticks + 1):
        v = ymax * k / ticks
        gy = y(v)
        out.append(
            f'<line x1="{left}" y1="{gy:.1f}" x2="{left + pw}" y2="{gy:.1f}" stroke="{GRID}" '
            f'stroke-opacity="{0.35 if k == 0 else 0.12}" stroke-dasharray="{"0" if k == 0 else "4 6"}"/>'
        )
        label = f"{v:g}"
        out.append(
            f'<text x="{left - 12}" y="{gy + 4:.1f}" text-anchor="end" font-size="12" fill="{TEXT}">{label}</text>'
        )
    every = 1 if n <= 31 else 2
    for i, (d, _) in enumerate(series):
        if i % every == 0 or i == n - 1:
            out.append(
                f'<text x="{x(i):.1f}" y="{top + ph + 22}" text-anchor="middle" font-size="12" fill="{TEXT}">{d.day}</text>'
            )
    out += [
        f'<text x="{left + pw / 2}" y="{H - 14}" text-anchor="middle" font-size="13" fill="{TEXT}" fill-opacity="0.7">Days</text>',
        f'<text transform="translate(22 {top + ph / 2}) rotate(-90)" text-anchor="middle" font-size="13" '
        f'fill="{TEXT}" fill-opacity="0.7">Contributions</text>',
        f'<path d="{area_d}" fill="url(#fill)"/>',
        f'<path d="{line_d}" fill="none" stroke="{LINE}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>',
    ]
    for (px, py), (d, c) in zip(pts, series):
        out.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{POINT}" stroke="{LINE}" stroke-width="1.5">'
            f"<title>{d:%b %d}: {c} contribution{'s' if c != 1 else ''}</title></circle>"
        )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--user", required=True)
    ap.add_argument("--days", type=int, default=31)
    ap.add_argument("--out", default="activity-graph.svg")
    ap.add_argument("--from-json", help="read {date: count} from a file instead of GitHub (testing)")
    args = ap.parse_args()

    if args.from_json:
        with open(args.from_json) as f:
            days = {k: int(v) for k, v in json.load(f).items()}
    else:
        days = get_days(args.user)

    # Last N days ending at the most recent date GitHub reports (fills gaps with 0).
    end = max(dt.date.fromisoformat(d) for d in days)
    series = [
        (d, days.get(d.isoformat(), 0))
        for d in (end - dt.timedelta(days=i) for i in range(args.days - 1, -1, -1))
    ]

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(render(args.user, series))
    print(f"Wrote {args.out}: {sum(c for _, c in series)} contributions over {args.days} days")


if __name__ == "__main__":
    sys.exit(main())
