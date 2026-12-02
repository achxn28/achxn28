#!/usr/bin/env python3
"""Generate public-safe Codex usage cards from local JSONL logs."""
import argparse
import json
import os
import plistlib
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("America/New_York")
DAY = timedelta(days=1)
FIELDS = ("input_tokens", "output_tokens", "total_tokens")
ASSETS = ("assets/codex-stats-light.svg", "assets/codex-stats-dark.svg")


def usage(value):
    if not isinstance(value, dict):
        return None
    i, o = (max(0, int(value.get(k) or 0)) for k in FIELDS[:2])
    t = max(0, int(value.get("total_tokens") or i + o))
    return i, o, t


def collect(home):
    files = {}
    for root in (home / "sessions", home / "archived_sessions"):
        for path in root.rglob("rollout-*.jsonl"):
            match = re.search(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", path.name)
            sid = match.group() if match else path.name
            if sid not in files or path.stat().st_size > files[sid].stat().st_size:
                files[sid] = path
    daily = defaultdict(int)
    inputs = outputs = sessions = 0
    for path in files.values():
        previous = None
        seen = set()
        active = False
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"token_count"' not in line:
                    continue
                try:
                    event = json.loads(line)
                    payload = event.get("payload") or {}
                    if event.get("type") != "event_msg" or payload.get("type") != "token_count":
                        continue
                    info = payload.get("info") or {}
                    stamp = event["timestamp"]
                    day = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(TZ).date()
                    current = usage(info.get("total_token_usage"))
                    last = usage(info.get("last_token_usage"))
                    key = (stamp, current, last)
                    if key in seen:
                        continue
                    seen.add(key)
                    if current is not None:
                        if previous is None:
                            delta = current
                        elif all(a >= b for a, b in zip(current, previous)):
                            delta = tuple(a - b for a, b in zip(current, previous))
                        else:
                            # Ignore regressing snapshots rather than count an entire session again.
                            continue
                        previous = current
                    elif last is not None:
                        delta = last
                    else:
                        continue
                except (ValueError, TypeError, KeyError, AttributeError):
                    continue
                i, o, t = delta
                if t > 0:
                    daily[day] += t
                    inputs += i
                    outputs += o
                    active = True
        sessions += int(active)
    return daily, inputs, outputs, sessions


def streaks(days, today):
    longest = run = 0
    previous = None
    for day in sorted(days):
        run = run + 1 if previous is not None and day == previous + DAY else 1
        longest = max(longest, run)
        previous = day
    current = 0
    day = today if today in days else today - DAY
    while day in days:
        current += 1
        day -= DAY
    return current, longest


def compact(n):
    for limit, suffix in ((10**9, "B"), (10**6, "M"), (10**3, "K")):
        if n >= limit:
            return f"{n / limit:.1f}{suffix}"
    return str(n)


def render(daily, inputs, outputs, sessions, today, dark):
    bg, fg, muted, border, empty = (
        ("#0d1117", "#e6edf3", "#8b949e", "#30363d", "#21262d") if dark
        else ("#ffffff", "#24292f", "#57606a", "#d0d7de", "#ebedf0")
    )
    colors = [empty, "#fce5da", "#f8c4ad", "#f2a687", "#d87850"]
    if dark:
        colors[1:3] = ["#57382c", "#a35f44"]
    current, longest = streaks(daily, today)
    week = sum(v for d, v in daily.items() if today - 6 * DAY <= d <= today)
    metrics = [("total tokens", compact(sum(daily.values()))),
               ("sessions", f"{sessions:,}"), ("current streak", f"{current}d"),
               ("input tokens", compact(inputs)), ("output tokens", compact(outputs)),
               ("last 7 days", compact(week)), ("active days", f"{len(daily):,}"),
               ("longest streak", f"{longest}d")]
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 322" role="img" aria-label="Codex usage statistics">',
             f'<rect x="0.5" y="0.5" width="779" height="321" rx="10" fill="{bg}" stroke="{border}"/>',
             '<g font-family="-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif">']
    def text(x, y, label, size, color, weight=400):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}">{label}</text>')
    text(24, 34, "codex activity", 19, "#f2a687" if dark else "#a84f2f", 700)
    text(24, 55, "local session history · cached input included", 11, muted)
    for j, (label, value) in enumerate(metrics):
        x, y = 24 + (j % 4) * 188, 79 + (j // 4) * 57
        text(x, y, label, 12, muted)
        text(x, y + 25, value, 24, fg, 600)
    parts.append(f'<path d="M24 177 H756" stroke="{border}"/>')
    text(24, 198, "token activity · last 365 days", 12, fg, 600)
    start = today - 364 * DAY
    start -= DAY * ((start.weekday() + 1) % 7)
    positive = sorted(v for d, v in daily.items() if start <= d <= today and v > 0)
    thresholds = [positive[(len(positive)-1)*q//4] for q in (1, 2, 3)] if positive else [0, 0, 0]
    for j in range((today - start).days + 1):
        d = start + j * DAY
        if d < today - 364 * DAY:
            continue
        value = daily.get(d, 0)
        level = 1 + sum(value > t for t in thresholds) if value else 0
        x, y = 24 + (j // 7) * 13.8, 210 + (j % 7) * 12
        parts.append(f'<rect x="{x:.1f}" y="{y}" width="10" height="10" rx="2" fill="{colors[level]}"><title>{d.isoformat()}: {value:,} tokens</title></rect>')
    text(24, 308, f"through {today.isoformat()} · eastern time", 10, muted)
    text(630, 308, "less", 10, muted)
    for j, color in enumerate(colors):
        parts.append(f'<rect x="{658 + j * 13}" y="299" width="10" height="10" rx="2" fill="{color}"/>')
    text(725, 308, "more", 10, muted)
    return "\n".join(parts) + "\n</g></svg>\n"


def git(*args):
    return subprocess.check_output(["/usr/bin/git", *args], cwd=REPO, text=True).strip()


def publish_prepare():
    if git("status", "--porcelain") or git("branch", "--show-current") != "main":
        raise SystemExit("Use a clean, dedicated clone on main.")
    git("fetch", "origin", "main")
    git("merge", "--ff-only", "origin/main")
    if git("rev-parse", "HEAD") != git("rev-parse", "origin/main"):
        raise SystemExit("Local branch has unpublished commits; refusing to push.")


def install():
    if sys.platform != "darwin":
        raise SystemExit("LaunchAgent installation is macOS only.")
    label = "com.achxn28.codex-stats"
    folder = Path.home() / "Library" / "LaunchAgents"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (label + ".plist")
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{label}"], capture_output=True)
    path.write_bytes(plistlib.dumps({
        "Label": label,
        "ProgramArguments": [sys.executable, str(Path(__file__).resolve()), "--publish"],
        "WorkingDirectory": str(REPO),
        "StartInterval": 21600,
        "RunAtLoad": True,
        "StandardOutPath": str(Path.home() / "Library/Logs/codex-stats.log"),
        "StandardErrorPath": str(Path.home() / "Library/Logs/codex-stats-error.log"),
        "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
                                 "CODEX_HOME": os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))}
    }))
    subprocess.run(["launchctl", "bootstrap", domain, str(path)], check=True)
    print("Installed six-hour refresh.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--install", action="store_true")
    args = parser.parse_args()
    if args.install:
        install()
        return
    if args.publish:
        publish_prepare()
    daily, inputs, outputs, sessions = collect(args.codex_home.expanduser())
    if not daily:
        raise SystemExit("No usable local token events; existing cards left untouched.")
    today = datetime.now(TZ).date()
    for filename, dark in zip(ASSETS, (False, True)):
        path = REPO / filename
        path.parent.mkdir(exist_ok=True)
        path.write_text(render(daily, inputs, outputs, sessions, today, dark), encoding="utf-8")
    print(f"Generated cards from {sessions:,} sessions.")
    if args.publish and git("status", "--porcelain", "--", *ASSETS):
        git("add", "--", *ASSETS)
        git("commit", "--only", "-m", "chore: refresh codex stats", "--", *ASSETS)
        git("push", "origin", "HEAD:main")


if __name__ == "__main__":
    main()
