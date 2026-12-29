---
name: token-audit
description: Find where Claude Code tokens are being wasted, from real transcripts. Use when the user asks why usage is high, why limits run out, where tokens go, or wants a usage review, 查 token 浪費, 額度怎麼用這麼快, 用量分析.
---

# Token audit

Measure first, then advise. Every claim in the report needs a number from the script.

## 1. Run

```
python <this skill's folder>/scripts/token_audit.py --days 30
```

Run it on the machine that did the work: transcripts are in `~/.claude/projects` (Windows: `%USERPROFILE%\.claude\projects`). It only reads files. Claude Code deletes old transcripts (30 days by default, `cleanupPeriodDays`), so say what dates the output really covers.

**In a cloud session** that folder holds only the current session. Use `list_sessions`, then `list_events` with `kinds: ["assistant","user"]`, `limit: 100`. Large results are saved to a `tool-results` folder; pass that folder with `--path`. Never print those files. Page back with `before_id` = the file's `first_id`. This is a sample: say so, and give shares, not monthly totals.

## 2. Read the output

| Line | Meaning | Fix |
|---|---|---|
| cache reads, above 150K | long history re-sent on every request | smaller auto-compact window, new session per task |
| cold: idle | cache expired (1 h at most), whole history rewritten at 2x input | hand off to a new session instead of waking an old one |
| cold: start | a fork or resume, or simply the edge of the sampled range | check which before calling it waste |
| cold: prefix | same model, short gap, cache still lost: fork, effort change, tool list change | look at what happened just before |
| cold: model | model switched mid-session | pick the model at the start |
| `[image]` tools | images stay in context and are re-read | shrink before Read (see `token-lite`) |
| rebuild after compaction | normal cost of compaction | only a problem if frequent |

One request on a 220K context costs the same as about four on 55K. Count requests as well as context.

## 3. Report

- Top three causes by share, each with one real example (time, tokens, cost).
- For each: the change, expected saving, and what it gives up. Overlapping savings do not add up.
- Dollar figures are API list-price equivalents. On a subscription they show proportion, not a bill.
- Output tokens are often under-recorded in transcripts. Do not conclude that output is cheap.
- Prices are at the top of the script. If a model is missing, its requests are skipped: add it.
- Ask before changing settings, schedules or running sessions.
