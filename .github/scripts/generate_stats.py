#!/usr/bin/env python3
"""Generate dark & light GitHub analytics SVG cards from real GitHub GraphQL data."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

USERNAME = os.environ.get("GITHUB_USERNAME", "shiko139").strip() or "shiko139"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
OUT_DIR = pathlib.Path(os.environ.get("STATS_OUT_DIR", "assets/stats"))

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    followers { totalCount }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        name
        stargazerCount
        forkCount
        languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalRepositoryContributions
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""

THEMES = {
    "dark": {
        "bg": "#0D1117",
        "bg2": "#161B22",
        "border": "#30363D",
        "text": "#F0F6FC",
        "muted": "#8B949E",
        "accent": "#58A6FF",
        "purple": "#A371F7",
        "green": "#3FB950",
        "grid": "#21262D",
        "track": "#21262D",
        "pill_bg": "#161B22",
    },
    "light": {
        "bg": "#FFFFFF",
        "bg2": "#F6F8FA",
        "border": "#D0D7DE",
        "text": "#1F2328",
        "muted": "#57606A",
        "accent": "#0969DA",
        "purple": "#8250DF",
        "green": "#1A7F37",
        "grid": "#EAEEF2",
        "track": "#EAEEF2",
        "pill_bg": "#F6F8FA",
    },
}


def fetch_github_data(username: str, token: str) -> dict:
    if not token:
        raise RuntimeError("GITHUB_TOKEN is required to query GitHub GraphQL API.")
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{username}-profile-stats",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {exc.reason}") from exc
    if body.get("errors"):
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")
    user = (body.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"User '{username}' not found in GraphQL response.")
    return user


def compute_metrics(user: dict) -> dict:
    repos_node = user["repositories"]
    repos = repos_node.get("nodes") or []
    total_repos = repos_node.get("totalCount", len(repos))
    total_stars = sum(r.get("stargazerCount", 0) for r in repos)
    total_forks = sum(r.get("forkCount", 0) for r in repos)
    followers = (user.get("followers") or {}).get("totalCount", 0)

    lang_bytes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    for repo in repos:
        edges = ((repo.get("languages") or {}).get("edges")) or []
        for edge in edges:
            node = edge.get("node") or {}
            name = node.get("name")
            size = int(edge.get("size") or 0)
            if not name or size <= 0:
                continue
            lang_bytes[name] = lang_bytes.get(name, 0) + size
            if name not in lang_colors:
                lang_colors[name] = node.get("color") or "#58A6FF"

    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)
    total_lang_size = sum(v for _, v in sorted_langs) or 1
    top_langs = [
        {"name": name, "size": size, "pct": (size / total_lang_size) * 100.0, "color": lang_colors[name]}
        for name, size in sorted_langs[:6]
    ]

    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    days = [
        {"date": d["date"], "count": int(d["contributionCount"])}
        for w in (cal.get("weeks") or [])
        for d in (w.get("contributionDays") or [])
    ]
    days.sort(key=lambda d: d["date"])
    last_30 = days[-30:] if len(days) >= 30 else days

    # Current streak & longest streak
    longest = 0
    run = 0
    for d in days:
        if d["count"] > 0:
            run += 1
            longest = max(longest, run)
        else:
            run = 0

    current_streak = 0
    for d in reversed(days):
        if d["count"] > 0:
            current_streak += 1
        elif d is days[-1]:
            # Allow today to still be 0 without breaking yesterday's active streak
            continue
        else:
            break

    return {
        "login": user.get("login", USERNAME),
        "total_contributions": int(cal.get("totalContributions", 0)),
        "commits": int(cc.get("totalCommitContributions", 0)),
        "prs": int(cc.get("totalPullRequestContributions", 0)),
        "issues": int(cc.get("totalIssueContributions", 0)),
        "repos_contributed": int(cc.get("totalRepositoryContributions", 0)),
        "public_repos": int(total_repos),
        "stars": int(total_stars),
        "forks": int(total_forks),
        "followers": int(followers),
        "current_streak": current_streak,
        "longest_streak": longest,
        "top_langs": top_langs,
        "last_30": last_30,
        "updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
    }


def render_stats_card(m: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    rows = [
        ("Total Contributions (1y)", str(m["total_contributions"]), t["green"]),
        ("Commit Contributions", str(m["commits"]), t["accent"]),
        ("Public Repositories", str(m["public_repos"]), t["purple"]),
        ("Pull Requests & Issues", f'{m["prs"] + m["issues"]}', t["accent"]),
        ("Total Stars Earned", str(m["stars"]), "#D29922" if theme_name == "dark" else "#9A6700"),
        ("Current / Longest Streak", f'{m["current_streak"]}d / {m["longest_streak"]}d', t["green"]),
    ]

    row_svg = []
    y = 74
    for label, value, dot_color in rows:
        row_svg.append(
            f'<circle cx="28" cy="{y - 4}" r="3.5" fill="{dot_color}"/>'
            f'<text x="42" y="{y}" class="sans" font-size="13.5" fill="{t["muted"]}">{html.escape(label)}</text>'
            f'<text x="462" y="{y}" class="mono" font-size="14" font-weight="700" fill="{t["text"]}" text-anchor="end">{html.escape(value)}</text>'
        )
        if y < 200:
            row_svg.append(f'<line x1="26" y1="{y + 10}" x2="464" y2="{y + 10}" stroke="{t["grid"]}" stroke-width="1"/>')
        y += 27

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 490 238" width="490" height="238" role="img" aria-label="GitHub Statistics for {html.escape(m['login'])}">
  <defs>
    <linearGradient id="accentBar-{theme_name}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t['accent']}"/>
      <stop offset="55%" stop-color="{t['purple']}"/>
      <stop offset="100%" stop-color="{t['green']}"/>
    </linearGradient>
    <style>
      .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
      .mono {{ font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace; }}
    </style>
  </defs>
  <rect x="0.75" y="0.75" width="488.5" height="236.5" rx="14" fill="{t['bg']}" stroke="{t['border']}" stroke-width="1.2"/>
  <rect x="0.75" y="0.75" width="488.5" height="4" rx="2" fill="url(#accentBar-{theme_name})"/>
  <text x="26" y="36" class="sans" font-size="15.5" font-weight="700" fill="{t['text']}">GitHub Statistics</text>
  <text x="464" y="36" class="mono" font-size="11" fill="{t['muted']}" text-anchor="end">@{html.escape(m['login'])} · public data</text>
  <line x1="26" y1="48" x2="464" y2="48" stroke="{t['border']}" stroke-opacity="0.7" stroke-width="1"/>
  {''.join(row_svg)}
</svg>
"""


def render_langs_card(m: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    langs = m["top_langs"]
    bar_x, bar_y, bar_w, bar_h = 26, 68, 438, 12

    bar_segments = []
    if langs:
        cx = float(bar_x)
        for i, lang in enumerate(langs):
            seg_w = (lang["pct"] / 100.0) * bar_w
            if i == len(langs) - 1:
                seg_w = max(0.0, (bar_x + bar_w) - cx)
            bar_segments.append(
                f'<rect x="{cx:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="{bar_h}" fill="{html.escape(lang["color"])}"/>'
            )
            cx += seg_w
    else:
        bar_segments.append(
            f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" fill="{t["track"]}"/>'
        )

    legend_items = []
    if langs:
        for i, lang in enumerate(langs[:6]):
            col = i % 2
            row = i // 2
            lx = 28 + col * 224
            ly = 114 + row * 34
            legend_items.append(
                f'<circle cx="{lx}" cy="{ly - 4}" r="5" fill="{html.escape(lang["color"])}"/>'
                f'<text x="{lx + 14}" y="{ly}" class="sans" font-size="13.5" font-weight="600" fill="{t["text"]}">{html.escape(lang["name"])}</text>'
                f'<text x="{lx + 206}" y="{ly}" class="mono" font-size="12.5" fill="{t["muted"]}" text-anchor="end">{lang["pct"]:.1f}%</text>'
            )
    else:
        legend_items.append(
            f'<text x="245" y="148" class="sans" font-size="13" fill="{t["muted"]}" text-anchor="middle">No public language bytes indexed yet.</text>'
        )

    note = f"Across {m['public_repos']} public non-fork repos · updated {m['updated_utc']}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 490 238" width="490" height="238" role="img" aria-label="Top Languages for {html.escape(m['login'])}">
  <defs>
    <clipPath id="langBarClip-{theme_name}">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6"/>
    </clipPath>
    <linearGradient id="accentLang-{theme_name}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t['purple']}"/>
      <stop offset="100%" stop-color="{t['accent']}"/>
    </linearGradient>
    <style>
      .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
      .mono {{ font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace; }}
    </style>
  </defs>
  <rect x="0.75" y="0.75" width="488.5" height="236.5" rx="14" fill="{t['bg']}" stroke="{t['border']}" stroke-width="1.2"/>
  <rect x="0.75" y="0.75" width="488.5" height="4" rx="2" fill="url(#accentLang-{theme_name})"/>
  <text x="26" y="36" class="sans" font-size="15.5" font-weight="700" fill="{t['text']}">Most Used Languages</text>
  <text x="464" y="36" class="mono" font-size="11" fill="{t['muted']}" text-anchor="end">public repos</text>
  <line x1="26" y1="48" x2="464" y2="48" stroke="{t['border']}" stroke-opacity="0.7" stroke-width="1"/>
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6" fill="{t['track']}"/>
  <g clip-path="url(#langBarClip-{theme_name})">
    {''.join(bar_segments)}
  </g>
  {''.join(legend_items)}
  <text x="26" y="218" class="mono" font-size="10.5" fill="{t['muted']}">{html.escape(note)}</text>
</svg>
"""


def render_activity_graph(m: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    days = m["last_30"]
    width, height = 1000, 232
    pad_l, pad_r, pad_t, pad_b = 58, 34, 62, 42
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    counts = [d["count"] for d in days] or [0]
    max_val = max(max(counts), 4)
    # Round up nicely to an even step
    if max_val % 2 != 0:
        max_val += 1

    n = len(days)
    pts = []
    for i, d in enumerate(days):
        x = pad_l + (i / max(n - 1, 1)) * plot_w
        y = pad_t + plot_h - (d["count"] / max_val) * plot_h
        pts.append((x, y, d["date"], d["count"]))

    line_d = " ".join(f"{'M' if i == 0 else 'L'} {x:.1f} {y:.1f}" for i, (x, y, _, _) in enumerate(pts))
    area_d = f"M {pad_l:.1f} {pad_t + plot_h:.1f} " + " ".join(f"L {x:.1f} {y:.1f}" for x, y, _, _ in pts) + f" L {pts[-1][0]:.1f} {pad_t + plot_h:.1f} Z"

    grid_lines = []
    for step in (0.0, 0.5, 1.0):
        val = int(round(max_val * step))
        gy = pad_t + plot_h - step * plot_h
        grid_lines.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" stroke="{t["grid"]}" stroke-width="1" stroke-dasharray="4 4"/>'
            f'<text x="{pad_l - 10}" y="{gy + 4:.1f}" class="mono" font-size="11" fill="{t["muted"]}" text-anchor="end">{val}</text>'
        )

    # Date labels (~6 ticks)
    x_ticks = []
    tick_indices = sorted(set([0, n // 5, (2 * n) // 5, (3 * n) // 5, (4 * n) // 5, max(n - 1, 0)]))
    for idx in tick_indices:
        x, _, date_str, _ = pts[idx]
        short_date = date_str[5:]  # MM-DD
        x_ticks.append(
            f'<text x="{x:.1f}" y="{height - 14}" class="mono" font-size="10.5" fill="{t["muted"]}" text-anchor="middle">{html.escape(short_date)}</text>'
        )

    dots = []
    for x, y, _, cnt in pts:
        if cnt > 0:
            dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="{t["accent"]}" stroke="{t["bg"]}" stroke-width="1.4"/>')

    total_30 = sum(counts)
    peak_30 = max(counts)
    summary = f"Last 30 days: {total_30} contributions  ·  Peak day: {peak_30}  ·  Updated {m['updated_utc']}"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="30-day GitHub Contribution Activity Graph for {html.escape(m['login'])}">
  <defs>
    <linearGradient id="areaGrad-{theme_name}" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{t['accent']}" stop-opacity="0.34"/>
      <stop offset="100%" stop-color="{t['accent']}" stop-opacity="0.02"/>
    </linearGradient>
    <linearGradient id="strokeGrad-{theme_name}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t['accent']}"/>
      <stop offset="55%" stop-color="{t['purple']}"/>
      <stop offset="100%" stop-color="{t['green']}"/>
    </linearGradient>
    <style>
      .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
      .mono {{ font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace; }}
    </style>
  </defs>
  <rect x="0.75" y="0.75" width="{width - 1.5}" height="{height - 1.5}" rx="14" fill="{t['bg']}" stroke="{t['border']}" stroke-width="1.2"/>
  <text x="28" y="34" class="sans" font-size="15.5" font-weight="700" fill="{t['text']}">Contribution Activity (Last 30 Days)</text>
  <text x="{width - 28}" y="34" class="mono" font-size="11" fill="{t['muted']}" text-anchor="end">{html.escape(summary)}</text>
  <line x1="28" y1="46" x2="{width - 28}" y2="46" stroke="{t['border']}" stroke-opacity="0.7" stroke-width="1"/>
  {''.join(grid_lines)}
  <path d="{area_d}" fill="url(#areaGrad-{theme_name})"/>
  <path d="{line_d}" fill="none" stroke="url(#strokeGrad-{theme_name})" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>
  {''.join(dots)}
  {''.join(x_ticks)}
</svg>
"""


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    user = fetch_github_data(USERNAME, TOKEN)
    metrics = compute_metrics(user)

    for theme in ("dark", "light"):
        (OUT_DIR / f"github-stats-{theme}.svg").write_text(render_stats_card(metrics, theme), encoding="utf-8")
        (OUT_DIR / f"top-langs-{theme}.svg").write_text(render_langs_card(metrics, theme), encoding="utf-8")
        (OUT_DIR / f"activity-graph-{theme}.svg").write_text(render_activity_graph(metrics, theme), encoding="utf-8")

    print(
        f"Generated 6 SVG cards for @{metrics['login']}: "
        f"{metrics['total_contributions']} contributions (1y), "
        f"{metrics['public_repos']} public repos, "
        f"{len(metrics['top_langs'])} top languages."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
