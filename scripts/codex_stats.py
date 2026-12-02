#!/usr/bin/env python3
"""Generate public-safe Codex usage cards from local JSONL logs."""
import argparse
import json
import os
import re
import selectors
import shutil
import stat
import subprocess
import tempfile
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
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


PROFILE_FIELDS = (
    "lifetimeTokens", "peakDailyTokens", "longestRunningTurnSec",
    "longestStreakDays", "currentStreakDays",
)
MAC_CODEX = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/"
                 "CodexCLI.app/Contents/MacOS/codex")


def app_server_usage(binary):
    """Read only the account usage RPC using the official Codex executable."""
    with tempfile.TemporaryDirectory(prefix="codex-profile-") as state:
        env = dict(os.environ, CODEX_SQLITE_HOME=state)
        with subprocess.Popen(
            [binary, "app-server", "--stdio"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, env=env,
        ) as server, selectors.DefaultSelector() as selector:
            selector.register(server.stdout, selectors.EVENT_READ)
            buffer = bytearray()
            deadline = time.monotonic() + 25

            def reply(request, request_id):
                server.stdin.write((json.dumps(request) + "\n").encode())
                while True:
                    while b"\n" in buffer:
                        line, _, remaining = buffer.partition(b"\n")
                        buffer[:] = remaining
                        message = json.loads(line)
                        if isinstance(message, dict) and message.get("id") == request_id:
                            return message["result"]
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise TimeoutError
                    data = server.stdout.read(65536)
                    if not data or len(buffer) + len(data) > 1024 * 1024:
                        raise ValueError
                    buffer.extend(data)

            try:
                reply({"id": 0, "method": "initialize", "params": {
                    "clientInfo": {"name": "codex_profile_readme", "version": "1.0.0"}
                }}, 0)
                server.stdin.write(b'{"method":"initialized","params":{}}\n')
                return reply({"id": 1, "method": "account/usage/read"}, 1)
            finally:
                server.kill()


def account_count(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError
    return value


def account_profile(binary, today):
    try:
        result = app_server_usage(binary)
        summary = result["summary"]
        stats = tuple(account_count(summary[key]) if summary.get(key) is not None else None
                      for key in PROFILE_FIELDS)
        if all(value is None for value in stats):
            raise ValueError
        daily = {}
        for bucket in result["dailyUsageBuckets"]:
            stamp = bucket["startDate"]
            day = date.fromisoformat(stamp)
            if stamp != day.isoformat() or day in daily or day > today:
                raise ValueError
            daily[day] = account_count(bucket["tokens"])
        if not daily and stats[0]:
            raise ValueError
        return daily, stats
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise SystemExit("Could not read Codex profile activity. Check your Codex CLI sign-in and network. "
                         "Existing cards were kept.") from None


def profile_metrics(stats):
    lifetime, peak, longest_task, longest_streak, current_streak = stats
    hours, remainder = divmod(longest_task or 0, 3600)
    minutes, seconds = divmod(remainder, 60)
    duration = f"{hours:,}h {minutes}m" if hours else (f"{minutes}m" if minutes else f"{seconds}s")
    return [
        ("lifetime tokens", "—" if lifetime is None else compact(lifetime), lifetime),
        ("peak daily tokens", "—" if peak is None else compact(peak), peak),
        ("longest task", "—" if longest_task is None else duration, None),
        ("longest streak", "—" if longest_streak is None else f"{longest_streak}d", None),
        ("current streak", "—" if current_streak is None else f"{current_streak}d", None),
    ]


def render(daily, inputs, outputs, sessions, today, dark):
    current, longest = streaks(daily, today)
    week = sum(v for d, v in daily.items() if today - 6 * DAY <= d <= today)
    total = sum(daily.values())
    metrics = [("total tokens", compact(total), total),
               ("sessions", f"{sessions:,}", None), ("current streak", f"{current}d", None),
               ("input tokens", compact(inputs), inputs), ("output tokens", compact(outputs), outputs),
               ("last 7 days", compact(week), week), ("active days", f"{len(daily):,}", None),
               ("longest streak", f"{longest}d", None)]
    return render_card(daily, metrics, today, dark)


def render_card(daily, metrics, today, dark, *, profile=False):
    bg, fg, muted, border, empty = (
        ("#0d1117", "#e6edf3", "#8b949e", "#30363d", "#21262d") if dark
        else ("#ffffff", "#24292f", "#57606a", "#d0d7de", "#ebedf0")
    )
    colors = [empty, "#fce5da", "#f8c4ad", ACCENT, "#d87850"]
    if dark:
        colors[1:3] = ["#57382c", "#a35f44"]
    height = 287 if profile else 322
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 {height}" role="img" aria-label="Codex usage statistics">',
             f'<rect x="0.5" y="0.5" width="779" height="{height - 1}" rx="10" fill="{bg}" stroke="{border}"/>',
             '<g font-family="-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif">']
    def text(x, y, label, size, color, weight=400, exact=None):
        title = f"<title>{exact:,} tokens</title>" if exact is not None else ""
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}">{title}{label}</text>')
    text(24, 34, "codex profile" if profile else "codex activity", 19, ACCENT if dark else "#a84f2f", 700)
    subtitle = "ChatGPT account activity" if profile else "local session history · cached input included"
    text(24, 55, subtitle, 11, muted)
    columns, spacing = (5, 149) if profile else (4, 188)
    for j, (label, value, exact) in enumerate(metrics):
        x, y = 24 + (j % columns) * spacing, 79 + (j // columns) * 57
        text(x, y, label, 12, muted)
        text(x, y + 25, value, 24, fg, 600, exact)
    divider = 121 if profile else 177
    parts.append(f'<path d="M24 {divider} H756" stroke="{border}"/>')
    text(24, 198 if not profile else 143, "token activity · last 365 days", 12, fg, 600)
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
        x, y = 24 + (j // 7) * 13.8, (164 if profile else 210) + (j % 7) * 12
        if profile and d.day == 1:
            text(f"{x:.1f}", 254, d.strftime("%b"), 9, muted)
        parts.append(f'<rect x="{x:.1f}" y="{y}" width="10" height="10" rx="2" fill="{colors[level]}"><title>{d.isoformat()}: {value:,} tokens</title></rect>')
    footer = f"snapshot {today.isoformat()}" if profile else f"through {today.isoformat()} · eastern time"
    footer_y = height - 14
    text(24, footer_y, footer, 10, muted)
    text(630, footer_y, "less", 10, muted)
    for j, color in enumerate(colors):
        parts.append(f'<rect x="{658 + j * 13}" y="{footer_y - 9}" width="10" height="10" rx="2" fill="{color}"/>')
    text(725, footer_y, "more", 10, muted)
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
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--codex-home", type=Path, help="Collect local rollout logs from this directory.")
    source.add_argument("--profile", action="store_true", help="Read the signed-in ChatGPT account's Codex profile stats.")
    parser.add_argument("--codex-bin", type=Path, help="Path to the official Codex CLI for --profile.")
    args = parser.parse_args()
    if args.codex_bin and not args.profile:
        parser.error("--codex-bin requires --profile")
    if args.profile:
        today = datetime.now(timezone.utc).date()
        binary = args.codex_bin or shutil.which("codex") or (MAC_CODEX if MAC_CODEX.is_file() else None)
        if binary is None:
            raise SystemExit("An official Codex CLI is required for --profile.")
        daily, stats = account_profile(str(Path(binary).expanduser().resolve()), today)
    else:
        cutoff = datetime.now(TZ)
        home = args.codex_home or Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        daily, inputs, outputs, sessions = collect(home.expanduser(), cutoff)
        if not daily:
            raise SystemExit("No usable local token events. Existing cards were kept.")
        today = cutoff.date()
    paths = tuple(REPO / filename for filename in ASSETS)
    if any(path.parent.is_symlink() or path.is_symlink() for path in paths):
        raise SystemExit("Card paths must not be symlinks.")
    for path, dark in zip(paths, (False, True)):
        path.parent.mkdir(exist_ok=True)
        svg = (render_card(daily, profile_metrics(stats), today, dark, profile=True) if args.profile
               else render(daily, inputs, outputs, sessions, today, dark))
        write_card(path, svg)
    if args.profile:
        print(f"Profile snapshot {today.isoformat()} ({sum(bool(value) for value in daily.values()):,} active dates returned)")
        for (label, value, exact) in profile_metrics(stats):
            print(f"{label}: {value if exact is None else f'{exact:,}'}")
        return
    current, longest = streaks(daily, today)
    week = sum(v for d, v in daily.items() if today - 6 * DAY <= d <= today)
    print(f"Through {today.isoformat()} (Eastern time)")
    print(f"{sum(daily.values()):,} tokens ({inputs:,} input, {outputs:,} output)")
    print(f"{sessions:,} sessions, {len(daily):,} active days, {week:,} tokens in the last 7 days")
    print(f"Current streak {current} days, longest streak {longest} days")


if __name__ == "__main__":
    main()
