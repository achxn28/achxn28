# Codex stats

On your Mac, use a dedicated clone of this repository with authenticated Git
access and Python 3.9+ (with system timezone data). Do not use a clone with
uncommitted work.

```sh
git clone https://github.com/achxn28/achxn28.git ~/codex-profile-stats
cd ~/codex-profile-stats
python3 scripts/codex_stats.py --publish
python3 scripts/codex_stats.py --install
```

The first command with --publish generates and pushes both SVG cards.
--install registers a per-user macOS LaunchAgent that runs at login and
approximately every six hours while the Mac is available. Git authentication
must work noninteractively under launchd.

The job checks for a clean main branch and fast-forwards from origin before
generating the cards. It commits only the two SVGs. It does not publish logs,
prompts, paths, session identifiers or project names.

To stop the scheduled job:

```sh
launchctl bootout gui/$(id -u)/com.achxn28.codex-stats
rm ~/Library/LaunchAgents/com.achxn28.codex-stats.plist
```

Logs: ~/Library/Logs/codex-stats.log and codex-stats-error.log.

Data coverage: local rollout JSONL files under CODEX_HOME (defaults to
~/.codex), including archived_sessions. Cumulative counters are differenced
within each deduplicated rollout. Sessions are counted only when a positive
token event is recorded. Days use America/New_York; current streak includes
yesterday if today is not yet active. Cached input is included. The calendar
shows 365 days, using relative activity quartiles. Cloud-only sessions,
other devices, deleted logs, compressed archives, and unsupported schemas
are not included. Counts are activity metrics rather than productivity.

No usable events means the existing SVGs are retained. If a push fails after
a commit, inspect the dedicated clone and manually push or reconcile that
commit before the next scheduled refresh.
