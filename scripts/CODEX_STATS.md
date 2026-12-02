# Codex stats

Use Python 3.11+ from the profile repository on your Mac.

## Refresh from the Codex profile

```sh
python3 scripts/codex_stats.py --profile
git diff -- assets/codex-stats-light.svg assets/codex-stats-dark.svg
```

This uses the official Codex CLI on your PATH or the copy bundled with
ChatGPT Desktop on macOS. Use `--codex-bin` to select another installation.
Sign in to Codex with the ChatGPT account and workspace you want to show.
The collector calls the documented App Server `account/usage/read` method
using the CLI's existing sign-in.

The profile cards include lifetime tokens, peak daily tokens, longest
task, both streaks, and a heatmap based on the returned daily buckets.
Missing summary metrics display as a dash. The collector keeps the last
published cards available if the request fails or daily buckets are
unavailable. It writes only the two SVGs for review and manual publishing.
Daily counts appear in the SVG tooltips. The published cards do not include
conversations or project data.

## Refresh from local rollout logs

Use this mode for the history stored on your Mac. It requires system
timezone data.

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
