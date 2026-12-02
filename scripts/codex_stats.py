#!/usr/bin/env python3
"""Generate public-safe Codex usage cards from local JSONL logs."""
import argparse
import json
import os
import re
import stat
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("America/New_York")
DAY = timedelta(days=1)
ACCENT = "#F2A687"
ZERO = (0, 0, 0)
FIELDS = ("input_tokens", "output_tokens", "total_tokens")
ASSETS = ("assets/codex-stats-light.svg", "assets/codex-stats-dark.svg")


def usage(value):
    if not isinstance(value, dict):
        return None
    counts = tuple(value.get(field) for field in FIELDS)
    if any(type(count) is not int or count < 0 for count in counts):
        return None
    inputs, outputs, total = counts
    if total == inputs + outputs:
        return counts
    return None


def rollouts(home):
    files = {}
    for root in (home / "sessions", home / "archived_sessions"):
        if root.is_symlink():
            continue
        for directory, _, names in os.walk(root, followlinks=False):
            for name in names:
                if not (name.startswith("rollout-") and name.endswith(".jsonl")):
                    continue
                path = Path(directory) / name
                try:
                    metadata = path.lstat()
                except FileNotFoundError:
                    continue  # Codex may archive a rollout during discovery.
                if not stat.S_ISREG(metadata.st_mode):
                    continue
                match = re.search(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?=\.jsonl$)", name, re.I)
                session = match[0].lower() if match else name
                files.setdefault(session, []).append((metadata.st_size, path))
    return files.values()


def token_records(handle, cutoff):
    for line in handle:
        if b'"token_count"' not in line:
            continue
        try:
            event = json.loads(line)
            if event.get("type") != "event_msg":
                continue
            payload = event["payload"]
            if payload.get("type") != "token_count" or payload.get("info") is None:
                continue
            stamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp > cutoff:
                continue
            info = payload["info"]
            yield stamp, usage(info.get("total_token_usage")), usage(info.get("last_token_usage"))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            continue


def session_usage(handle, cutoff):
    previous = ZERO
    pending = ZERO
    seen = set()
    for stamp, current, last in token_records(handle, cutoff):
        key = (stamp, current, last)
        if key in seen:
            continue
        seen.add(key)
        if current is None:
            if last is None:
                continue
            pending = tuple(a + b for a, b in zip(pending, last))
            delta = last
        else:
            if current == previous:
                continue  # Rate-limit events can repeat the full snapshot.
            increment = tuple(a - b for a, b in zip(current, previous))
            if current == last and current[2] and increment != last:
                increment = current  # A new counter starts with one response.
            delta = tuple(a - b for a, b in zip(increment, pending))
            if any(count < 0 for count in delta):
                continue  # An unexplained reset or stale snapshot.
            previous, pending = current, ZERO
        if delta[2]:
            yield stamp.astimezone(TZ).date(), delta


def collect(home, cutoff):
    daily = defaultdict(int)
    inputs = outputs = sessions = 0
    for candidates in rollouts(home):
        for _, path in sorted(candidates, reverse=True):
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except FileNotFoundError:
                continue
            except OSError:
                raise SystemExit("A Codex rollout could not be opened safely.") from None
            active = False
            with os.fdopen(fd, "rb") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    continue
                for day, (i, o, total) in session_usage(handle, cutoff):
                    daily[day] += total
                    inputs += i
                    outputs += o
                    active = True
            sessions += int(active)
            break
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
    colors = [empty, "#fce5da", "#f8c4ad", ACCENT, "#d87850"]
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
    def text(x, y, label, size, color, weight=400, exact=None):
        title = f"<title>{exact:,} tokens</title>" if exact is not None else ""
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}">{title}{label}</text>')
    text(24, 34, "codex activity", 19, ACCENT if dark else "#a84f2f", 700)
    text(24, 55, "local session history · cached input included", 11, muted)
    exact_counts = {0: sum(daily.values()), 3: inputs, 4: outputs, 5: week}
    for j, (label, value) in enumerate(metrics):
        x, y = 24 + (j % 4) * 188, 79 + (j // 4) * 57
        text(x, y, label, 12, muted)
        text(x, y + 25, value, 24, fg, 600, exact_counts.get(j))
    parts.append(f'<path d="M24 177 H756" stroke="{border}"/>')
    text(24, 198, "token activity · last 365 days", 12, fg, 600)
    start = today - 364 * DAY
    start -= DAY * ((start.weekday() + 1) % 7)
    positive = sorted(v for d, v in daily.items() if today - 364 * DAY <= d <= today and v > 0)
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


def write_card(path, svg):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".codex-stats-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(svg)
            handle.close()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")))
    args = parser.parse_args()
    cutoff = datetime.now(TZ)
    daily, inputs, outputs, sessions = collect(args.codex_home.expanduser(), cutoff)
    if not daily:
        raise SystemExit("No usable local token events. Existing cards were kept.")
    today = cutoff.date()
    paths = tuple(REPO / filename for filename in ASSETS)
    if any(path.parent.is_symlink() or path.is_symlink() for path in paths):
        raise SystemExit("Card paths must not be symlinks.")
    for path, dark in zip(paths, (False, True)):
        path.parent.mkdir(exist_ok=True)
        write_card(path, render(daily, inputs, outputs, sessions, today, dark))
    current, longest = streaks(daily, today)
    week = sum(v for d, v in daily.items() if today - 6 * DAY <= d <= today)
    print(f"Through {today.isoformat()} (Eastern time)")
    print(f"{sum(daily.values()):,} tokens ({inputs:,} input, {outputs:,} output)")
    print(f"{sessions:,} sessions, {len(daily):,} active days, {week:,} tokens in the last 7 days")
    print(f"Current streak {current} days, longest streak {longest} days")


if __name__ == "__main__":
    main()
