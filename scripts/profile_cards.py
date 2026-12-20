"""Generate clean, animated profile stat cards (light + dark) from the GitHub API.

Usage:
  GITHUB_TOKEN=... python3 scripts/profile_cards.py <username> <out_dir>
  python3 scripts/profile_cards.py --mock <out_dir>      # sample data, for previews
"""
import datetime as dt
import json
import os
import sys
import urllib.request
from html import escape

API = "https://api.github.com/graphql"
SANS = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

THEMES = {
    "dark": dict(bg="#0d1117", grid="#161b22", border="#30363d", fg="#f0f6fc",
                 sub="#8b949e", tile="#161b22", track="#21262d", accent="#ff6b4a"),
    "light": dict(bg="#ffffff", grid="#f3f5f7", border="#d1d9e0", fg="#1f2328",
                  sub="#59636e", tile="#f6f8fa", track="#e6eaef", accent="#e5482b"),
}

# ---------------------------------------------------------------- data

USER_QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    followers { totalCount }
    pullRequests { totalCount }
    merged: pullRequests(states: MERGED) { totalCount }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC,
                 orderBy: {field: STARGAZERS, direction: DESC}) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}"""

YEAR_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      restrictedContributionsCount
      totalPullRequestReviewContributions
      contributionCalendar {
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}"""


def gql(query, variables, token):
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "profile-cards"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.load(r)
    if body.get("errors"):
        raise SystemExit(f"GitHub API error: {body['errors']}")
    return body["data"]


def fetch(login, token):
    u = gql(USER_QUERY, {"login": login}, token)["user"]
    stars = sum(r["stargazerCount"] for r in u["repositories"]["nodes"])

    langs = {}
    for repo in u["repositories"]["nodes"]:
        for e in repo["languages"]["edges"]:
            name = e["node"]["name"]
            entry = langs.setdefault(name, {"size": 0, "color": e["node"]["color"] or "#8b949e"})
            entry["size"] += e["size"]

    created = dt.datetime.fromisoformat(u["createdAt"].replace("Z", "+00:00"))
    now = dt.datetime.now(dt.timezone.utc)
    commits = reviews = 0
    days = {}
    start = created
    while start < now:
        end = min(start + dt.timedelta(days=365) - dt.timedelta(seconds=1), now)
        c = gql(YEAR_QUERY, {"login": login, "from": start.isoformat(), "to": end.isoformat()},
                token)["user"]["contributionsCollection"]
        commits += c["totalCommitContributions"] + c["restrictedContributionsCount"]
        reviews += c["totalPullRequestReviewContributions"]
        for w in c["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                days[d["date"]] = d["contributionCount"]
        start = end + dt.timedelta(seconds=1)

    prs = u["pullRequests"]["totalCount"]
    merged = u["merged"]["totalCount"]
    return {
        "stars": stars,
        "commits": commits,
        "reviews": reviews,
        "merged_pct": round(100 * merged / prs) if prs else 0,
        "followers": u["followers"]["totalCount"],
        "repos": u["repositories"]["totalCount"],
        "langs": langs,
        **streaks(days, now.date()),
    }


def streaks(days, today):
    dates = sorted(days)
    total = sum(days.values())
    longest = run = 0
    prev = None
    for ds in dates:
        d = dt.date.fromisoformat(ds)
        if days[ds] > 0:
            run = run + 1 if prev and (d - prev).days == 1 and days[prev.isoformat()] > 0 else 1
            longest = max(longest, run)
        prev = d
    # current streak: today counts if it has contributions, otherwise start from yesterday
    cur = 0
    d = today if days.get(today.isoformat(), 0) > 0 else today - dt.timedelta(days=1)
    while days.get(d.isoformat(), 0) > 0:
        cur += 1
        d -= dt.timedelta(days=1)
    return {"total": total, "current": cur, "longest": longest}


MOCK = {
    "stars": 15, "commits": 1312, "reviews": 7, "merged_pct": 87, "followers": 13, "repos": 13,
    "total": 1874, "current": 12, "longest": 45,
    "langs": {"Lua": {"size": 520000, "color": "#000080"}, "TypeScript": {"size": 410000, "color": "#3178c6"},
              "Python": {"size": 160000, "color": "#3572A5"}, "C++": {"size": 90000, "color": "#f34b7d"},
              "JavaScript": {"size": 60000, "color": "#f1e05a"}, "CSS": {"size": 30000, "color": "#563d7c"},
              "HTML": {"size": 12000, "color": "#e34c26"}},
}

# ---------------------------------------------------------------- render

STYLE = """
  <style>
    .in { opacity: 0; animation: rise .7s cubic-bezier(.2,.7,.2,1) forwards; }
    .ring { animation: ring 1.4s .4s cubic-bezier(.2,.7,.2,1) forwards; }
    .bar { transform: scaleX(0); animation: grow 1.2s .3s cubic-bezier(.2,.7,.2,1) forwards; }
    @keyframes rise { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
    @keyframes grow { to { transform: scaleX(1); } }
    @keyframes ring { to { stroke-dashoffset: var(--to); } }
    @media (prefers-reduced-motion: reduce) {
      .in, .bar { animation: none; opacity: 1; transform: none; }
      .ring { animation: none; stroke-dashoffset: var(--to); }
    }
  </style>"""


def fmt(n):
    if n >= 10000:
        return f"{n / 1000:.0f}k"
    if n >= 1000:
        return f"{n / 1000:.1f}k".replace(".0k", "k")
    return str(n)


def frame(w, h, t, title, right=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">{STYLE}
  <defs>
    <pattern id="g" width="32" height="32" patternUnits="userSpaceOnUse">
      <path d="M32 0H0V32" fill="none" stroke="{t["grid"]}" stroke-width="1"/>
    </pattern>
  </defs>
  <rect width="{w}" height="{h}" rx="16" fill="{t["bg"]}"/>
  <rect width="{w}" height="{h}" rx="16" fill="url(#g)"/>
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="16" fill="none" stroke="{t["border"]}"/>
  <rect x="64" y="52" width="4" height="18" fill="{t["accent"]}"/>
  <text x="80" y="66" font-family="{MONO}" font-size="15" letter-spacing="3" fill="{t["accent"]}">{title}</text>
  <text x="{w - 64}" y="66" text-anchor="end" font-family="{MONO}" font-size="13" fill="{t["sub"]}">{right}</text>
'''


def stats_card(d, t):
    w, h = 1280, 330
    s = frame(w, h, t, "GITHUB STATS", f'{fmt(d["repos"])} repos · {fmt(d["followers"])} followers')
    tiles = [("STARS", fmt(d["stars"])), ("COMMITS", fmt(d["commits"])),
             ("PRS REVIEWED", fmt(d["reviews"])), ("PRS MERGED", f'{d["merged_pct"]}%')]
    for i, (label, value) in enumerate(tiles):
        x = 64 + i * 186
        s += f'''  <g class="in" style="animation-delay:{.1 + i * .08:.2f}s">
    <rect x="{x}" y="104" width="170" height="162" rx="12" fill="{t["tile"]}" stroke="{t["border"]}"/>
    <text x="{x + 22}" y="140" font-family="{MONO}" font-size="12" letter-spacing="2" fill="{t["sub"]}">{label}</text>
    <text x="{x + 20}" y="236" font-family="{SANS}" font-size="46" font-weight="700" fill="{t["fg"]}">{value}</text>
  </g>
'''
    # streak panel
    px, py, pw, ph = 832, 104, 384, 162
    r = 52
    cx, cy = px + 32 + r, py + ph / 2
    circ = 2 * 3.14159 * r
    ratio = min(1, d["current"] / d["longest"]) if d["longest"] else 0
    to = circ * (1 - max(ratio, .02))
    s += f'''  <g class="in" style="animation-delay:.45s">
    <rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="12" fill="{t["tile"]}" stroke="{t["border"]}"/>
    <circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{t["track"]}" stroke-width="8"/>
    <circle class="ring" cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{t["accent"]}" stroke-width="8"
            stroke-linecap="round" stroke-dasharray="{circ:.1f}" stroke-dashoffset="{circ:.1f}"
            style="--to:{to:.1f}" transform="rotate(-90 {cx} {cy})"/>
    <text x="{cx}" y="{cy + 12}" text-anchor="middle" font-family="{SANS}" font-size="36" font-weight="700" fill="{t["fg"]}">{d["current"]}</text>
    <text x="{px + 172}" y="{py + 50}" font-family="{MONO}" font-size="12" letter-spacing="2" fill="{t["sub"]}">CURRENT STREAK</text>
    <text x="{px + 172}" y="{py + 78}" font-family="{SANS}" font-size="20" font-weight="600" fill="{t["fg"]}">{d["current"]} day{"" if d["current"] == 1 else "s"}</text>
    <text x="{px + 172}" y="{py + 112}" font-family="{SANS}" font-size="14" fill="{t["sub"]}">Longest: {d["longest"]} days</text>
    <text x="{px + 172}" y="{py + 136}" font-family="{SANS}" font-size="14" fill="{t["sub"]}">{d["total"]:,} contributions</text>
  </g>
'''
    return s + "</svg>\n"


def readable(color, t):
    """Lighten very dark language colors on the dark card so they stay visible."""
    c = color.lstrip("#")
    if len(c) != 6 or t["bg"] != THEMES["dark"]["bg"]:
        return color
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    if 0.2126 * r + 0.7152 * g + 0.0722 * b > 70:
        return color
    mix = lambda v: round(v + (255 - v) * 0.45)
    return f"#{mix(r):02x}{mix(g):02x}{mix(b):02x}"


def langs_card(d, t):
    w, h = 1280, 250
    items = sorted(d["langs"].items(), key=lambda kv: -kv[1]["size"])
    total = sum(v["size"] for _, v in items) or 1
    top = items[:6]
    rest = sum(v["size"] for _, v in items[6:])
    if rest:
        top.append(("Other", {"size": rest, "color": t["sub"]}))
    s = frame(w, h, t, "MOST USED LANGUAGES", "public repos, by code size")
    bx, by, bw, bh = 64, 100, w - 128, 14
    s += f'  <clipPath id="c"><rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="7"/></clipPath>\n'
    s += f'  <rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="7" fill="{t["track"]}"/>\n'
    s += f'  <g clip-path="url(#c)"><g class="bar" style="transform-origin:{bx}px 0">\n'
    x = bx
    for name, v in top:
        seg = bw * v["size"] / total
        s += f'    <rect x="{x:.1f}" y="{by}" width="{seg + .5:.1f}" height="{bh}" fill="{escape(readable(v["color"], t))}"/>\n'
        x += seg
    s += "  </g></g>\n"
    cols = 4
    colw = (w - 128) / cols
    for i, (name, v) in enumerate(top):
        cx = 64 + (i % cols) * colw
        cy = 160 + (i // cols) * 40
        pct = 100 * v["size"] / total
        s += f'''  <g class="in" style="animation-delay:{.5 + i * .06:.2f}s">
    <circle cx="{cx + 6:.1f}" cy="{cy - 5}" r="6" fill="{escape(readable(v["color"], t))}"/>
    <text x="{cx + 22:.1f}" y="{cy}" font-family="{SANS}" font-size="16" fill="{t["fg"]}">{escape(name)}</text>
    <text x="{cx + colw - 40:.1f}" y="{cy}" text-anchor="end" font-family="{MONO}" font-size="14" fill="{t["sub"]}">{pct:.1f}%</text>
  </g>
'''
    return s + "</svg>\n"


def main():
    args = sys.argv[1:]
    if args and args[0] == "--mock":
        data, out = MOCK, args[1]
    else:
        login, out = args
        data = fetch(login, os.environ["GITHUB_TOKEN"])
    os.makedirs(out, exist_ok=True)
    for name, t in THEMES.items():
        with open(f"{out}/stats-{name}.svg", "w") as f:
            f.write(stats_card(data, t))
        with open(f"{out}/languages-{name}.svg", "w") as f:
            f.write(langs_card(data, t))
    print(json.dumps({k: v for k, v in data.items() if k != "langs"}))


if __name__ == "__main__":
    main()
