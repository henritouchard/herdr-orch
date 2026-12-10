#!/usr/bin/env python3
"""orch view : interface web locale pour lire et répondre aux agents orch.

Python 3 stdlib uniquement. Écoute sur 127.0.0.1 seulement.
Toutes les actions passent par la CLI orch (liste d'arguments, jamais de shell).
"""
import argparse
import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
REGISTRY = Path(os.environ.get("ORCH_REGISTRY", Path.home() / ".agents" / "orch-projects.json"))
ORCH_BIN = os.environ.get("ORCH_BIN") or str(HERE.parent / "bin" / "orch")

PROJ_RE = re.compile(r"^[a-z][a-z0-9-]{0,11}$")
AGENT_RE = re.compile(r"^[a-z][a-z0-9_-]{0,18}$")
COORD = "coord"
KEYS_OK = {"up", "down", "left", "right", "enter", "esc", "tab", "space", "backspace", "y", "n", *map(str, range(10))}
MAX_TEXT = 100_000


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# --- lecture de l'état -----------------------------------------------------------

def registry():
    try:
        data = json.loads(REGISTRY.read_text())
        return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
    except (OSError, ValueError):
        return {}


def project_home(p):
    """Valide le nom de projet contre le registre et renvoie (racine, ORCH_HOME)."""
    if not isinstance(p, str) or not PROJ_RE.match(p):
        raise ApiError(400, "nom de projet invalide")
    root = registry().get(p)
    if not root:
        raise ApiError(404, f"projet inconnu : {p}")
    home = Path(root) / ".agents" / "orch"
    if not (home / "config.json").is_file():
        raise ApiError(404, f"projet introuvable sur disque : {root}")
    return Path(root), home


def agent_dir(home, a):
    if not isinstance(a, str) or not AGENT_RE.match(a):
        raise ApiError(400, "nom d'agent invalide")
    d = home / COORD if a == COORD else home / "agents" / a
    if not (d / "meta.json").is_file():
        raise ApiError(404, f"agent inconnu : {a}")
    return d


def read(path, default=""):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return default


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default if default is not None else {}


def topics_of(summary):
    out, on = [], False
    for line in summary.splitlines():
        if line.startswith("## "):
            on = line.startswith("## Sujets")
        elif on and re.match(r"^[-*] ", line):
            out.append(re.sub(r"^[-*] +", "", line))
    return out


def herdr_live():
    """Etat live des agents Herdr, par nom : {nom: agent_status}."""
    try:
        r = subprocess.run(["herdr", "agent", "list"], capture_output=True, text=True, timeout=5)
        agents = json.loads(r.stdout).get("result", {}).get("agents", [])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    return {a["name"]: a.get("agent_status", "?") for a in agents if a.get("name")}


def herdr_workspace_for(project):
    """Workspace Herdr portant le nom du projet (celui d'orch up), pour y ouvrir les onglets."""
    try:
        r = subprocess.run(["herdr", "workspace", "list"], capture_output=True, text=True, timeout=5)
        for w in json.loads(r.stdout).get("result", {}).get("workspaces", []):
            if w.get("label") == project:
                return w.get("workspace_id")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return None


def agent_entry(home, d, live, proj):
    m = read_json(d / "meta.json")
    name = m.get("name") or d.name
    sessions = sorted((d / "sessions").glob("*.md")) if (d / "sessions").is_dir() else []
    return {
        "name": name,
        "status": m.get("status", "?"),
        "live": live.get(f"{proj}-{name}"),
        "updated": m.get("updated", ""),
        "goal": m.get("goal", ""),
        "title": m.get("title", ""),
        "backend": m.get("backend", ""),
        "imported": bool(m.get("imported")),
        "sessions": len(sessions),
        "topics": topics_of(read(d / "summary.md")),
    }


def list_agents(home, proj, live):
    out = []
    if (home / COORD / "meta.json").is_file():
        out.append(agent_entry(home, home / COORD, live, proj))
    agents = home / "agents"
    others = []
    if agents.is_dir():
        for d in agents.iterdir():
            if (d / "meta.json").is_file():
                others.append(agent_entry(home, d, live, proj))
    # Les plus récents d'abord.
    others.sort(key=lambda a: a["updated"], reverse=True)
    return out + others


def parse_session(text):
    """Découpe un fichier de session en en-tête + entrées Prompt / Réponse."""
    head, entries, cur = [], [], None
    for line in text.splitlines():
        m = re.match(r"^### (Prompt|Réponse)\s*(?:\((.*)\))?\s*$", line)
        if m:
            if cur:
                entries.append(cur)
            cur = {"role": "user" if m.group(1) == "Prompt" else "agent", "date": m.group(2) or "", "lines": []}
        elif cur is not None:
            cur["lines"].append(line)
        else:
            head.append(line)
    if cur:
        entries.append(cur)
    for e in entries:
        e["text"] = "\n".join(e.pop("lines")).strip("\n")
    title = next((l[2:].strip() for l in head if l.startswith("# ")), "")
    info = {}
    for l in head:
        m = re.match(r"^(Début|Session|cwd)\s*:\s*(.*)$", l)
        if m:
            info[m.group(1)] = m.group(2)
    return {"title": title, "started": info.get("Début", ""), "entries": entries,
            "intro": "\n".join(l for l in head if not l.startswith("# ") and not re.match(r"^(Début|Session|cwd)\s*:", l)).strip()}


def dir_mtime(d):
    paths = [d / "meta.json", d / "summary.md"]
    if (d / "sessions").is_dir():
        paths += list((d / "sessions").glob("*.md"))
    return max((p.stat().st_mtime for p in paths if p.exists()), default=0)


# --- activité en direct ----------------------------------------------------------------
# Source : le transcript JSONL que Claude Code écrit au fil de l'eau (texte intermédiaire,
# appels d'outils, résultats). Lu par la fin, depuis le dernier début de tour. Les autres
# backends n'ont pas de lecteur de transcript : repli sur l'écran de l'onglet Herdr.

SID_RE = re.compile(r"^[0-9a-fA-F-]{8,64}$")
CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
ACT_CACHE = {}  # chemin du transcript -> (signature, activité)
ACT_ITEMS = 150
ACT_TAIL, ACT_TAIL_MAX = 256 * 1024, 16 * 1024 * 1024


def claude_transcript(sid):
    if not isinstance(sid, str) or not SID_RE.match(sid):
        return None
    try:
        hits = [(f.stat().st_mtime, f) for f in (CLAUDE_DIR / "projects").glob(f"*/{sid}.jsonl")]
    except OSError:
        return None
    return max(hits)[1] if hits else None


def clip(s, n):
    """Garde le début et la fin d'un texte trop long."""
    if not isinstance(s, str):
        s = json.dumps(s, ensure_ascii=False, indent=1)
    if len(s) <= n:
        return s
    return f"{s[:n // 2]}\n… ({len(s) - n} caractères coupés) …\n{s[-n // 2:]}"


def is_turn_start(o):
    """Vrai prompt (pas un résultat d'outil) ou fin du tour précédent."""
    if o.get("type") == "system":
        return o.get("subtype") == "turn_duration"
    if o.get("type") != "user" or o.get("isMeta"):
        return False
    c = (o.get("message") or {}).get("content")
    return isinstance(c, str) or (isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "text" for x in c))


def transcript_turn(path, size):
    """Enregistrements du tour en cours : (début du tour, suite, tronqué)."""
    n = ACT_TAIL
    while True:
        start = max(0, size - n)
        with open(path, "rb") as f:
            f.seek(start)
            lines = f.read(size - start).split(b"\n")
        if start > 0:
            lines = lines[1:]  # première ligne incomplète
        recs = []
        for raw in lines:
            if not any(t in raw for t in (b'"type":"user"', b'"type":"assistant"', b'"type":"system"')):
                continue
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            if isinstance(o, dict) and o.get("type") in ("user", "assistant", "system") and not o.get("isSidechain"):
                recs.append(o)
        i = next((i for i in range(len(recs) - 1, -1, -1) if is_turn_start(recs[i])), None)
        if i is not None:
            return recs[i], recs[i + 1:], False
        if start == 0 or n >= ACT_TAIL_MAX:
            return None, recs, start > 0
        n *= 4


def tool_brief(inp):
    for k in ("command", "file_path", "pattern", "url", "query", "description", "prompt", "skill", "path"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip().split("\n")[0][:300]
    return json.dumps(inp, ensure_ascii=False)[:300] if inp else ""


def result_text(c):
    if isinstance(c, list):
        c = "\n".join(x.get("text", "") if x.get("type") == "text" else f"[{x.get('type', '?')}]"
                      for x in c if isinstance(x, dict))
    return clip(c if isinstance(c, str) else "", 3000)


def transcript_activity(path):
    st = path.stat()
    sig = f"{st.st_size}:{st.st_mtime_ns}"
    hit = ACT_CACHE.get(str(path))
    if hit and hit[0] == sig:
        return hit[1]
    first, recs, truncated = transcript_turn(path, st.st_size)
    items, tools = [], {}
    for o in recs:
        content = (o.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for x in content:
            if not isinstance(x, dict):
                continue
            t = x.get("type")
            if t == "text" and o["type"] == "assistant" and (x.get("text") or "").strip():
                items.append({"k": "text", "text": clip(x["text"], 20000)})
            elif t == "thinking" and (x.get("thinking") or "").strip():
                items.append({"k": "think", "text": clip(x["thinking"], 4000)})
            elif t == "tool_use":
                inp = x.get("input") if isinstance(x.get("input"), dict) else {}
                cmd = inp.get("command")
                it = {"k": "tool", "id": str(x.get("id", "")), "name": str(x.get("name", "?")), "state": "run",
                      "brief": tool_brief(inp), "input": clip(cmd if isinstance(cmd, str) else inp, 3000), "result": ""}
                tools[it["id"]] = it
                items.append(it)
            elif t == "tool_result" and x.get("tool_use_id") in tools:
                it = tools[x["tool_use_id"]]
                it["state"] = "err" if x.get("is_error") else "ok"
                it["result"] = result_text(x.get("content"))
    act = {"source": "transcript", "sig": sig, "started": (first or {}).get("timestamp", ""),
           "skipped": max(0, len(items) - ACT_ITEMS) or (1 if truncated else 0), "items": items[-ACT_ITEMS:]}
    ACT_CACHE[str(path)] = (sig, act)
    return act


def read_screen(p, a):
    """Écran de l'onglet Herdr, ou None si l'onglet est fermé."""
    # Un agent bloqué (écran alternatif) ne se lit que par sa partie visible.
    for args in (["--source", "recent-unwrapped", "--lines", "80"], ["--source", "visible"]):
        try:
            r = subprocess.run(["herdr", "agent", "read", f"{p}-{a}", *args],
                               capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            raise ApiError(502, "herdr ne répond pas")
        if r.returncode == 0:
            return r.stdout
        if "agent_not_idle" not in (r.stdout + r.stderr):
            break
    return None


# --- actions via la CLI orch ---------------------------------------------------------

def run_orch(root, home, args, stdin=None, project=None, timeout=180):
    env = dict(os.environ, ORCH_HOME=str(home), HERDR_ENV="1")
    env.pop("HERDR_WORKSPACE_ID", None)
    if project:
        # Les onglets d'agents vont dans le workspace Herdr du projet. S'il n'existe pas,
        # « orch up » le crée (avec le coordinateur) : sinon l'onglet atterrirait dans le
        # workspace que l'humain regarde.
        ws = herdr_workspace_for(project)
        if not ws:
            subprocess.run([ORCH_BIN, "up", project], capture_output=True, text=True,
                           cwd=str(root), env=env, timeout=timeout)
            ws = herdr_workspace_for(project)
        if ws:
            env["HERDR_WORKSPACE_ID"] = ws
    try:
        r = subprocess.run([ORCH_BIN, *args], input=stdin, capture_output=True, text=True,
                           cwd=str(root), env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ApiError(504, "orch n'a pas répondu à temps")
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0:
        code = "agent_blocked" if re.search(r"agent_blocked|agent_not_ready|attend peut-être une réponse", out) else "orch_error"
        return {"ok": False, "code": code, "message": out}
    blocked = "attend une réponse au démarrage" in out or "gardée en attente" in out
    return {"ok": True, "blocked": blocked, "message": out}


# --- HTTP ------------------------------------------------------------------------------

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "orch-view"

    def log_message(self, fmt, *args):
        if os.environ.get("ORCH_VIEW_DEBUG"):
            super().log_message(fmt, *args)

    # Protection : DNS rebinding (Host) et requêtes d'autres sites (en-tête obligatoire en POST).
    def host_ok(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost", "[::1]")

    def send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.host_ok():
            return self.send_json(403, {"error": "hôte refusé"})
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in STATIC:
                name, ctype = STATIC[u.path]
                body = (HERE / name).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if u.path == "/api/projects":
                return self.send_json(200, self.api_projects())
            if u.path == "/api/project":
                return self.send_json(200, self.api_project(q.get("p")))
            if u.path == "/api/agent":
                return self.send_json(200, self.api_agent(q.get("p"), q.get("a"), q.get("since")))
            if u.path == "/api/live":
                return self.send_json(200, self.api_live(q.get("p"), q.get("a")))
            if u.path == "/api/activity":
                return self.send_json(200, self.api_activity(q.get("p"), q.get("a"), q.get("sig")))
            return self.send_json(404, {"error": "introuvable"})
        except ApiError as e:
            return self.send_json(e.status, {"error": e.message})

    def do_POST(self):
        if not self.host_ok():
            return self.send_json(403, {"error": "hôte refusé"})
        if self.headers.get("X-Orch-View") != "1" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send_json(403, {"error": "requête refusée"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_TEXT * 2:
                raise ApiError(413, "message trop long")
            try:
                data = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise ApiError(400, "JSON invalide")
            if not isinstance(data, dict):
                raise ApiError(400, "JSON invalide")
            path = urlparse(self.path).path
            p = data.get("p")
            root, home = project_home(p)
            if path == "/api/send":
                a, text = data.get("a"), data.get("text")
                agent_dir(home, a)
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                    raise ApiError(400, "message vide ou trop long")
                return self.send_json(200, run_orch(root, home, ["send", a, "-"], stdin=text, project=p))
            if path == "/api/focus":
                a = data.get("a"); agent_dir(home, a)
                return self.send_json(200, run_orch(root, home, ["focus", a], timeout=15))
            if path == "/api/reopen":
                a = data.get("a"); agent_dir(home, a)
                if a == COORD:
                    return self.send_json(200, run_orch(root, home, ["up", p, "--resume"]))
                return self.send_json(200, run_orch(root, home, ["reopen", a], project=p))
            if path == "/api/spawn":
                a, text = data.get("a"), data.get("text")
                if not isinstance(a, str) or not AGENT_RE.match(a) or a == COORD:
                    raise ApiError(400, "nom d'agent invalide ([a-z][a-z0-9_-], 19 caractères max)")
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                    raise ApiError(400, "demande vide ou trop longue")
                return self.send_json(200, run_orch(root, home, ["spawn", a, "-"], stdin=text, project=p))
            if path == "/api/keys":
                a = data.get("a"); agent_dir(home, a)
                keys, text = data.get("keys") or [], data.get("text") or ""
                if not isinstance(keys, list) or len(keys) > 20 or not all(isinstance(k, str) and k in KEYS_OK for k in keys):
                    raise ApiError(400, "touches non autorisées")
                if not isinstance(text, str) or len(text) > 2000 or any(ord(c) < 32 for c in text):
                    raise ApiError(400, "texte invalide")
                if not keys and not text:
                    raise ApiError(400, "rien à envoyer")
                args = ["keys", a] + (["--text", text] if text else []) + keys
                return self.send_json(200, run_orch(root, home, args, timeout=15))
            if path == "/api/up":
                return self.send_json(200, run_orch(root, home, ["up", p]))
            return self.send_json(404, {"error": "introuvable"})
        except ApiError as e:
            return self.send_json(e.status, {"error": e.message})

    # --- API ---

    def api_projects(self):
        live = herdr_live()
        out = []
        for name, root in sorted(registry().items()):
            home = Path(root) / ".agents" / "orch"
            ok = (home / "config.json").is_file() and PROJ_RE.match(name) is not None
            out.append({"name": name, "root": root, "ok": ok,
                        "agents": list_agents(home, name, live) if ok else []})
        return {"projects": out}

    def api_project(self, p):
        root, home = project_home(p)
        cfg = read_json(home / "config.json")
        return {"name": p, "root": str(root), "backend": cfg.get("backend", ""),
                "topics": read(home / "topics.md"), "history": read(home / "history.md"),
                "has_history": (home / "history.md").is_file()}

    def api_agent(self, p, a, since=None):
        root, home = project_home(p)
        d = agent_dir(home, a)
        mtime = dir_mtime(d)
        live = herdr_live().get(f"{p}-{a}")
        meta = read_json(d / "meta.json")
        base = {"name": a, "mtime": mtime, "live": live, "status": meta.get("status", "?")}
        try:
            if since is not None and float(since) >= mtime:
                return {**base, "unchanged": True}
        except ValueError:
            pass
        sessions = []
        if (d / "sessions").is_dir():
            for f in sorted((d / "sessions").glob("*.md")):
                s = parse_session(read(f))
                s["file"] = f.name
                s["imported"] = f.name.endswith("_import.md")
                sessions.append(s)
        meta.pop("pane", None)
        return {**base, "meta": meta, "summary": read(d / "summary.md"),
                "prompt": read(d / "prompt.md"), "sessions": sessions}

    def api_live(self, p, a):
        root, home = project_home(p)
        agent_dir(home, a)
        screen = read_screen(p, a)
        if screen is None:
            return {"ok": False, "screen": "", "message": "onglet fermé"}
        return {"ok": True, "screen": screen}

    def api_activity(self, p, a, sig=None):
        """Activité du tour en cours : transcript structuré (claude), sinon écran de l'onglet."""
        root, home = project_home(p)
        meta = read_json(agent_dir(home, a) / "meta.json")
        if meta.get("backend") == "claude":
            try:
                path = claude_transcript(meta.get("session_id"))
                if path:
                    act = transcript_activity(path)
                    return {"source": "transcript", "sig": sig, "unchanged": True} if sig == act["sig"] else act
            except OSError:
                pass
        return {"source": "screen", "screen": read_screen(p, a) or ""}


def main():
    ap = argparse.ArgumentParser(description="orch view")
    ap.add_argument("--port", type=int, default=7700)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"orch view : http://127.0.0.1:{args.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
