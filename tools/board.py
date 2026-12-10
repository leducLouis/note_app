"""Board de tickets en fichiers Markdown + orchestrateur d'agents Claude Code.

    python3 tools/board.py init
    python3 tools/board.py new "Titre du ticket"
    python3 tools/board.py show
    python3 tools/board.py start T-001 | all
    python3 tools/board.py valider T-001
    python3 tools/board.py refuser T-001 "ce qui ne va pas"
    python3 tools/board.py reprendre T-001
    python3 tools/board.py run [--paralleles 3] [--budget 5]
    python3 tools/board.py serve [--port 8000]
    python3 tools/board.py merge T-001
"""
import argparse
import datetime
import html
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOARD = ROOT / "board"
WORKTREES = ROOT / ".worktrees"
STATE = BOARD / ".etat.json"
CLAUDE = os.environ.get("CLAUDE_BIN", "claude")

COLUMNS = {
    "0-need-human": "Need human",
    "1-backlog": "Backlog",
    "2-spec": "Spec",
    "3-spec-a-valider": "Spec à valider",
    "4-archi": "Archi",
    "5-dev": "Dev",
    "6-review": "Review",
    "7-done": "Done",
}
DISPLAY_ORDER = ["1-backlog", "2-spec", "3-spec-a-valider", "4-archi",
                 "5-dev", "6-review", "7-done", "0-need-human"]

# column processed by each agent, and where the ticket goes when the agent says OK
ROLES = {"spec": "2-spec", "archi": "4-archi", "dev": "5-dev", "review": "6-review"}
NEXT = {"spec": "3-spec-a-valider", "archi": "5-dev", "dev": "6-review", "review": "7-done"}

MAX_RETRIES = 3
STEP_TIMEOUT = 20 * 60
STEP_BUDGET = 2.0

TEMPLATE = """---
id: {id}
titre: {titre}
branche: tache/{id}
cout: 0
tentatives: 0
---
# {id} · {titre}

## Besoin
{besoin}

## Questions

## Spec produit

## Spec technique

## Revue

## Journal
"""


# ---------- tickets

def slugify(text):
    text = text.lower()
    for a, b in (("àâä", "a"), ("éèêë", "e"), ("îï", "i"), ("ôö", "o"), ("ùûü", "u"), ("ç", "c")):
        text = re.sub(f"[{a}]", b, text)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40]


def read_meta(path):
    meta = {}
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
    return meta


def write_meta(path, **changes):
    text = path.read_text(encoding="utf-8")
    meta = read_meta(path)
    meta.update({k: str(v) for k, v in changes.items()})
    head = "---\n" + "\n".join(f"{k}: {v}" for k, v in meta.items()) + "\n---\n"
    body = re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.S)
    path.write_text(head + body, encoding="utf-8")


def all_tickets():
    return sorted(BOARD.glob("*/T-*.md"), key=lambda p: p.name)


def find(ticket_id):
    ticket_id = ticket_id.upper()
    for path in all_tickets():
        if path.name.startswith(ticket_id + "-") or path.stem == ticket_id:
            return path
    raise LookupError(f"Ticket {ticket_id} introuvable")


def move(path, column):
    target = BOARD / column / path.name
    path.rename(target)
    return target


def comment(path, author, text):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with path.open("a", encoding="utf-8") as f:
        f.write(f"\n### {now} · {author}\n{text.strip()}\n")


def total_cost():
    return sum(float(read_meta(p).get("cout", 0) or 0) for p in all_tickets())


# ---------- git

def git(*args, cwd=ROOT):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def base_branch():
    return "main" if git("rev-parse", "--verify", "main").returncode == 0 else "master"


def ensure_worktree(path):
    meta = read_meta(path)
    tid, branch = meta["id"], meta["branche"]
    wt = WORKTREES / tid
    if wt.exists():
        return wt
    WORKTREES.mkdir(exist_ok=True)
    if git("rev-parse", "--verify", branch).returncode == 0:
        res = git("worktree", "add", str(wt), branch)
    else:
        res = git("worktree", "add", str(wt), "-b", branch, base_branch())
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip())
    # share the main venv; the symlink must stay out of git add -A
    venv = ROOT / ".venv"
    if venv.exists() and not (wt / ".venv").exists():
        (wt / ".venv").symlink_to(venv)
        exclude = Path(git("rev-parse", "--git-common-dir").stdout.strip()) / "info" / "exclude"
        exclude = exclude if exclude.is_absolute() else ROOT / exclude
        exclude.parent.mkdir(parents=True, exist_ok=True)
        if ".venv" not in (exclude.read_text() if exclude.exists() else "").split():
            with exclude.open("a") as f:
                f.write("\n.venv\n")
    return wt


def merge(path):
    meta = read_meta(path)
    tid, branch = meta["id"], meta["branche"]
    base = base_branch()
    if git("branch", "--show-current").stdout.strip() != base:
        return f"Merge non fait : le dépôt principal n'est pas sur {base}."
    res = git("merge", "--no-ff", branch, "-m", f"Merge {tid} : {meta['titre']}")
    if res.returncode != 0:
        git("merge", "--abort")
        return (f"Merge non fait ({res.stdout.strip() or res.stderr.strip()}). "
                f"À résoudre à la main, puis : python3 tools/board.py merge {tid}")
    git("worktree", "remove", "--force", str(WORKTREES / tid))
    write_meta(path, merge="ok")
    return f"Branche {branch} mergée dans {base}."


# ---------- one agent step

def run_agent(role, path):
    meta = read_meta(path)
    cwd = ensure_worktree(path) if role in ("dev", "review") else ROOT
    cmd = [CLAUDE, "-p", f"/{role} {path}",
           "--output-format", "json",
           "--permission-mode", "acceptEdits",
           "--max-budget-usd", str(STEP_BUDGET),
           "--add-dir", str(BOARD)]
    env = dict(os.environ, BOARD_ROLE=role, BOARD_TICKET=str(path), BOARD_DIR=str(BOARD))
    start = time.time()
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=STEP_TIMEOUT)
        out = json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        out = {"is_error": True, "result": f"Temps dépassé ({STEP_TIMEOUT // 60} min)."}
    except (json.JSONDecodeError, FileNotFoundError) as e:
        out = {"is_error": True, "result": f"Sortie illisible : {e}"}

    result = out.get("result") or ""
    found = re.findall(r"STATUT\s*:\s*(OK|BESOIN_HUMAIN|A_REPRENDRE)", result)
    status = found[-1] if found and not out.get("is_error") else "ERREUR"
    text = re.sub(r"\n?.*STATUT\s*:.*$", "", result.strip()).strip()
    models = ", ".join(out.get("modelUsage", {})) or "?"
    return {
        "id": meta["id"], "role": role, "status": status, "text": text or result,
        "cost": float(out.get("total_cost_usd") or 0), "model": models,
        "seconds": int(time.time() - start),
    }


def apply_result(res):
    path = find(res["id"])
    meta = read_meta(path)
    cost = float(meta.get("cout", 0) or 0) + res["cost"]
    write_meta(path, cout=f"{cost:.2f}")
    author = f"{res['role']} · {res['model']} · {res['cost']:.2f} $ · {res['seconds']} s"
    comment(path, author, f"{res['text']}\n\n**STATUT : {res['status']}**")
    column = ROLES[res["role"]]

    if res["status"] == "OK":
        path = move(path, NEXT[res["role"]])
        if res["role"] == "review":
            comment(path, "board", merge(path))
    elif res["status"] == "A_REPRENDRE":
        retries = int(meta.get("tentatives", 0) or 0) + 1
        write_meta(path, tentatives=retries)
        if retries >= MAX_RETRIES:
            write_meta(path, retour="5-dev")
            path = move(path, "0-need-human")
            comment(path, "board", f"{retries} allers-retours dev/review : un humain doit trancher.")
        else:
            path = move(path, "5-dev")
    else:
        write_meta(path, retour=column)
        path = move(path, "0-need-human")
    return path


# ---------- orchestrator

def lane_busy(ticket_id, running):
    """Only one ticket at a time in dev/review, so each branch starts from an up to date main."""
    if any(t != ticket_id and r in ("dev", "review") for t, (r, _) in running.items()):
        return True
    return WORKTREES.exists() and any(p.name != ticket_id for p in WORKTREES.iterdir() if p.is_dir())


def save_state(running, budget):
    STATE.write_text(json.dumps({
        "running": running, "total": round(total_cost(), 2), "budget": budget,
    }), encoding="utf-8")


def cmd_run(args):
    print(f"Orchestrateur lancé ({args.paralleles} agents max, budget {args.budget} $). Ctrl+C pour arrêter.")
    running = {}
    with ThreadPoolExecutor(max_workers=args.paralleles) as pool:
        try:
            while True:
                for tid, (role, fut) in list(running.items()):
                    if fut.done():
                        del running[tid]
                        try:
                            res = fut.result()
                        except Exception as e:
                            res = {"id": tid, "role": role, "status": "ERREUR", "text": str(e),
                                   "cost": 0, "model": "?", "seconds": 0}
                        path = apply_result(res)
                        print(f"  {tid} {role:<6} -> {res['status']:<13} {res['cost']:.2f} $  ({path.parent.name})")

                spent = total_cost()
                if spent < args.budget:
                    for role, column in ROLES.items():
                        for path in sorted((BOARD / column).glob("T-*.md")):
                            tid = read_meta(path)["id"]
                            if tid in running or len(running) >= args.paralleles:
                                continue
                            if role == "dev" and lane_busy(tid, running):
                                continue
                            print(f"  {tid} {role:<6} démarre")
                            running[tid] = (role, pool.submit(run_agent, role, path))
                elif not running:
                    print(f"Budget atteint ({spent:.2f} $), plus aucun agent lancé.")

                save_state({t: r for t, (r, _) in running.items()}, args.budget)
                time.sleep(3)
        except KeyboardInterrupt:
            print("\nArrêt demandé, on attend la fin des agents en cours...")
            for tid, (role, fut) in running.items():
                try:
                    apply_result(fut.result())
                except Exception as e:
                    print(f"  {tid} {role} : {e}")
            save_state({}, args.budget)


# ---------- human commands

def cmd_init(_):
    for column in COLUMNS:
        (BOARD / column).mkdir(parents=True, exist_ok=True)
    gitignore = ROOT / ".gitignore"
    lines = gitignore.read_text().splitlines() if gitignore.exists() else []
    missing = [x for x in ("board/", ".worktrees/") if x not in lines]
    if missing:
        with gitignore.open("a") as f:
            f.write("\n" + "\n".join(missing) + "\n")
    print(f"Board prêt dans {BOARD.relative_to(ROOT)}/")


def cmd_new(args):
    numbers = [int(p.stem[2:5]) for p in all_tickets()]
    tid = f"T-{max(numbers, default=0) + 1:03d}"
    path = BOARD / "1-backlog" / f"{tid}-{slugify(args.titre)}.md"
    path.write_text(TEMPLATE.format(id=tid, titre=args.titre, besoin=args.besoin or ""),
                    encoding="utf-8")
    print(path.relative_to(ROOT))


def cmd_show(_):
    for column in DISPLAY_ORDER:
        tickets = sorted((BOARD / column).glob("T-*.md"))
        print(f"\n{COLUMNS[column]} ({len(tickets)})")
        for path in tickets:
            meta = read_meta(path)
            print(f"  {meta['id']}  {meta['titre']}  [{meta.get('cout', 0)} $]")
    print(f"\nCoût total : {total_cost():.2f} $")


def human_move(ticket_id, source, target, note=None):
    path = find(ticket_id)
    if source and path.parent.name != source:
        sys.exit(f"{ticket_id} est dans « {COLUMNS[path.parent.name]} », pas dans « {COLUMNS[source]} »")
    path = move(path, target)
    if note:
        comment(path, "humain", note)
    print(f"{ticket_id} -> {COLUMNS[target]}")


def cmd_start(args):
    ids = [read_meta(p)["id"] for p in sorted((BOARD / "1-backlog").glob("T-*.md"))] \
        if args.id == "all" else [args.id]
    for tid in ids:
        human_move(tid, "1-backlog", "2-spec")


def cmd_valider(args):
    human_move(args.id, "3-spec-a-valider", "4-archi", "Spec validée.")


def cmd_refuser(args):
    human_move(args.id, "3-spec-a-valider", "2-spec", f"Spec refusée : {args.motif}")


def cmd_reprendre(args):
    path = find(args.id)
    target = read_meta(path).get("retour") or "2-spec"
    human_move(args.id, "0-need-human", target, "Réponse apportée, on reprend.")


def cmd_merge(args):
    print(merge(find(args.id)))


# ---------- web view

PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="3"><title>Board</title><style>
body{{font:14px system-ui,sans-serif;margin:0;background:#f4f5f7;color:#172b4d}}
header{{padding:12px 20px;background:#fff;border-bottom:1px solid #ddd;display:flex;gap:24px}}
.cols{{display:flex;gap:10px;padding:16px;overflow-x:auto}}
.col{{background:#ebecf0;border-radius:6px;flex:1;min-width:130px;padding:8px}}
.col h3{{font-size:12px;text-transform:uppercase;margin:4px 4px 10px;color:#5e6c84}}
.col.need h3{{color:#de350b}}
.card{{display:block;background:#fff;border-radius:4px;padding:8px;margin-bottom:8px;
color:inherit;text-decoration:none;box-shadow:0 1px 2px rgba(0,0,0,.15)}}
.card small{{color:#5e6c84}} .run{{border-left:4px solid #0052cc}}
.run small b{{color:#0052cc}} pre{{white-space:pre-wrap;font:13px ui-monospace,monospace}}
.ticket{{max-width:900px;margin:20px auto;background:#fff;padding:20px;border-radius:6px}}
</style></head><body>{body}</body></html>"""


def render_board():
    state = json.loads(STATE.read_text()) if STATE.exists() else {"running": {}, "budget": "?"}
    head = (f"<header><b>Board note_app</b><span>Coût : {total_cost():.2f} $ / {state['budget']} $</span>"
            f"<span>Agents actifs : {len(state['running'])}</span></header>")
    cols = []
    for column in DISPLAY_ORDER:
        cards = []
        for path in sorted((BOARD / column).glob("T-*.md")):
            meta = read_meta(path)
            role = state["running"].get(meta["id"])
            badge = f" · <b>{role} en cours…</b>" if role else ""
            cards.append(f'<a class="card{" run" if role else ""}" href="/{meta["id"]}">'
                         f'<b>{meta["id"]}</b> {html.escape(meta["titre"])}<br>'
                         f'<small>{meta.get("cout", 0)} ${badge}</small></a>')
        css = "col need" if column == "0-need-human" else "col"
        cols.append(f'<div class="{css}"><h3>{COLUMNS[column]} ({len(cards)})</h3>{"".join(cards)}</div>')
    return head + f'<div class="cols">{"".join(cols)}</div>'


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path.strip("/")
        if name.startswith("T-"):
            try:
                path = find(name)
            except LookupError:
                self.send_error(404)
                return
            body = (f'<div class="ticket"><a href="/">← board</a> · {COLUMNS[path.parent.name]}'
                    f'<pre>{html.escape(path.read_text(encoding="utf-8"))}</pre></div>')
            page = PAGE.replace('<meta http-equiv="refresh" content="3">', "").format(body=body)
        else:
            page = PAGE.format(body=render_board())
        data = page.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def cmd_serve(args):
    print(f"Board sur http://localhost:{args.port}")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


def main():
    parser = argparse.ArgumentParser(description="Board de tickets et orchestrateur d'agents")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(func=cmd_init)
    p = sub.add_parser("new")
    p.add_argument("titre")
    p.add_argument("--besoin", default="")
    p.set_defaults(func=cmd_new)
    sub.add_parser("show").set_defaults(func=cmd_show)
    for name, func in (("start", cmd_start), ("valider", cmd_valider),
                       ("reprendre", cmd_reprendre), ("merge", cmd_merge)):
        p = sub.add_parser(name)
        p.add_argument("id")
        p.set_defaults(func=func)
    p = sub.add_parser("refuser")
    p.add_argument("id")
    p.add_argument("motif")
    p.set_defaults(func=cmd_refuser)
    p = sub.add_parser("run")
    p.add_argument("--paralleles", type=int, default=3)
    p.add_argument("--budget", type=float, default=5.0)
    p.set_defaults(func=cmd_run)
    p = sub.add_parser("serve")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_serve)
    args = parser.parse_args()
    if args.cmd != "init" and not BOARD.exists():
        sys.exit("Pas de board : lance d'abord  python3 tools/board.py init")
    try:
        args.func(args)
    except LookupError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
