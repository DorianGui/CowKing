#!/usr/bin/env python3
"""Job files for the dispatcher skill. Standard library only.

  dispatch.py --root PROJECT init [--agy PATH] [--add-dir DIR ...]
  dispatch.py --root PROJECT new SLUG --title T [--worker claude|anti] [--model M]
                           [--ep EP] [--needs ID,ID] [--uses gpu]
  dispatch.py --root PROJECT board [--ep EP] [--all]
  dispatch.py --root PROJECT check-playbook      do the paths in dispatch/playbook.md still exist?
  dispatch.py --root PROJECT route ID            WAIT | REUSE <session> | FRESH | DONE
  dispatch.py --root PROJECT set ID key=value... (status, session, model, worker, title, ep, needs, uses)
  dispatch.py --root PROJECT anti-run ID [--resume] [--timeout SEC]
                                                 runs Antigravity (agy); start it in the background
"""
import argparse, json, os, re, shutil, subprocess, sys
from datetime import datetime, timezone

IDLE_MIN = 55          # the prompt cache lasts at most 60 minutes
MAX_ROUNDS = 3         # rounds in one session before a fresh one is cheaper
SETTABLE = ("status", "session", "model", "worker", "title", "ep", "needs", "uses")
STATUS = ("todo", "running", "review", "rework", "handoff", "blocked", "done")
KEYS = ("id", "ep", "title", "needs", "uses", "status", "worker", "model", "session", "round", "session_round", "active")

TEMPLATE = """
## Goal

## Accept when
<!-- one checkable line each; the worker adds evidence (a path or number) after it -->
- [ ]

## Read these
<!-- full paths, and which section -->

## Limits
<!-- finished work not to touch, spending limits, whose GPU -->

## Decided, and tried without success
<!-- what the user chose or rejected and why; what failed and why -->

## Current files

## Next step

## Questions for the user

## Worker rules
- This file is the whole brief. Do not explore the project beyond "Read these".
- Before ending every turn: update the sections above so a stranger could continue, replace old text instead of adding to it, keep the file under 80 lines, then run the status command you were given (`review`, `blocked`, or `handoff` when a batch is done and work remains).
- Tick a line under "Accept when" only with evidence. Report failures as failures.
- Do not approve your own visual work. Shrink images before reading them.
- Do not spend money, publish, message anyone, or delete files unless this file says the user agreed.
- Long commands go in the background; do not poll. Final reply: 5 lines at most, no recap.
"""


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


class Store:
    def __init__(self, root):
        self.dir = os.path.join(os.path.abspath(root), "dispatch")
        self.jobs = os.path.join(self.dir, "jobs")
        self.cfg = os.path.join(self.dir, "config.json")

    def path(self, jid):
        p = os.path.join(self.jobs, jid + ".md")
        if not re.fullmatch(r"[\w-]+", jid) or not os.path.exists(p):
            die(f"No job {jid}. Run board --all to see the ids.")
        return p

    def load(self, jid):
        with open(self.path(jid), encoding="utf-8-sig") as f:
            t = f.read()
        m = re.match(r"---\n(.*?)\n---\n", t, re.S)
        if not m:
            die(f"{jid}: the header between the two --- lines is damaged. Repair it by hand.")
        h = dict.fromkeys(KEYS, "")
        for line in m.group(1).splitlines():
            k, _, v = line.partition(":")
            h[k.strip()] = v.strip()
        return h, t[m.end():]

    def save(self, h, body):
        os.makedirs(self.jobs, exist_ok=True)
        head = "\n".join(f"{k}: {h.get(k, '')}" for k in KEYS)
        write(os.path.join(self.jobs, h["id"] + ".md"), f"---\n{head}\n---\n{body}")

    def config(self):
        try:
            with open(self.cfg, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {}


def idle(h):
    if not h["active"]:
        return None
    t = datetime.strptime(h["active"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 60


def split(v):
    return [x for x in re.split(r"[,\s]+", v) if x]


def check_start(st, h):
    """Refuse to start before the jobs it needs are done, or while a shared resource is taken."""
    for n in split(h["needs"]):
        o, _ = st.load(n)
        if o["status"] != "done":
            die(f"{h['id']} not started: it needs {n}, which is {o['status']}", 5)
    for f in os.listdir(st.jobs) if h["uses"] else []:
        if f.endswith(".md") and f[:-3] != h["id"]:
            o, _ = st.load(f[:-3])
            both = set(split(o["uses"])) & set(split(h["uses"]))
            if o["status"] == "running" and both:
                die(f"{h['id']} not started: {o['id']} is using {', '.join(sorted(both))}", 5)


def update(st, h, pairs):
    for p in pairs:
        k, eq, v = p.partition("=")
        if not eq or k not in SETTABLE:
            die(f"Cannot set {p!r}. Allowed: " + ", ".join(SETTABLE))
        v = " ".join(v.split())
        if k == "status":
            if v not in STATUS:
                die("status must be one of: " + ", ".join(STATUS))
            if v == "running" and h["status"] != "running":
                check_start(st, h)
                h["round"] = str(int(h["round"] or 0) + 1)
                h["session_round"] = str(int(h["session_round"] or 0) + 1)
        if k == "session" and v != h["session"]:
            h["session_round"] = "1" if h["status"] == "running" else "0"
        h[k] = v
    h["active"] = now()


def first_line(body, section):
    m = re.search(rf"^## {re.escape(section)}\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    text = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S) if m else ""
    return next((l.strip(" -*") for l in text.splitlines() if l.strip(" -*")), "")


def find_agy(cfg):
    local = os.path.join(os.environ.get("LOCALAPPDATA", ""), "agy", "bin", "agy.exe")
    exe = cfg.get("agy") or shutil.which("agy") or (local if os.path.exists(local) else "")
    return exe or die("Antigravity CLI (agy) not found. Run: init --agy <full path>")


def conversation_id(text):
    """The reply is JSON; look for a conversation id wherever it sits."""
    m = re.search(r'"(?:conversation|session|cascade)_?id"\s*:\s*"([\w-]{8,})"', text, re.I)
    return m.group(1) if m else ""


def anti_run(st, a):
    cfg = st.config()
    exe = find_agy(cfg)
    h, body = st.load(a.id)
    if h["status"] in ("running", "done"):
        die(f"{a.id} is {h['status']}; not started")
    if a.resume and not (h["worker"] == "anti" and h["session"]):
        die(f"{a.id} has no Antigravity conversation to resume; run without --resume")
    root = os.path.abspath(a.root)
    prompt = (f"读 {st.path(a.id)} ，按里面的 Goal、Accept when 和 Next step 完成，遵守 Limits 和 Worker rules。"
              "只改这份任务单 --- 头部以下的内容；头部由派活方维护，不用跑状态命令。"
              "结束前把 Current files、Next step、试过没用的做法写回任务单。"
              "回复不超过 5 行：产出路径，加上没做到的验收项。")
    cmd = [exe, "--mode", "auto", "--output-format", "json", "--print-timeout", f"{a.timeout}s"]
    if h["model"]:
        cmd += ["--model", h["model"]]
    for d in [root] + cfg.get("add_dirs", []):
        cmd += ["--add-dir", d]
    if a.resume:
        cmd += ["--conversation", h["session"]]
    update(st, h, ["worker=anti", "status=running"] + ([] if a.resume else ["session="]))
    if not a.resume:
        h["session_round"] = "1"
    st.save(h, body)
    logs = os.path.join(st.dir, "logs")
    os.makedirs(logs, exist_ok=True)
    out = os.path.join(logs, f"{a.id}-r{h['round']}")
    code = "?"
    try:
        with open(out + ".json", "wb") as o, open(out + ".err", "wb") as e:
            code = subprocess.run(cmd + ["-p", prompt], cwd=root, stdin=subprocess.DEVNULL,
                                  stdout=o, stderr=e, timeout=a.timeout + 60).returncode
    except subprocess.TimeoutExpired:
        code = "timeout"
    except OSError as x:
        code = f"could not start: {x}"
    with open(out + ".json", encoding="utf-8", errors="replace") as f:
        reply = f.read()
    ok = code == 0 and reply.strip()
    h, body = st.load(a.id)                       # Antigravity has edited the body meanwhile
    update(st, h, ["session=" + (conversation_id(reply) or h["session"]),
               "status=" + ("review" if ok else "blocked")])
    st.save(h, body)
    print(f"{'FINISHED' if ok else 'FAILED'}  {a.id}  exit {code}  log: {out}.json")
    if ok:
        print(reply.strip()[-1200:])
    else:
        with open(out + ".err", encoding="utf-8", errors="replace") as f:
            print(f.read().strip()[-800:])
        sys.exit(2)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--root", default=".")
    s = a.add_subparsers(dest="cmd", required=True)
    p = s.add_parser("init"); p.add_argument("--agy"); p.add_argument("--add-dir", action="append")
    p = s.add_parser("new"); p.add_argument("slug"); p.add_argument("--title", required=True)
    p.add_argument("--worker", choices=("claude", "anti"), default="claude")
    p.add_argument("--model", default="")
    for k in ("--ep", "--needs", "--uses"):
        p.add_argument(k, default="")
    p = s.add_parser("board"); p.add_argument("--all", action="store_true"); p.add_argument("--ep")
    s.add_parser("check-playbook")
    p = s.add_parser("route"); p.add_argument("id")
    p = s.add_parser("set"); p.add_argument("id"); p.add_argument("pairs", nargs="+")
    p = s.add_parser("anti-run"); p.add_argument("id"); p.add_argument("--resume", action="store_true")
    p.add_argument("--timeout", type=int, default=6600)
    a = a.parse_args()
    for f in (sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(encoding="utf-8")
    st = Store(a.root)

    if a.cmd == "init":
        os.makedirs(st.jobs, exist_ok=True)
        cfg = st.config()
        if a.agy:
            if not os.path.isfile(a.agy):
                die(f"Not a file: {a.agy}")
            cfg["agy"] = os.path.abspath(a.agy)
        if a.add_dir:
            cfg["add_dirs"] = [os.path.abspath(d) for d in a.add_dir]
        write(st.cfg, json.dumps(cfg, ensure_ascii=False, indent=1))
        print("Ready:", st.dir)

    elif a.cmd == "new":
        slug = re.sub(r"[^a-z0-9]+", "-", a.slug.lower()).strip("-")
        if not slug:
            die("SLUG needs ASCII letters or digits, e.g. s03-hand-fix")
        os.makedirs(st.jobs, exist_ok=True)
        jid = base = datetime.now().strftime("%m%d-") + slug
        n = 2
        while os.path.exists(os.path.join(st.jobs, jid + ".md")):
            jid, n = f"{base}-{n}", n + 1
        for dep in split(a.needs):
            st.path(dep)
        h = dict.fromkeys(KEYS, "")
        h.update(ep=a.ep.lower(), needs=",".join(split(a.needs)), uses=a.uses, id=jid, title=" ".join(a.title.split()), status="todo", worker=a.worker,
                 model=a.model or ("claude-sonnet-5-6" if a.worker == "claude" else ""),
                 round="0", session_round="0", active=now())
        st.save(h, TEMPLATE)
        print(jid, st.path(jid), sep="\n")

    elif a.cmd == "board":
        rows = []
        for f in sorted(os.listdir(st.jobs)) if os.path.isdir(st.jobs) else []:
            if f.endswith(".md"):
                h, body = st.load(f[:-3])
                if (a.all or h["status"] != "done") and (not a.ep or h["ep"] == a.ep.lower()):
                    rows.append((STATUS.index(h["status"]) if h["status"] in STATUS else 9, h, body))
        for _, h, body in sorted(rows, key=lambda r: (r[0], r[1]["id"])):
            i = idle(h)
            ago = "" if i is None else f"{i:.0f}m" if i < 120 else f"{i / 60:.0f}h"
            print(f"{h['id']} | {h['ep'] or '-'} | {h['status']} | {h['worker']} {h['model']} | round {h['round']} | {ago} ago | {h['title']}")
            q = first_line(body, "Questions for the user")
            nxt = first_line(body, "Next step")
            wait = [n for n in split(h["needs"]) if st.load(n)[0]["status"] != "done"]
            if wait and h["status"] != "done":
                print("   waits for:", ", ".join(wait))
            if q:
                print("   ASK USER:", q[:200])
            if nxt and h["status"] != "done":
                print("   next:", nxt[:160])
        print(f"{len(rows)} jobs. You are the dispatcher: brief, chase, report. Do not do the work here.")

    elif a.cmd == "check-playbook":
        pb = os.path.join(st.dir, "playbook.md")
        if not os.path.exists(pb):
            die("No dispatch/playbook.md yet. See references/playbook.md.")
        with open(pb, encoding="utf-8-sig") as f:
            text = f.read()
        paths = sorted({m for m in re.findall(r"`([^`\n]+)`", text)
                        if re.match(r"[A-Za-z]:[\\/]|/", m) and not re.search(r"[*<>|]", m)})
        gone = [x for x in paths if not os.path.exists(x)]
        for x in gone:
            print("GONE", x)
        print(f"{len(paths)} paths, {len(gone)} gone, {len(re.findall('MISSING', text))} marked MISSING, "
              f"{len(re.findall('CONFLICT', text))} marked CONFLICT")
        sys.exit(5 if gone or not paths else 0)

    elif a.cmd == "route":
        h, _ = st.load(a.id)
        i = idle(h)
        if h["status"] == "done":
            print("DONE")
        elif h["status"] == "running":
            print(f"WAIT  marked running, last update {i or 0:.0f} min ago. If the session list says it is not "
                  "running, set status=handoff and route again.")
        elif not h["session"]:
            print("FRESH  no session yet")
        elif h["status"] == "handoff":
            print("FRESH  the worker handed off")
        elif i is None or i > IDLE_MIN:
            print(f"FRESH  idle {i or 0:.0f} min, cache expired")
        elif int(h["session_round"] or 0) >= MAX_ROUNDS:
            print(f"FRESH  {h['session_round']} rounds in this session already")
        else:
            print(f"REUSE {h['session']}  idle {i:.0f} min, cache still warm")

    elif a.cmd == "set":
        h, body = st.load(a.id)
        update(st, h, a.pairs)
        st.save(h, body)
        print(f"{h['id']} | {h['status']} | round {h['round']} | session {h['session'] or '-'}")

    elif a.cmd == "anti-run":
        anti_run(st, a)


if __name__ == "__main__":
    main()
