#!/usr/bin/env python3
"""orch view : interface web locale pour lire et répondre aux agents orch.

Python 3 stdlib uniquement. Écoute sur 127.0.0.1 seulement.
Toutes les actions passent par la CLI orch (liste d'arguments, jamais de shell).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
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
ARTIFACT_PATH_RE = re.compile(r"^/(?:[\w-]+/)*artifact/[\w-]+/?$")


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# --- dictée ---------------------------------------------------------------------
# La dictée est celle de Claude Code (/voice) dans l'onglet Herdr de l'agent : on y simule la barre
# d'espace maintenue (mode « hold », détecté par la répétition rapide de la touche), on lit le texte
# qui s'écrit dans son prompt, puis on l'en retire pour le rendre à l'interface.

DICT = {}                 # (projet, agent) -> session de dictée en cours
DICT_LOCK = threading.Lock()
DICT_MAX = 180            # secondes : durée maximale d'une dictée
DICT_BEAT = 4             # secondes sans nouvelles de la page avant d'arrêter
DICT_WARMUP = 3           # secondes laissées à Claude Code pour afficher « listening… »
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
DIM_RE = re.compile(r"\x1b\[2m.*?\x1b\[0m")   # texte d'invite quand le prompt est vide


def herdr_json(*args, timeout=5):
    try:
        r = subprocess.run(["herdr", *args], capture_output=True, text=True, timeout=timeout)
        return json.loads(r.stdout).get("result", {}) if r.returncode == 0 else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def pane_keys(pane, *keys):
    try:
        subprocess.run(["herdr", "pane", "send-keys", pane, *keys], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def pane_prompt(pane):
    """(texte du prompt de Claude Code, à l'écoute ?) lus sur l'écran de l'onglet."""
    try:
        r = subprocess.run(["herdr", "pane", "read", pane, "--source", "visible", "--format", "ansi"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None, False
    if r.returncode != 0:
        return None, False
    lines = [ANSI_RE.sub("", DIM_RE.sub("", l)).rstrip() for l in r.stdout.replace("\r", "").split("\n")]
    rules = [i for i, l in enumerate(lines) if l.startswith("────")]
    if len(rules) < 2:
        return None, False
    top, bottom = rules[-2], rules[-1]
    box = lines[top + 1:bottom]
    if not box or not box[0].startswith("❯"):
        return None, False
    parts = [box[0][1:].lstrip("\u00a0 ")] + [l.strip() for l in box[1:]]
    text = " ".join(x for x in parts if x)
    listening = any("listening…" in l or "keep holding" in l for l in lines[max(0, top - 3):top])
    return text, listening


def dict_delta(sess, cur):
    pre = sess["pre"]
    if cur is None:
        return ""
    return cur[len(pre):] if cur.startswith(pre) else cur


def dict_hold(sess):
    """Barre d'espace « maintenue » : une frappe toutes les 30 ms tant que la dictée dure."""
    t0 = time.time()
    while not sess["stop"].is_set():
        now = time.time()
        if now - t0 > DICT_MAX or now - sess["beat"] > DICT_BEAT:
            break
        pane_keys(sess["pane"], "space")
        sess["sent"] += 1
        time.sleep(0.03)
    sess["released"] = time.time()


def dict_start(p, a):
    key = (p, a)
    with DICT_LOCK:
        if key in DICT:
            DICT[key]["beat"] = time.time()
            return {"ok": True, "on": True}
        info = herdr_json("agent", "get", f"{p}-{a}").get("agent") or {}
        pane = info.get("pane_id")
        if not pane:
            raise ApiError(409, f"l'onglet de « {a} » est fermé : la dictée passe par son Claude Code")
        if info.get("agent") != "claude":
            raise ApiError(409, "la dictée /voice n'existe que pour les agents Claude Code")
        if info.get("agent_status") == "blocked":
            raise ApiError(409, "l'agent attend une réponse (encadré rouge) : dictée impossible pour l'instant")
        pre, _ = pane_prompt(pane)
        if pre is None:
            raise ApiError(409, "prompt de Claude Code introuvable sur l'écran de l'onglet")
        sess = {"pane": pane, "pre": pre, "stop": threading.Event(), "sent": 0, "heard": False,
                "start": time.time(), "beat": time.time(), "released": None}
        sess["thread"] = threading.Thread(target=dict_hold, args=(sess,), daemon=True)
        DICT[key] = sess
        sess["thread"].start()
    return {"ok": True, "on": True}


def dict_finish(p, a, keep=True):
    """Relâche la touche, attend le texte final, le retire du prompt de l'onglet et le renvoie."""
    with DICT_LOCK:
        sess = DICT.pop((p, a), None)
    if not sess:
        return {"ok": True, "on": False, "text": ""}
    sess["stop"].set()
    sess["thread"].join(timeout=5)
    last, text, end = None, None, time.time() + 8
    while time.time() < end:      # le texte grisé devient définitif peu après le relâchement
        time.sleep(0.25)
        cur, listening = pane_prompt(sess["pane"])
        if cur is not None and not listening and cur == last:
            text = cur
            break
        last = cur
    delta = dict_delta(sess, text if text is not None else last)
    n = len(delta)
    while n > 0:                  # on rend le prompt de l'onglet tel qu'il était
        pane_keys(sess["pane"], *(["backspace"] * min(n, 200)))
        n -= 200
    return {"ok": True, "on": False, "text": delta.strip() if keep else ""}


def dict_state(p, a):
    sess = DICT.get((p, a))
    if not sess:
        return {"on": False}
    sess["beat"] = time.time()
    if sess["released"]:          # arrêt de sécurité (durée maximale, page fermée)
        return dict(dict_finish(p, a), stopped="durée maximale atteinte")
    cur, listening = pane_prompt(sess["pane"])
    sess["heard"] = sess["heard"] or listening
    if not sess["heard"] and time.time() - sess["start"] > DICT_WARMUP:
        dict_finish(p, a, keep=False)
        raise ApiError(409, "la dictée de Claude Code n'a pas démarré dans l'onglet (vérifie /voice, mode hold)")
    return {"on": True, "listening": listening, "text": dict_delta(sess, cur).strip()}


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
        "summary": m.get("summary", ""),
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


PASTE_OPEN_RE = re.compile(r'^<pasted_content id="([\w-]+)">$')
PASTE_CLOSE_RE = re.compile(r'^</pasted_content id="([\w-]+)">$')


def strip_paste_tags(text):
    """Retire les balises dont Claude Code entoure un texte reçu comme collage (tout envoi d'orch).

    Seules partent une ligne ouvrante et la ligne fermante de même identifiant, chacune seule sur
    sa ligne et hors bloc de code : une balise citée dans une phrase, indentée ou sans sa paire reste.
    Affichage seulement, le fichier de session garde le texte reçu par l'agent.
    """
    if "<pasted_content id=" not in text:
        return text
    lines = text.split("\n")
    opened, drop, fence = {}, set(), False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fence = not fence
        if fence:
            continue
        m = PASTE_OPEN_RE.match(line)
        if m:
            opened.setdefault(m.group(1), []).append(i)
            continue
        m = PASTE_CLOSE_RE.match(line)
        if m and opened.get(m.group(1)):
            drop.update((opened[m.group(1)].pop(), i))
    return "\n".join(l for i, l in enumerate(lines) if i not in drop).strip("\n")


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
        if e["role"] == "user":
            e["text"] = strip_paste_tags(e["text"])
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


# --- ligne d'état : contexte et git -----------------------------------------------------
# Contexte (backend claude seulement) : usage de la dernière réponse du fil principal dans le
# transcript. Comme la statusline de Claude Code, le contexte courant est la somme
# input_tokens + cache_creation_input_tokens + cache_read_input_tokens (sans les tokens de sortie).
# Le transcript ne donne pas la taille de fenêtre : elle se déduit du modèle (1M natif pour Fable,
# Sonnet 5+, Haiku 5.5 et Opus 4.7+, 200k sinon), sauf CLAUDE_CODE_DISABLE_1M_CONTEXT.
# Git : lu à chaque demande dans le répertoire courant réel de la session (champ cwd du
# transcript, sinon celui du meta.json), car un agent peut changer de branche ou de worktree.

CTX_CACHE = {}  # chemin du transcript -> (signature, contexte, cwd)
GIT_CACHE = {}  # cwd -> (instant, état)
GIT_TTL = 2.0
CWD_RE = re.compile(rb'"cwd":"((?:[^"\\]|\\.)*)"')


def context_window(model):
    """Taille de fenêtre du modèle, ou None s'il est inconnu (pas de chiffre inventé)."""
    m = re.match(r"^claude-(fable|mythos|opus|sonnet|haiku)-(\d+)(?:-(\d{1,2}))?(?:-|$)", model or "")
    if not m:
        return None
    if os.environ.get("CLAUDE_CODE_DISABLE_1M_CONTEXT") or "[1m]" in model:
        return 1_000_000 if "[1m]" in model else 200_000
    fam, ver = m.group(1), (int(m.group(2)), int(m.group(3) or 0))
    big = {"fable": (0, 0), "mythos": (0, 0), "sonnet": (5, 0), "haiku": (5, 5), "opus": (4, 7)}[fam]
    return 1_000_000 if ver >= big else 200_000


def transcript_context(path):
    """(contexte, cwd courant) lus par la fin du transcript ; contexte None s'il n'y a pas encore d'usage."""
    st = path.stat()
    sig = f"{st.st_size}:{st.st_mtime_ns}"
    hit = CTX_CACHE.get(str(path))
    if hit and hit[0] == sig:
        return hit[1], hit[2]
    ctx, cwd, model, n = None, None, "", ACT_TAIL
    while True:
        start = max(0, st.st_size - n)
        with open(path, "rb") as f:
            f.seek(start)
            lines = f.read(st.st_size - start).split(b"\n")
        if start > 0:
            lines = lines[1:]
        for raw in reversed(lines):
            if cwd is None and b'"cwd":"' in raw and b'"isSidechain":true' not in raw:
                m = CWD_RE.search(raw[-4000:]) or CWD_RE.search(raw)
                if m:
                    try:
                        cwd = json.loads(b'"' + m.group(1) + b'"')
                    except ValueError:
                        pass
            if ctx is not None:
                if cwd is not None:
                    break
                continue
            boundary = b'"compact_boundary"' in raw
            if not boundary and not (b'"type":"assistant"' in raw and b'"usage"' in raw):
                continue
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(o, dict) or o.get("isSidechain"):
                continue
            if o.get("type") == "system" and o.get("subtype") == "compact_boundary":
                post = (o.get("compactMetadata") or {}).get("postTokens")
                if isinstance(post, int):
                    ctx = {"tokens": post, "compacted": True}
                continue
            msg = o.get("message") or {}
            u = msg.get("usage")
            if o.get("type") != "assistant" or not isinstance(u, dict) or msg.get("model") == "<synthetic>":
                continue
            model = model or str(msg.get("model") or "")
            ctx = {"tokens": sum(int(u.get(k) or 0) for k in
                                 ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))}
        if (ctx is not None and cwd is not None) or start == 0 or n >= ACT_TAIL_MAX:
            break
        n *= 4
    if ctx is not None:
        if not model:  # après un compactage : le modèle est celui de la dernière réponse d'avant
            for raw in reversed(lines):
                m = re.search(rb'"model":"(claude-[\w.\[\]-]+)"', raw) if b'"type":"assistant"' in raw else None
                if m:
                    model = m.group(1).decode()
                    break
        ctx["model"] = model
        ctx["window"] = context_window(model)
        if ctx["window"] and ctx["tokens"] > ctx["window"]:
            ctx["window"] = 1_000_000 if ctx["tokens"] <= 1_000_000 else None
    CTX_CACHE[str(path)] = (sig, ctx, cwd)
    return ctx, cwd


def git_out(cwd, *args):
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=3,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def git_state(cwd):
    """Où travaille l'agent : branche du dépôt principal, worktree lié, HEAD détachée ou hors git."""
    now = time.monotonic()
    hit = GIT_CACHE.get(cwd)
    if hit and now - hit[0] < GIT_TTL:
        return hit[1]
    out = {"kind": "none", "cwd": cwd}
    if not os.path.isdir(cwd):
        out["kind"] = "missing"
    else:
        dirs = git_out(cwd, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir", "--show-toplevel")
        if dirs and len(dirs.split("\n")) == 3:
            git_dir, common, top = dirs.split("\n")
            branch = git_out(cwd, "symbolic-ref", "--short", "-q", "HEAD")  # marche aussi sans commit
            sha = git_out(cwd, "rev-parse", "--short", "HEAD") or ""
            # Dépôt principal : le dossier parent du .git commun (pour un dépôt nu, le dépôt lui-même).
            repo = common[:-5] if common.endswith("/.git") else common
            out = {"kind": "branch" if branch else "detached", "cwd": cwd, "branch": branch or "", "sha": sha,
                   "repo": os.path.basename(repo), "root": top}
            if os.path.realpath(git_dir) != os.path.realpath(common):
                out["worktree"] = os.path.basename(top)
                out["main"] = repo
    if len(GIT_CACHE) > 200:
        GIT_CACHE.clear()
    GIT_CACHE[cwd] = (now, out)
    return out


# --- commandes slash ------------------------------------------------------------------
# Liste proposée par l'autocomplétion de la zone de réponse. Backend claude seulement : la liste vient
# de Claude Code lui-même, lancé dans le répertoire de l'agent (« claude -p /context » : aucun tour de
# modèle, et son message system/init porte slash_commands, les skills et les plugins de ce répertoire).
# S'y ajoutent les commandes intégrées réservées au terminal, que -p ne liste pas (claude-commands.tsv,
# relevé de la documentation). Les autres backends n'ont pas de liste fiable : pas de menu.

CMD_TTL = 300             # secondes de validité d'une liste, par répertoire
CMD_CACHE = {}            # cwd -> (heure, réponse)
CMD_LOCK = threading.Lock()
CMD_HIDDEN = {"heapdump", "workflow-launch-exec", "extra-usage", "design-consent", "design-revoke"}


def claude_static_commands():
    """{nom: (marques, arguments, description, alias)} depuis claude-commands.tsv."""
    out = {}
    for line in read(HERE / "claude-commands.tsv").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        f = (line.split("\t") + ["", "", "", ""])[:5]
        out[f[0]] = (f[1].replace("-", ""), f[2], f[3], [a for a in f[4].split(",") if a])
    return out


def claude_init(cwd):
    """Message system/init d'une session Claude Code sans tour de modèle dans cwd, ou None."""
    exe = shutil.which("claude")
    if not exe:
        return None
    env = {k: v for k, v in os.environ.items() if k not in ("ORCH_AGENT", "ORCH_HOME")}  # hors journal orch
    try:
        r = subprocess.run([exe, "-p", "/context", "--output-format", "stream-json", "--verbose",
                            "--no-session-persistence"], capture_output=True, text=True, timeout=45,
                           cwd=cwd, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in r.stdout.splitlines():
        if '"subtype":"init"' in line:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("type") == "system" and isinstance(o.get("slash_commands"), list):
                return o
    return None


def frontmatter(path):
    """(description, argument-hint) d'un SKILL.md ou d'un fichier de commande ; description à défaut : première ligne."""
    text = read(path)
    if not text:
        return None
    fm, body = {}, text
    if text.startswith("---"):
        head, sep, rest = text[3:].partition("\n---")
        if sep:
            body, key = rest, None
            for l in head.splitlines():
                m = re.match(r"^([A-Za-z_-]+):\s*(.*)$", l)
                if m:
                    key, val = m.group(1), m.group(2).strip()
                    fm[key] = "" if val in ("|", ">", "|-", ">-") else val.strip("\"'")
                elif key and l.startswith((" ", "\t")):
                    fm[key] = (fm[key] + " " + l.strip()).strip()
    desc = fm.get("description") or next((l.strip().lstrip("# ") for l in body.splitlines() if l.strip() and l.strip() != "---"), "")
    return desc, fm.get("argument-hint", "")


def command_file(name, cwd, plugins):
    """Fichier qui définit une commande ou un skill personnalisé (projet, utilisateur, plugin), s'il existe."""
    home = Path.home() / ".claude"
    if ":" in name:
        plug, _, rest = name.partition(":")
        base = plugins.get(plug)
        cands = [base / "skills" / rest / "SKILL.md", base / "commands" / (rest.replace(":", "/") + ".md")] if base else []
        sub = name.replace(":", "/") + ".md"                      # sous-dossier de commands/ : a:b -> a/b.md
        cands += [Path(cwd) / ".claude" / "commands" / sub, home / "commands" / sub]
        cands += list((home / "skills" / "synced").glob(f"*/{rest}/SKILL.md"))
    else:
        cands = [Path(cwd) / ".claude" / "skills" / name / "SKILL.md", home / "skills" / name / "SKILL.md",
                 Path(cwd) / ".claude" / "commands" / f"{name}.md", home / "commands" / f"{name}.md"]
    return next((c for c in cands if c.is_file()), None)


def claude_commands(cwd):
    static = claude_static_commands()
    init = claude_init(cwd)
    listed = [n for n in (init or {}).get("slash_commands", []) if isinstance(n, str)]
    term = set((init or {}).get("terminal_slash_commands") or [])
    plugins = {}
    for pl in (init or {}).get("plugins") or []:
        if isinstance(pl, dict) and isinstance(pl.get("path"), str) and os.path.isabs(pl["path"]):
            plugins[pl.get("name")] = Path(pl["path"])
    names = list(dict.fromkeys(listed + [n for n, v in static.items() if "b" in v[0]]))
    out = []
    for n in names:
        if n.startswith("_") or n in CMD_HIDDEN or not re.match(r"^[\w:.-]+$", n):
            continue
        flags, hint, desc, aliases = static.get(n, ("", "", "", []))
        kind = "builtin" if "b" in flags else "skill"
        if n not in static:
            f = command_file(n, cwd, plugins)
            if f:
                desc, hint = frontmatter(f) or ("", "")
        desc = " ".join(desc.split())
        if len(desc) > 140:
            desc = desc[:139].rstrip() + "…"
        out.append({"name": n, "desc": desc, "hint": hint[:60], "kind": kind, "aliases": aliases,
                    "term": "t" in flags or n in term, "ends": "x" in flags})
    out.sort(key=lambda c: c["name"])
    # partial : Claude Code n'a pas répondu, seules les commandes intégrées sont connues.
    return {"supported": True, "partial": init is None, "cwd": cwd, "commands": out}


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


def open_artifact(url):
    """Ouvre un lien d'artefact Claude comme le ferait une autre application.

    Le navigateur le reçoit comme lien externe : il peut alors le ranger où l'humain l'a
    décidé (fenêtre à part, Little Zen via Space Routing...), ce qu'un clic dans la page
    ne permet pas. Seuls les liens d'artefact claude.ai sont acceptés.
    """
    if not isinstance(url, str) or len(url) > 500:
        raise ApiError(400, "lien invalide")
    try:
        u = urlparse(url)
        ok = (u.scheme == "https" and u.netloc == "claude.ai" and not u.params
              and ARTIFACT_PATH_RE.match(u.path) is not None)
    except ValueError:
        ok = False
    if not ok or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ApiError(400, "seuls les liens d'artefact claude.ai s'ouvrent ainsi")
    opener = shutil.which("xdg-open") or shutil.which("open")
    if not opener:
        return {"ok": False, "message": "xdg-open introuvable"}
    try:
        r = subprocess.run([opener, url], capture_output=True, text=True, timeout=15,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "message": str(e)}
    return {"ok": r.returncode == 0, "message": (r.stdout + r.stderr).strip()}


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
            if u.path == "/api/dictate":
                _, home = project_home(q.get("p")); agent_dir(home, q.get("a"))
                return self.send_json(200, dict_state(q.get("p"), q.get("a")))
            if u.path == "/api/statline":
                return self.send_json(200, self.api_statline(q.get("p"), q.get("a")))
            if u.path == "/api/commands":
                return self.send_json(200, self.api_commands(q.get("p"), q.get("a")))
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
            if path == "/api/open":
                return self.send_json(200, open_artifact(data.get("url")))
            p = data.get("p")
            root, home = project_home(p)
            if path == "/api/send":
                a, text = data.get("a"), data.get("text")
                agent_dir(home, a)
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                    raise ApiError(400, "message vide ou trop long")
                return self.send_json(200, run_orch(root, home, ["send", a, "-"], stdin=text, project=p))
            if path == "/api/dictate":
                a, action = data.get("a"), data.get("action")
                agent_dir(home, a)
                if action == "start":
                    return self.send_json(200, dict_start(p, a))
                if action in ("stop", "cancel"):
                    return self.send_json(200, dict_finish(p, a, keep=action == "stop"))
                raise ApiError(400, "action invalide")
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
                # Titre (4 mots max) et résumé : validés par orch, qui refuse sans rien créer.
                opts = []
                for k in ("title", "summary"):
                    v = data.get(k) or ""
                    if not isinstance(v, str) or len(v) > 1000:
                        raise ApiError(400, f"{k} invalide")
                    if v.strip():
                        opts += [f"--{k}", v.strip()]
                return self.send_json(200, run_orch(root, home, ["spawn", a, *opts, "-"], stdin=text, project=p))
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

    def api_statline(self, p, a):
        """Ligne d'état : tokens du contexte (claude seulement, sinon null) et état git du cwd réel."""
        root, home = project_home(p)
        meta = read_json(agent_dir(home, a) / "meta.json")
        ctx, cwd = None, None
        if meta.get("backend") == "claude":
            try:
                path = claude_transcript(meta.get("session_id"))
                if path:
                    ctx, cwd = transcript_context(path)
            except OSError:
                pass
        if not isinstance(cwd, str) or not os.path.isabs(cwd):
            cwd = meta.get("cwd") if isinstance(meta.get("cwd"), str) and meta.get("cwd") else str(root)
        return {"ctx": ctx, "git": git_state(cwd)}

    def api_commands(self, p, a):
        """Commandes slash de l'agent, pour l'autocomplétion (backend claude ; sinon supported: false)."""
        root, home = project_home(p)
        meta = read_json(agent_dir(home, a) / "meta.json")
        if meta.get("backend") != "claude":
            return {"supported": False, "commands": []}
        cwd = meta.get("cwd") if isinstance(meta.get("cwd"), str) and os.path.isdir(meta.get("cwd") or "") else str(root)
        with CMD_LOCK:                       # une seule session Claude Code à la fois
            hit = CMD_CACHE.get(cwd)
            if not hit or time.time() - hit[0] > CMD_TTL:
                res = claude_commands(cwd)
                hit = (time.time() if not res["partial"] else time.time() - CMD_TTL + 30, res)
                CMD_CACHE[cwd] = hit
        return hit[1]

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


def reload_on_change():
    """Relance le serveur quand server.py change : sinon la page (relue à chaque requête) parle à un vieux serveur."""
    me = Path(__file__).resolve()
    seen = me.stat().st_mtime
    while True:
        time.sleep(2)
        try:
            m = me.stat().st_mtime
            if m == seen:
                continue
            seen = m
            compile(me.read_text(), str(me), "exec")  # un fichier en cours d'édition ne remplace pas le serveur
        except (OSError, SyntaxError, ValueError):
            continue
        print("orch view : server.py a changé, relance", flush=True)
        os.execv(sys.executable, [sys.executable, str(me), *sys.argv[1:]])


def main():
    ap = argparse.ArgumentParser(description="orch view")
    ap.add_argument("--port", type=int, default=7700)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"orch view : http://127.0.0.1:{args.port}", flush=True)
    threading.Thread(target=reload_on_change, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
