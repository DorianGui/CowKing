#!/usr/bin/env python3
"""Token usage audit for Claude Code transcripts. Read-only, standard library only.

  python token_audit.py                       # ~/.claude/projects, last 30 days
  python token_audit.py --days 7 --top 15
  python token_audit.py --path DIR [--path DIR2]   # *.jsonl transcripts, or saved
                                                   # list_events results (*.txt)

Costs are API list-price equivalents, useful as weights. They are not a bill.
"""
import argparse, base64, glob, json, math, os, struct, sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

# $/MTok: input, cache read, output. Cache writes: 1.25x input (5 min), 2x (1 h).
# Checked 2026-12. First matching prefix wins; update when prices change.
PRICES = [
    ("claude-fable-5-2", 8, .20, 40), ("claude-fable-5-1", 10, .25, 50),
    ("claude-fable", 10, 1.0, 50),
    ("claude-opus-5-6", 4, .20, 20), ("claude-opus-5-5", 4, .20, 20),
    ("claude-opus", 5, .50, 25),
    ("claude-sonnet-5-6", 2, .10, 10), ("claude-sonnet-5-5", 2, .10, 10),
    ("claude-sonnet-5", 2, .20, 10), ("claude-sonnet", 3, .30, 15),
    ("claude-haiku-5-5", .10, .01, .50), ("claude-haiku", 1, .10, 5),
]
COLD_MIN = 20_000        # smaller cache rewrites are ignored
BIG_CTX = 150_000        # context above this counts as "carrying too much"


def price(model):
    for p, i, r, o in PRICES:
        if (model or "").startswith(p):
            return i, r, o
    return None


def ts(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def image_dims(b64):
    try:
        raw = base64.b64decode(b64[:400_000 // 4 * 4])
    except Exception:
        return None
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", raw[16:24])
    if raw[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(raw):
            if raw[i] != 0xFF:
                i += 1
                continue
            m = raw[i + 1]
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", raw[i + 5:i + 9])
                return w, h
            if m == 0xFF or 0xD0 <= m <= 0xD8:
                i += 1 if m == 0xFF else 2
                continue
            i += 2 + struct.unpack(">H", raw[i + 2:i + 4])[0]
    return None


def image_tokens(w, h):
    k = min(1, 2576 / max(w, h))
    return min(4784, math.ceil(w * k / 28) * math.ceil(h * k / 28))


def text_tokens(s):
    wide = sum(1 for c in s if ord(c) > 0x2E80)
    return int(wide + (len(s) - wide) / 3.5)


def records(path):
    """Yield (role, record) in the transcript's own shape."""
    if path.endswith(".jsonl"):
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("type") in ("user", "assistant"):
                    yield r["type"], r
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        t = f.read()
    at = t.find('{"ccr"', 0, 2000)
    if at < 0:
        return
    try:
        data = json.JSONDecoder().raw_decode(t[at:])[0]["ccr"].get("data")
    except ValueError:
        return
    for e in data if isinstance(data, list) else []:
        for role in ("assistant", "user"):
            if role in e:
                yield role, {"uuid": e[role].get("uuid"),
                             **(e[role].get("internal_anthropic_catchall") or {})}


def collect(paths, since):
    reqs, results, humans, seen, names, titles = {}, [], defaultdict(list), set(), {}, {}
    files = []
    for p in paths:
        p = os.path.expanduser(p)
        files += [p] if os.path.isfile(p) else (
            glob.glob(os.path.join(p, "**", "*.jsonl"), recursive=True)
            + glob.glob(os.path.join(p, "*.txt")))
    for path in sorted(set(files)):
        for role, r in records(path):
            m = r.get("message") or {}
            if not r.get("timestamp") or ts(r["timestamp"]) < since:
                continue
            sid = r.get("sessionId") or r.get("session_id") or os.path.basename(path)
            side = r.get("parent_tool_use_id") or (
                r.get("agentId") or "sidechain" if r.get("isSidechain") else None)
            key = (sid, side or "")
            t = ts(r["timestamp"])
            content = m.get("content")
            if role == "assistant":
                for b in content if isinstance(content, list) else []:
                    if b.get("type") == "tool_use":
                        names[b.get("id")] = (b.get("name"), b.get("input") or {})
                u, mid = m.get("usage") or {}, m.get("id")
                if not mid or not price(m.get("model")):
                    continue
                cc = u.get("cache_creation") or {}
                w1 = cc.get("ephemeral_1h_input_tokens") or 0
                w5 = (u.get("cache_creation_input_tokens") or 0) - w1
                q = reqs.setdefault(mid, dict(key=key, t=t, model=m["model"], out=0))
                q.update(t=min(q["t"], t), inp=u.get("input_tokens") or 0, w1=w1, w5=max(0, w5),
                         read=u.get("cache_read_input_tokens") or 0,
                         out=max(q["out"], u.get("output_tokens") or 0))
                continue
            uid = r.get("uuid")
            if uid and uid in seen:
                continue
            seen.add(uid)
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            for b in content or []:
                if b.get("type") == "text" and not (b.get("text") or "").startswith(
                        ("[Image:", "This session is being continued", "[Request interrupted")):
                    kind = (r.get("origin") or {}).get("kind") or "unknown"
                    if not r.get("isMeta") and side is None:
                        humans[key].append((t, kind))
                        if kind in ("human", "unknown") and not b["text"].lstrip().startswith("<"):
                            titles.setdefault(sid, " ".join(b["text"].split())[:36])
                if b.get("type") != "tool_result":
                    continue
                name, inp = names.get(b.get("tool_use_id"), ("?", {}))
                body = b.get("content")
                text = img = nimg = 0
                for x in body if isinstance(body, list) else [{"type": "text", "text": str(body or "")}]:
                    if x.get("type") == "image":
                        d = image_dims((x.get("source") or {}).get("data") or "")
                        img += image_tokens(*d) if d else 1600
                        nimg += 1
                    else:
                        text += text_tokens(x.get("text") or "")
                results.append(dict(key=key, t=t, name=name, text=text, img=img, nimg=nimg,
                                    what=str(inp.get("file_path") or inp.get("url")
                                             or inp.get("description") or inp.get("command") or "")[:70]))
    return list(reqs.values()), results, humans, titles, len(files)


def analyse(reqs, results):
    by = defaultdict(list)
    for q in reqs:
        by[q["key"]].append(q)
    cold = []
    for key, qs in by.items():
        qs.sort(key=lambda q: q["t"])
        prev = None
        for q in qs:
            i, r, o = price(q["model"])
            w = q["w1"] + q["w5"]
            q["ctx"] = q["read"] + w + q["inp"]
            wrate = (q["w1"] * 2 + q["w5"] * 1.25) / w * i if w else 0
            lost, why = 0, ""
            if prev is None:
                if w >= COLD_MIN and q["read"] < w:
                    lost, why = w, "start"
            elif q["ctx"] < prev["ctx"] * .6:
                why = "compact"                 # a compaction or /clear, not waste
            elif prev["ctx"] - q["read"] >= COLD_MIN:
                lost = min(w, prev["ctx"] - q["read"])
                gap = (q["t"] - prev["t"]).total_seconds() / 60
                why = ("model" if q["model"] != prev["model"] else
                       "idle" if gap > 55 else "prefix")
            q["cold"] = lost if lost >= COLD_MIN else 0
            q["c_read"] = q["read"] * r / 1e6
            q["c_cold"] = q["cold"] * wrate / 1e6
            q["c_compact"] = w * wrate / 1e6 if why == "compact" else 0
            q["c_new"] = (0 if why == "compact" else (w - q["cold"]) * wrate / 1e6) + q["inp"] * i / 1e6
            q["c_out"] = q["out"] * o / 1e6
            q["c_big"] = max(0, q["read"] - BIG_CTX) * r / 1e6
            if q["cold"]:
                cold.append((q, why, (q["t"] - prev["t"]).total_seconds() / 60 if prev else 0))
            q["why"] = why
            prev = q
    for x in results:                            # write once, then re-read until compaction
        after = [q for q in by.get(x["key"], []) if q["t"] > x["t"]]
        n = 0
        for q in after:
            if q["why"] == "compact":
                break
            n += 1
        x["reads"] = n
        i, r, _ = price(after[0]["model"]) if after else (0, 0, 0)
        x["cost"] = (x["text"] + x["img"]) * (2 * i + max(0, n - 1) * r) / 1e6 if after else 0
    return by, cold


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--path", action="append")
    a.add_argument("--days", type=float, default=30)
    a.add_argument("--top", type=int, default=10)
    a = a.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    root = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "projects")
    since = datetime.now(timezone.utc) - timedelta(days=a.days)
    reqs, results, humans, titles, nfiles = collect(a.path or [root], since)
    if not reqs:
        sys.exit("No usage records found. Pass --path to the transcript folder.")
    by, cold = analyse(reqs, results)
    S = lambda k, qs=reqs: sum(q[k] for q in qs)
    total = S("c_read") + S("c_cold") + S("c_new") + S("c_out") + S("c_compact")
    pct = lambda x: f"${x:8.2f} {x / total * 100:5.1f}%"
    ctx = sorted(q["ctx"] for q in reqs)
    print(f"{nfiles} files, {len(by)} threads, {len(reqs)} requests, "
          f"{min(q['t'] for q in reqs):%Y-%m-%d} to {max(q['t'] for q in reqs):%Y-%m-%d}")
    print("\n## Where the cost goes (list-price equivalent, not a bill)")
    print(f"cache reads (carrying history)  {pct(S('c_read'))}   {S('read') / 1e6:.1f}M tokens")
    print(f"  of which above {BIG_CTX // 1000}K context    {pct(S('c_big'))}")
    print(f"cold rewrites (cache lost)      {pct(S('c_cold'))}   {S('cold') / 1e6:.1f}M tokens, {len(cold)} times")
    print(f"rebuild after compaction        {pct(S('c_compact'))}   {sum(q['why'] == 'compact' for q in reqs)} times")
    print(f"new input                       {pct(S('c_new'))}")
    print(f"output (often under-recorded)   {pct(S('c_out'))}")
    print(f"context per request: median {ctx[len(ctx) // 2]:,}  p90 {ctx[int(len(ctx) * .9)]:,}  max {ctx[-1]:,}")

    print("\n## By model")
    for m, n in Counter(q["model"] for q in reqs).most_common():
        qs = [q for q in reqs if q["model"] == m]
        print(f"{m:24} {n:6} req {pct(sum(S(k, qs) for k in ('c_read', 'c_cold', 'c_new', 'c_out', 'c_compact')))}")

    print("\n## Cold rewrites by cause")
    why = defaultdict(list)
    for q, w, g in cold:
        why[w].append(q)
    label = dict(idle="idle over 55 min, cache expired", start="first request in range",
                 model="model switched", prefix="prefix changed or evicted")
    for w, qs in sorted(why.items(), key=lambda x: -S("c_cold", x[1])):
        print(f"{label[w]:34} {len(qs):4}x {pct(S('c_cold', qs))}  avg {S('cold', qs) // len(qs):,} tokens")
    for q, w, g in sorted(cold, key=lambda x: -x[0]["c_cold"])[:a.top]:
        print(f"   {q['t']:%m-%d %H:%M} {q['key'][0][-8:]} {w:7} gap {g:6.0f} min  {q['cold']:8,} tok  ${q['c_cold']:.2f}")

    print("\n## Tool results: lifetime cost (written once, re-read every later request)")
    tool = defaultdict(lambda: [0, 0, 0, 0.0])
    for x in results:
        k = x["name"] + (" [image]" if x["nimg"] else "")
        v = tool[k]
        v[0] += 1; v[1] += x["text"] + x["img"]; v[2] += x["reads"]; v[3] += x["cost"]
    for k, v in sorted(tool.items(), key=lambda x: -x[1][3])[:a.top]:
        print(f"{k:44} {v[0]:5}x  ~{v[1] / 1000:7.0f}K tok  re-read {v[2] / v[0]:5.1f}x  {pct(v[3])}")
    print("largest single results:")
    for x in sorted(results, key=lambda x: -(x["text"] + x["img"]))[:a.top]:
        print(f"   ~{x['text'] + x['img']:7,} tok  {x['name']}  {x['what']}")

    print("\n## Top sessions")
    ses = defaultdict(list)
    for q in reqs:
        ses[q["key"][0]].append(q)
    cost = lambda qs: sum(S(k, qs) for k in ("c_read", "c_cold", "c_new", "c_out", "c_compact"))
    for sid, qs in sorted(ses.items(), key=lambda x: -cost(x[1]))[:a.top]:
        turns = sum(1 for k, v in humans.items() if k[0] == sid for _ in v)
        print(f"{sid[-8:]} {pct(cost(qs))}  {len(qs):5} req {turns:4} msgs  avg ctx {S('ctx', qs) // len(qs):8,}"
              f"  cold ${S('c_cold', qs):.2f}  {titles.get(sid, '')}")


if __name__ == "__main__":
    main()
