"""
ATLAS Index — Catalogo di tutte le note del vault.
Genera due file in _atlas/:
  - index.md   : catalogo leggibile (titolo, tag, data), raggruppato per area.
                 Utile per navigare. Come _atlas/ (tranne la hot cache), resta fuori da git.
  - index.json : stessi dati in forma machine-readable, base per BM25/retrieval.
                 Cache rigenerabile (git-ignored).

PRIVACY: salta le cartelle che iniziano con "_" o "." → _privato/, _atlas,
_backups, _raw, .obsidian... non entrano nell'indice (niente titoli intimi su git).

Uso: python atlas-index.py [--vault PERCORSO]
"""

import os
import re
import sys
import json
import argparse
from pathlib import Path
from datetime import datetime

# Windows: stdout di default (cp1252) non gestisce emoji/accenti del vault.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    import colorama; colorama.init()
    G = "\033[92m"; Y = "\033[93m"; C = "\033[96m"; DIM = "\033[2m"; RESET = "\033[0m"; BOLD = "\033[1m"; R = "\033[91m"
except ImportError:
    G = Y = C = DIM = RESET = BOLD = R = ""

CONFIG_PATH = Path(__file__).parent.parent / "atlas-config.json"

INDEX_MD = "_atlas/index.md"
INDEX_JSON = "_atlas/index.json"

# Allegati: esistono sul disco ma non sono note, quindi non entrano nel grafo.
ASSET_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp",
    ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".one",
    ".mp3", ".wav", ".m4a", ".ogg", ".mp4", ".webm", ".mov",
    ".zip", ".7z", ".rar", ".db", ".apk", ".exe",
}

# Blocchi di codice: fence ```...``` (o ~~~) e inline `...`.
CODE_FENCE_RE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
CODE_INLINE_RE = re.compile(r"`[^`\n]*`")


def strip_code(text: str) -> str:
    """Svuota i blocchi di codice preservando le righe, così gli offset non slittano."""
    text = CODE_FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    return CODE_INLINE_RE.sub("", text)


def carica_config() -> dict:
    default = {
        "vault_path": str(Path(__file__).resolve().parents[1] / "ObsidianVault"),
        "ignore_folders": ["_atlas", ".obsidian", ".git", "node_modules", ".venv"],
    }
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(cfg, dict):
                return {**default, **{k: v for k, v in cfg.items() if v}}
        except Exception:
            pass
    return default


def _skip_dir(name: str, ignore_folders: list) -> bool:
    # Salta cartelle di sistema/generate/private: quelle con _ o . iniziale
    # (copre _privato, _atlas, _backups, _raw, _elaborati, .obsidian, .git...).
    return name.startswith((".", "_")) or name.lower() in {f.lower() for f in ignore_folders}


def parse_note(fp: Path, vault: Path) -> dict:
    text = fp.read_text(encoding="utf-8", errors="replace")
    tags = []
    body = text

    # Frontmatter YAML iniziale
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.DOTALL)
    if m:
        fm, body = m.group(1), text[m.end():]
        # (.*) e non (.+): la forma a lista ha "tags:" con valore sulle righe DOPO,
        # quindi la riga "tags:" e' vuota dopo i due punti (bug storico: le note
        # del Web Clipper con tags:\n  - clippings restavano invisibili).
        # [ \t]* e NON \s*: \s* attraverserebbe il newline e catturerebbe la prima
        # riga della lista come valore inline. Qui lo spazio resta sulla stessa riga.
        tm = re.search(r"^tags:[ \t]*(.*)$", fm, re.MULTILINE)
        if tm:
            inline = tm.group(1).strip()
            if inline.startswith("["):  # forma inline: tags: [a, b/c]
                tags += [t.strip() for t in inline.strip("[]").split(",") if t.strip()]
            elif inline:  # forma scalare rara: tags: qualcosa
                tags.append(inline.strip("\"'"))
            else:  # forma a lista: tags:\n  - a\n  - b
                started = False
                for line in fm[tm.end():].splitlines():
                    lm = re.match(r"^[ \t]*-[ \t]*(.+)$", line)
                    if lm:
                        tags.append(lm.group(1).strip().strip("\"'"))
                        started = True
                    elif not started and not line.strip():
                        continue  # righe vuote tra "tags:" e il primo elemento
                    else:
                        break  # nuova chiave YAML: fine della lista tags

    # #tag inline nel corpo (esclude gli heading "# " grazie all'assenza di spazio)
    tags += re.findall(r"(?<!\w)#([a-zA-Z0-9_][a-zA-Z0-9_/\-]*)", body)

    # Wikilink uscenti: [[Target]], [[Target|alias]], embed ![[Target]], con
    # eventuali ancore #heading / ^blocco. Si salva il TARGET grezzo (come scritto):
    # la risoluzione e la rilevazione dei link morti spettano ad atlas-doctor.
    #
    # Due esclusioni, entrambe nate da falsi positivi reali del doctor:
    #  - il codice (fence ``` e inline `...`): una nota che DESCRIVE la sintassi
    #    dei wikilink, es. "ogni `[[X]]` che non risolve", non sta linkando [[X]].
    #  - gli embed di allegati (![[logo.png]]): l'indice cataloga solo .md, quindi
    #    un'immagine che esiste sul disco risulterebbe sempre "link morto".
    links, seen_l = [], set()
    for lm in re.finditer(r"!?\[\[([^\]]+)\]\]", strip_code(body)):
        tgt = lm.group(1).split("|")[0].split("#")[0].split("^")[0].strip()
        if Path(tgt).suffix.lower() in ASSET_EXT:
            continue
        k = tgt.lower()
        if tgt and k not in seen_l:
            seen_l.add(k); links.append(tgt)

    # Titolo: primo heading '# ' del corpo, altrimenti nome file
    hm = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
    title = hm.group(1).strip() if hm else fp.stem

    # dedup preservando l'ordine
    seen, uniq = set(), []
    for t in tags:
        k = t.lower()
        if k not in seen:
            seen.add(k); uniq.append(t)

    rel = fp.relative_to(vault).as_posix()
    return {
        "path": rel,
        "title": title,
        "tags": uniq,
        "area": rel.split("/")[0] if "/" in rel else "(radice)",
        "modified": datetime.fromtimestamp(fp.stat().st_mtime).strftime("%Y-%m-%d"),
        "size": fp.stat().st_size,
        "links": links,
    }


def scan_vault(vault: Path, ignore_folders: list) -> list:
    notes = []
    for root, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if not _skip_dir(d, ignore_folders)]
        for f in files:
            if f.endswith(".md"):
                try:
                    notes.append(parse_note(Path(root) / f, vault))
                except Exception:
                    pass
    notes.sort(key=lambda n: (n["area"].lower(), n["path"].lower()))
    return notes


def build_index_md(notes: list) -> str:
    areas = sorted({n["area"] for n in notes}, key=str.lower)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    out = [
        "---", "tags: [meta/index]", "---", "",
        "# ATLAS — Indice del vault",
        f"_Generato da `atlas-index.py` il {now}. {len(notes)} note in {len(areas)} aree._",
        "_Non modificare a mano: rigeneralo. Il cassetto privato non e' indicizzato._", "",
    ]
    for area in areas:
        gruppo = [n for n in notes if n["area"] == area]
        out.append(f"## {area}  ({len(gruppo)})")
        for n in gruppo:
            link = n["path"][:-3] if n["path"].endswith(".md") else n["path"]
            tagstr = " ".join(f"#{t}" for t in n["tags"][:5])
            riga = f"- [[{link}|{n['title']}]]"
            if tagstr:
                riga += f" · {tagstr}"
            riga += f" · {n['modified']}"
            out.append(riga)
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="ATLAS Index — catalogo del vault")
    ap.add_argument("--vault", "-v", help="Percorso vault Obsidian")
    args = ap.parse_args()

    cfg = carica_config()
    vault = Path(args.vault) if args.vault else Path(cfg["vault_path"])
    if not vault.exists():
        print(f"{R}Vault non trovato: {vault}{RESET}"); sys.exit(1)
    ignore_folders = cfg.get("ignore_folders", [])

    print(f"\n{BOLD}{C}ATLAS Index{RESET}\n{'-'*40}\n  Vault: {vault}")
    notes = scan_vault(vault, ignore_folders)
    print(f"  Note trovate: {G}{len(notes)}{RESET}")

    (vault / INDEX_MD).parent.mkdir(parents=True, exist_ok=True)
    (vault / INDEX_MD).write_text(build_index_md(notes), encoding="utf-8")
    (vault / INDEX_JSON).write_text(
        json.dumps({"generated": datetime.now().isoformat(timespec="seconds"), "notes": notes},
                   ensure_ascii=False, indent=1),
        encoding="utf-8")

    aree = sorted({n["area"] for n in notes})
    print(f"  Aree: {DIM}{', '.join(aree)}{RESET}")
    print(f"  {G}OK{RESET} -> {INDEX_MD}  +  {INDEX_JSON}\n")


if __name__ == "__main__":
    main()
