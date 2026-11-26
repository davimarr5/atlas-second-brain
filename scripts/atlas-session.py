#!/usr/bin/env python3
"""
atlas-session.py — memoria cross-sessione tra Claude Code e il vault Atlas (Obsidian).

Riceve il JSON dell'hook su stdin (cwd, transcript_path, session_id...).
Comandi:
  context  -> stampa {"hookSpecificOutput":{"hookEventName":"SessionStart",
              "additionalContext": <README + note recenti del progetto corrente>}}.
              Hook SessionStart: così tra una chat e l'altra non si perde la memoria.
  archive  -> copia il transcript grezzo in projects/<slug>/sessioni/_raw/ (una copia
              per sessione, aggiornata). Hook SessionEnd: salva "tutto" di ogni sessione.
  new      -> crea una nota di sessione curata (campi in JSON su stdin) e aggiorna
              l'indice nel README. Chiamato da Claude a fine lavoro.
  resolve  -> stampa la cartella Atlas del progetto (creandola se manca).
  check    -> hook Stop: aggiorna la copia del transcript in _raw (come archive); poi, se in questa sessione c'e' stato un commit in un progetto
              collegato (atlas-config.json -> progetti_collegati) e la sua memoria
              in Atlas non e' stata aggiornata dopo, blocca UNA volta e chiede di
              salvarla. Nell'app desktop le sessioni quasi mai finiscono, quindi
              SessionEnd (archive) da solo non basta.

Ogni progetto (cartella con .git/package.json/... ) finisce automaticamente in
Atlas/projects/<slug>/. Atlas e le sue sottocartelle vanno in projects/atlas/.
Override vault per test: variabile d'ambiente ATLAS_VAULT.
"""
import sys, os, json, re, shutil, subprocess, unicodedata
from datetime import datetime

# Windows: i default (cp1252) rompono emoji/accenti. Va riconfigurato ANCHE stdin,
# altrimenti il JSON UTF-8 dei comandi `hot`/`new` letto da stdin si corrompe (mojibake).
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ATLAS_ROOT = os.path.dirname(HERE)
CONFIG_PATH = os.path.join(ATLAS_ROOT, "atlas-config.json")
# Come scrivere i comandi nei messaggi per Claude: la cartella vera, tra virgolette
# (C:/Users/Nome Cognome/... ha gli spazi).
SESSION_CMD = 'py "' + os.path.join(HERE, "atlas-session.py").replace(os.sep, "/") + '"'


def leggi_config():
    """atlas-config.json come dizionario ({} se manca o e' rotto). utf-8-sig: il Blocco
    note e PowerShell 5.1 salvano con il BOM."""
    try:
        with open(CONFIG_PATH, encoding="utf-8-sig") as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def nome_utente():
    """Il nome scritto da atlas-benvenuto.py in atlas-config.json, o 'l'utente'."""
    return str(leggi_config().get("nome") or "").strip() or "l'utente"

PROJECT_MARKERS = (".git", "package.json", "pyproject.toml", "Cargo.toml",
                   "go.mod", "pom.xml", "build.gradle", "app.json", ".hg", ".svn")


def load_vault():
    if os.environ.get("ATLAS_VAULT"):
        return os.path.normpath(os.environ["ATLAS_VAULT"])
    vp = leggi_config().get("vault_path")
    # Un percorso relativo finirebbe nella cartella da cui gira l'hook.
    if isinstance(vp, str) and os.path.isabs(vp):
        return os.path.normpath(vp)
    return os.path.join(ATLAS_ROOT, "ObsidianVault")


VAULT = load_vault()
PROJECTS_DIR = os.path.join(VAULT, "projects")
HOT_DIR = os.path.join(VAULT, "_atlas", "hot")
INDEX_JSON = os.path.join(VAULT, "_atlas", "index.json")
# Registro unico delle decisioni: ogni "deciso"/"decisioni" di hot e new finisce
# qui, cosi' l'AI puo' accorgersi quando una decisione nuova ne contraddice una vecchia.
REGISTRO = os.path.join(VAULT, "memory", "registro-decisioni.md")


def _norm(p):
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def progetti_collegati():
    """{slug: cartella} da atlas-config.json: i progetti fuori da Atlas la cui
    memoria vive in Atlas/projects/<slug>/."""
    pc = leggi_config().get("progetti_collegati")
    if not isinstance(pc, dict):
        return {}
    return {str(s): c for s, c in pc.items() if isinstance(c, str) and c.strip()}


def slug_collegato(cwd):
    """Lo slug del progetto collegato che contiene `cwd`, o None."""
    if not cwd:
        return None
    c = _norm(cwd)
    for slug, cartella in progetti_collegati().items():
        base = _norm(cartella)
        if c == base or c.startswith(base + os.sep):
            return slug
    return None


def dentro_atlas(cwd):
    """True se `cwd` e' Atlas o una sua sottocartella."""
    if not cwd:
        return False
    c, base = _norm(cwd), _norm(ATLAS_ROOT)
    return c == base or c.startswith(base + os.sep)


def read_stdin_json():
    try:
        raw = sys.stdin.read()
        if raw and raw.strip():
            d = json.loads(raw)
            return d if isinstance(d, dict) else {}
    except Exception:
        pass
    return {}


def slugify(name):
    s = unicodedata.normalize("NFKD", name or "")
    s = s.encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "progetto"


def is_project(cwd):
    if not cwd or not os.path.isdir(cwd):
        return False
    norm = os.path.normpath(os.path.abspath(cwd))
    if norm == os.path.normpath(os.path.expanduser("~")):
        return False  # la home non e' un progetto (anche se contiene .claude ecc.)
    if os.path.dirname(norm) == norm:
        return False  # root del drive (C:\)
    if dentro_atlas(cwd):
        return True
    return any(os.path.exists(os.path.join(cwd, m)) for m in PROJECT_MARKERS)


def readme_template(name):
    return f"""---
tags: [progetti, progetti/{slugify(name)}]
---

# {name}

<!-- Descrizione del progetto -->

## Stato attuale
<!-- Aggiorna qui ad ogni sessione -->

## Decisioni architetturali
<!-- Decisioni importanti prese durante lo sviluppo -->

## Roadmap
<!-- Prossimi step -->

## Log sessioni AI
<!-- Una nota per sessione in `sessioni/`. Qui l'indice, piu' recenti in alto. -->
"""


def resolve_project(cwd, create=True):
    name = os.path.basename(os.path.normpath(cwd)) if cwd else "progetto"
    # Dentro Atlas tutto va in projects/atlas, non in projects/<sottocartella>.
    slug = slug_collegato(cwd) or ("atlas" if dentro_atlas(cwd) else slugify(name))
    path = os.path.join(PROJECTS_DIR, slug)
    if create and not os.path.isdir(path):
        os.makedirs(os.path.join(path, "sessioni"), exist_ok=True)
        readme = os.path.join(path, "README.md")
        if not os.path.exists(readme):
            with open(readme, "w", encoding="utf-8") as f:
                f.write(readme_template(name))
    return slug, path


def read_capped(p, cap):
    try:
        with open(p, "r", encoding="utf-8") as f:
            t = f.read()
        return t if len(t) <= cap else t[:cap] + "\n... [troncato]"
    except Exception:
        return ""


def _hot_slug(tag):
    s = (tag or "").lower().replace("/", "--")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "tag"


def _recent_tags(limit_notes=25):
    """Tag delle note modificate di recente, lette da _atlas/index.json."""
    try:
        with open(INDEX_JSON, encoding="utf-8") as f:
            notes = json.load(f).get("notes", [])
    except Exception:
        return []
    notes = sorted(notes, key=lambda n: n.get("modified", ""), reverse=True)[:limit_notes]
    seen, tags = set(), []
    for n in notes:
        for t in n.get("tags", []):
            k = t.lower()
            if k not in seen:
                seen.add(k); tags.append(t)
    return tags


def build_hot_injection(max_tag_caches=2):
    """_global.md + hot cache dei tag toccati di recente (se esistono)."""
    parts = []
    gpath = os.path.join(HOT_DIR, "_global.md")
    if os.path.exists(gpath):
        parts.append(read_capped(gpath, 3000))
    used = 0
    for tag in _recent_tags():
        hp = os.path.join(HOT_DIR, _hot_slug(tag) + ".md")
        if os.path.exists(hp):
            parts.append(read_capped(hp, 2000))
            used += 1
            if used >= max_tag_caches:
                break
    return "\n\n".join(p for p in parts if p).strip()


def cmd_context(data):
    cwd = data.get("cwd") or os.getcwd()
    if not is_project(cwd):
        return
    slug, path = resolve_project(cwd)

    hot = build_hot_injection()
    if slug_collegato(cwd):
        # Progetto collegato: la sua hot cache c'e' SEMPRE, non solo se i suoi
        # tag sono fra quelli toccati di recente nel vault.
        proj_hot = read_capped(os.path.join(HOT_DIR, f"progetti-{slug}.md"), 3000)
        if proj_hot and proj_hot not in hot:
            hot = (hot + "\n\n" + proj_hot).strip()
    parts = []
    if hot:
        # Percorso nuovo: hot cache (corta e mirata) + puntatore all'indice
        parts.append(hot)
        readme = os.path.join(path, "README.md")
        if os.path.exists(readme):
            parts.append("--- Progetto corrente ---")
            parts.append(read_capped(readme, 2000))
        parts.append("_Indice completo del vault: `_atlas/index.md`._")
    else:
        # FALLBACK (nessuna hot cache ancora): comportamento storico
        readme = os.path.join(path, "README.md")
        if os.path.exists(readme):
            parts.append(read_capped(readme, 6000))
        sess_dir = os.path.join(path, "sessioni")
        notes = []
        if os.path.isdir(sess_dir):
            notes = sorted([n for n in os.listdir(sess_dir) if n.endswith(".md")],
                           reverse=True)[:3]
        if notes:
            parts.append("--- Note di sessione recenti ---")
            for n in notes:
                parts.append(read_capped(os.path.join(sess_dir, n), 3000))

    dec = decisioni_recenti()
    if dec:
        parts.append("--- Decisioni recenti (registro completo: memory/registro-decisioni.md) ---\n"
                     f"Se {nome_utente()} sta per decidere il contrario di una di queste, o di una "
                     "piu' vecchia nel registro, faglielo notare con data e motivo.\n" + dec)

    body = "\n\n".join(parts).strip()
    if not body:
        return
    ctx = (f"[ATLAS - Memoria (caricata automaticamente)]\n"
           f"Contesto recente, per non perdere il filo tra una chat e l'altra:\n\n"
           f"{body}\n\n"
           f"[Fine memoria Atlas. La memoria di questo progetto vive in "
           f"{os.path.join(PROJECTS_DIR, slug)} (README, decisioni, da-fare, sessioni), "
           f"non nel repo. A fine lavoro: hot cache con "
           f"`{SESSION_CMD} hot` (scope progetti/{slug}) e nota "
           f"di sessione con `... new`. Se c'e' un commit senza memoria aggiornata, "
           f"l'hook Stop lo ricorda.]")
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                  "additionalContext": ctx[:12000]}}
    # ensure_ascii=True (default) -> output ASCII-safe (\uXXXX), robusto su Windows.
    print(json.dumps(out))


def _copia_trascritto(data):
    """Copia il transcript grezzo in projects/<slug>/sessioni/_raw/ e ne restituisce il
    percorso (None se non c'e' niente da copiare). Una copia per sessione: se c'e' gia'
    un file di questa sessione lo aggiorna, invece di crearne uno nuovo a ogni giro."""
    cwd = data.get("cwd") or os.getcwd()
    tp = data.get("transcript_path")
    if not is_project(cwd) or not tp or not os.path.exists(tp):
        return None
    _, path = resolve_project(cwd)
    raw_dir = os.path.join(path, "sessioni", "_raw")
    os.makedirs(raw_dir, exist_ok=True)
    sid = str(data.get("session_id") or "sessione")[:16]
    gia = sorted(n for n in os.listdir(raw_dir) if n.endswith(f"_{sid}.jsonl"))
    if gia and data.get("session_id"):
        dest = os.path.join(raw_dir, gia[-1])
        if os.path.getsize(dest) == os.path.getsize(tp):
            return dest  # gia' aggiornata: il transcript cresce solo in coda
    else:
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        dest = os.path.join(raw_dir, f"{stamp}_{sid}.jsonl")
    shutil.copyfile(tp, dest)
    return dest


def cmd_archive(data):
    try:
        dest = _copia_trascritto(data)
        if dest:
            print(dest)
    except Exception as e:
        sys.stderr.write(f"atlas archive fallito: {e}\n")


REGISTRO_HEAD = (
    "---\ntags: [meta/memory, decisioni]\n---\n\n# Registro delle decisioni\n\n"
    "> Scritto da `atlas-session.py` (hot/new): una riga per decisione, le piu' recenti in alto.\n"
    "> Prima di una scelta nuova l'AI controlla qui se contraddice una decisione passata.\n"
    "> Le decisioni ragionate a mano restano in `decisions.md` e `projects/<slug>/decisioni.md`.\n\n"
)


def registra_decisioni(scope, items, date=None):
    """Aggiunge le decisioni in cima al registro, saltando quelle gia' presenti."""
    if isinstance(items, str):
        items = [items]
    items = [str(x).strip() for x in (items or []) if str(x).strip()]
    if not items:
        return 0
    date = date or datetime.now().strftime("%Y-%m-%d")
    try:
        with open(REGISTRO, "r", encoding="utf-8") as f:
            txt = f.read()
    except FileNotFoundError:
        txt = REGISTRO_HEAD
    nuove = [f"- **{date}** · {scope} — {x}" for x in items
             if f"{scope} — {x}" not in txt]
    if not nuove:
        return 0
    # le righe nuove vanno subito dopo l'intestazione (prima riga "- **")
    at = txt.find("\n- **")
    at = len(txt) if at < 0 else at + 1
    txt = txt[:at] + "\n".join(nuove) + "\n" + txt[at:]
    os.makedirs(os.path.dirname(REGISTRO), exist_ok=True)
    with open(REGISTRO, "w", encoding="utf-8") as f:
        f.write(txt)
    return len(nuove)


def decisioni_recenti(n=12, cap=2500):
    try:
        with open(REGISTRO, "r", encoding="utf-8") as f:
            righe = [l for l in f.read().splitlines() if l.startswith("- **")]
    except FileNotFoundError:
        return ""
    return "\n".join(righe[:n])[:cap]


def _section(title, items):
    out = [f"## {title}"]
    if isinstance(items, list):
        out += [f"- {x}" for x in items]
    else:
        out += [str(items)]
    out.append("")
    return out


def cmd_new(data):
    cwd = data.get("cwd") or os.getcwd()
    slug, path = resolve_project(cwd)
    date = datetime.now().strftime("%Y-%m-%d")
    title = data.get("title") or "Sessione"
    note_slug = slugify(title)[:40]
    fpath = os.path.join(path, "sessioni", f"{date}-{note_slug}.md")

    def ylist(v):
        return "[" + ", ".join(str(x) for x in v) + "]" if v else "[]"

    lines = [
        "---",
        f"tags: [progetti/{slug}, sessione-ai]",
        f"data: {date}",
        f"tipo: {data.get('tipo', 'feature')}",
        f"stato: {data.get('stato', 'completato')}",
        f"deploy: {data.get('deploy', 'nessuno')}",
        f"commit: {ylist(data.get('commit'))}",
        f"file: {ylist(data.get('file'))}",
        "---",
        "",
        f"# {date} - {title}",
        "",
    ]
    if data.get("tldr"):
        lines += [f"> {data['tldr']}", ""]
    if data.get("sommario"):
        lines += _section("Sommario", data["sommario"])
    if data.get("fatto"):
        lines += _section("Fatto", data["fatto"])
    if data.get("decisioni"):
        lines += _section("Decisioni", data["decisioni"])
    if data.get("da_testare"):
        lines += ["## Da testare"] + [f"- [ ] {x}" for x in data["da_testare"]] + [""]
    if data.get("prossimo"):
        lines += _section("Prossimo step", data["prossimo"])
    lines += ["---", f"Collegamenti: [[projects/{slug}/README|{slug}]]"]

    os.makedirs(os.path.dirname(fpath), exist_ok=True)
    with open(fpath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    _update_index(path, date, title, note_slug, data)
    registra_decisioni(f"progetti/{slug}", data.get("decisioni"), date)
    print(fpath)


def _update_index(path, date, title, note_slug, data):
    readme = os.path.join(path, "README.md")
    extra = " . ".join([x for x in [data.get("tipo", ""), data.get("deploy", "")] if x])
    line = f"- [[{date}-{note_slug}|{date} - {title}]]" + (f" - {extra}" if extra else "")
    try:
        with open(readme, "r", encoding="utf-8") as f:
            txt = f.read()
    except Exception:
        txt = readme_template(os.path.basename(path))
    marker = "## Log sessioni AI"
    if marker in txt:
        after = txt.index("\n", txt.index(marker)) + 1
        m = re.match(r"<!--.*?-->\n", txt[after:], re.S)
        at = after + (m.end() if m else 0)
        while at < len(txt) and txt[at] == "\n":
            at += 1
        txt = txt[:at] + line + "\n" + txt[at:]
    else:
        txt = txt.rstrip() + f"\n\n{marker}\n\n{line}\n"
    with open(readme, "w", encoding="utf-8") as f:
        f.write(txt)


def cmd_hot(data):
    """Scrive/aggiorna una hot cache. data JSON: {scope, focus, deciso:[], aperto:[], testo}."""
    scope = (data.get("scope") or "global").strip()
    for k in ("deciso", "aperto"):
        v = data.get(k)
        if not isinstance(v, list):
            v = [v] if v else []  # None, "", False, 0: niente
        data[k] = [str(x).strip() for x in v if str(x).strip()]
    if not any(str(data.get(k) or "").strip() for k in ("focus", "testo")) and \
            not (data["deciso"] or data["aperto"]):
        # Il 12/10 una chiamata senza contenuto ha svuotato _global.md: meglio
        # fallire forte che cancellare la memoria in silenzio.
        sys.stderr.write("atlas hot: nessun contenuto (focus/testo/deciso/aperto), non scrivo.\n")
        sys.exit(1)
    slug = "_global" if scope.lower() in ("global", "_global", "globale") else _hot_slug(scope)
    os.makedirs(HOT_DIR, exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = ["---", "tags: [meta/hot]", f"scope: {scope}", f"aggiornato: {now}",
             "---", "", f"# Hot cache — {scope}", ""]
    if data.get("focus"):
        lines += [str(data["focus"]).strip(), ""]
    if data.get("testo"):
        lines += [str(data["testo"]).strip(), ""]
    if data.get("deciso"):
        lines += ["**Deciso di recente:**"] + [f"- {x}" for x in data["deciso"]] + [""]
    if data.get("aperto"):
        lines += ["**Aperto / prossimo:**"] + [f"- {x}" for x in data["aperto"]] + [""]
    fpath = os.path.join(HOT_DIR, slug + ".md")
    with open(fpath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    registra_decisioni(scope, data.get("deciso"))
    print(fpath)


def _session_start_ts(transcript_path):
    """Epoch del primo timestamp nel transcript (approssima l'inizio sessione)."""
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    ts = json.loads(line).get("timestamp")
                except Exception:
                    continue
                if ts:
                    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except Exception:
        pass
    return None


def _ultimo_commit(cartella):
    """Epoch dell'ultimo commit del repo, o None."""
    try:
        r = subprocess.run(["git", "-C", cartella, "log", "-1", "--format=%ct"],
                           capture_output=True, text=True, timeout=5)
        return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
    except Exception:
        return None


def _ultima_memoria(slug):
    """Epoch dell'ultima scrittura sulla memoria del progetto in Atlas: hot cache
    e note del progetto (sessioni comprese), esclusi i transcript grezzi."""
    ultimi = []
    hp = os.path.join(HOT_DIR, f"progetti-{slug}.md")
    if os.path.exists(hp):
        ultimi.append(os.path.getmtime(hp))
    for root, dirs, files in os.walk(os.path.join(PROJECTS_DIR, slug)):
        dirs[:] = [d for d in dirs if d != "_raw" and not d.startswith(".")]
        for n in files:
            if n.endswith(".md"):
                try:
                    ultimi.append(os.path.getmtime(os.path.join(root, n)))
                except OSError:
                    pass
    return max(ultimi) if ultimi else 0


def cmd_check(data):
    """Hook Stop. Blocca una volta sola (stop_hook_active) se un progetto collegato ha
    un commit in questa sessione piu' recente della sua memoria in Atlas; poi aggiorna
    la copia del transcript in _raw."""
    # La memoria si misura PRIMA di copiare il transcript: la copia crea il README di un
    # progetto nuovo, che altrimenti conterebbe come "memoria aggiornata".
    mancanti = []
    inizio = _session_start_ts(data.get("transcript_path") or "")
    if inizio is not None and not data.get("stop_hook_active"):
        for slug, cartella in progetti_collegati().items():
            c = _ultimo_commit(cartella)
            if c and c >= inizio and _ultima_memoria(slug) < c:
                mancanti.append((slug, cartella))
    try:
        _copia_trascritto(data)  # niente su stdout: il "block" sotto deve restare JSON valido
    except Exception as e:
        sys.stderr.write(f"atlas check: copia del transcript fallita ({e}).\n")
    if not mancanti:
        return
    elenco = ", ".join(f"{s} ({c})" for s, c in mancanti)
    motivo = (f"Atlas: ci sono commit in questa sessione su {elenco} ma la memoria in "
              f"Atlas non e' aggiornata. Prima di chiudere aggiorna la hot cache "
              f"({SESSION_CMD} hot, JSON su stdin: scope "
              f"progetti/<slug>, focus, deciso, aperto), se serve README / da-fare / "
              f"decisioni in projects/<slug>/, e una nota di sessione (... new --cwd "
              f"<cartella del progetto>). Memoria automatica: niente anteprima. "
              f"Poi commit di Atlas; il push solo se origin e' la tua repo privata "
              f"(\"repo_privata\": true in atlas-config.json).")
    print(json.dumps({"decision": "block", "reason": motivo}))


def cmd_resolve(data):
    _, path = resolve_project(data.get("cwd") or os.getcwd())
    print(path)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "context"
    data = read_stdin_json()
    if "--cwd" in sys.argv:
        data["cwd"] = sys.argv[sys.argv.index("--cwd") + 1]
    # Liste passate come stringa: senza questo ogni lettera diventa una voce
    # (hot cache del 30/10 rovinata cosi').
    for k in ("deciso", "aperto", "fatto", "decisioni", "da_testare", "commit", "file"):
        if isinstance(data.get(k), str):
            data[k] = [data[k]]
    handlers = {"context": cmd_context, "archive": cmd_archive,
                "new": cmd_new, "hot": cmd_hot,
                "resolve": cmd_resolve, "check": cmd_check}
    fn = handlers.get(cmd)
    if not fn:
        sys.stderr.write(f"comando sconosciuto: {cmd}\n")
        sys.exit(1)
    fn(data)


if __name__ == "__main__":
    main()
