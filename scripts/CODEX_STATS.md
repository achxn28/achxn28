# Codex stats

From the profile repository on your Mac, run this with Python 3.11+ and
system timezone data.

```sh
python3 scripts/codex_stats.py
git diff -- assets/codex-stats-light.svg assets/codex-stats-dark.svg
```

The collector reads local rollout JSONL files and writes the light and dark
SVGs. The cards contain aggregate counts and daily token totals. Review both
SVGs before committing and pushing them.

## What the cards measure

- The scan includes `sessions` and `archived_sessions` under `~/.codex`.
  Set `CODEX_HOME` or pass `--codex-home` to select another Codex directory.
- Usage comes from changes in each session's cumulative token counters.
  Repeated snapshots contribute zero tokens. The longest available copy of
  each rollout is used if it appears in both directories.
- Sessions are rollouts with positive token usage, including subagent
  sessions. Input includes cached tokens. Output includes reasoning tokens
  when Codex reports them as part of output. The cards show token volume.
- The heatmap shows the previous 365 calendar days, including today, in
  Eastern time. Colors use quartiles of the days with activity. The current
  streak can end yesterday until today's first token event.
- Cloud-only sessions, sessions kept only on other devices, deleted logs,
  compressed archives, and unsupported events are outside this scan.
  Sessions can continue accumulating usage after a refresh.
