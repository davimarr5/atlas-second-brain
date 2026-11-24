"""
ATLAS Setup Claude — prepara Claude Code sul PC che ha Atlas.

Cosa fa (idempotente, si può rilanciare):
  1. ~/.claude/CLAUDE.md  -> una riga che importa <Atlas>/claude/CLAUDE.md
                             (il vecchio file, se diverso, va in CLAUDE.md.bak-<data>)
  2. ~/.claude/settings.json:
       - autoMemoryDirectory = <Atlas>/claude/memoria  (memoria unica, uguale ovunque)
       - hook di Atlas: SessionStart context, SessionEnd archive, Stop check
         (solo questi: gli altri hook del PC restano com'erano)
     prima di toccarlo fa una copia settings.json.bak-<data>

Uso:
    py scripts/atlas-setup-claude.py            applica
    py scripts/atlas-setup-claude.py --prova    mostra cosa farebbe, non scrive

Atlas puo' stare in qualsiasi cartella: i percorsi si ricavano da dove sta questo script.
Per provarlo senza toccare il vero ~/.claude: variabile CLAUDE_CONFIG_DIR, la stessa
che usa Claude Code per spostare la sua cartella.
"""
import json
import os
import shutil
import sys
from datetime import date
from pathlib import Path

for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8")

ATLAS = Path(__file__).resolve().parents[1]
ATLAS_POSIX = ATLAS.as_posix()
CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
OGGI = date.today().strftime("%Y%m%d")

HOOK_ATLAS = {
    "SessionStart": {"command": f'py "{ATLAS_POSIX}/scripts/atlas-session.py" context',
                     "timeout": 20, "statusMessage": "Atlas: carico la memoria del progetto…"},
    "SessionEnd": {"command": f'py "{ATLAS_POSIX}/scripts/atlas-session.py" archive',
                   "timeout": 20, "statusMessage": "Atlas: archivio la sessione…"},
    "Stop": {"command": f'py "{ATLAS_POSIX}/scripts/atlas-session.py" check', "timeout": 20},
}

CLAUDE_MD = f"""# Memoria: Atlas

Le istruzioni globali vivono in Atlas, così sono uguali su ogni PC che ha Atlas:

@{ATLAS_POSIX}/claude/CLAUDE.md

Se la riga sopra non viene caricata, leggi tu `{ATLAS}\\claude\\CLAUDE.md` prima di
fare qualsiasi cosa. La memoria automatica di Claude Code sta in
`{ATLAS}\\claude\\memoria\\` (`autoMemoryDirectory` in `~/.claude/settings.json`).
Si prepara con `py "{ATLAS_POSIX}/scripts/atlas-setup-claude.py"`.
"""


def backup(p: Path, prova: bool):
    if p.exists() and not prova:
        dest = p.with_name(f"{p.name}.bak-{OGGI}")
        if not dest.exists():
            shutil.copy2(p, dest)
            print(f"  copia di sicurezza: {dest}")


def ha_hook(gruppi: list, script_cmd: str) -> bool:
    chiave = script_cmd.split('"')[-1].strip()  # es. "context"
    for g in gruppi:
        for h in g.get("hooks", []):
            c = h.get("command", "")
            if c.strip() == script_cmd.strip():
                return True
            if "atlas-session.py" in c and c.strip().endswith(chiave):
                return True
    return False


def main():
    prova = "--prova" in sys.argv
    print(f"Atlas: {ATLAS}")
    if not (ATLAS / "claude" / "CLAUDE.md").exists():
        print("  manca claude/CLAUDE.md: lancia prima scripts/atlas-benvenuto.py.")
        sys.exit(1)
    CLAUDE_DIR.mkdir(exist_ok=True)

    # 1) CLAUDE.md globale
    md = CLAUDE_DIR / "CLAUDE.md"
    attuale = md.read_text(encoding="utf-8") if md.exists() else ""
    if attuale == CLAUDE_MD:
        print("CLAUDE.md: già a posto")
    else:
        backup(md, prova)
        if not prova:
            md.write_text(CLAUDE_MD, encoding="utf-8")
        print("CLAUDE.md: ora importa Atlas")

    # 2) settings.json
    sp = CLAUDE_DIR / "settings.json"
    try:
        cfg = json.loads(sp.read_text(encoding="utf-8-sig")) if sp.exists() else {}
    except ValueError as e:
        sys.exit(f"settings.json non e' un JSON valido ({e}): sistemalo e rilancia.")
    if not isinstance(cfg, dict):
        sys.exit("settings.json non contiene un oggetto JSON: sistemalo e rilancia.")
    cambiato = []
    mem = f"{ATLAS_POSIX}/claude/memoria"
    if cfg.get("autoMemoryDirectory") != mem:
        cfg["autoMemoryDirectory"] = mem
        cambiato.append(f"autoMemoryDirectory = {mem}")
    hooks = cfg.setdefault("hooks", {})
    for evento, h in HOOK_ATLAS.items():
        gruppi = hooks.setdefault(evento, [])
        if not ha_hook(gruppi, h["command"]):
            gruppi.append({"hooks": [{"type": "command", **h}]})
            cambiato.append(f"hook {evento}: {h['command']}")
    if not cambiato:
        print("settings.json: già a posto")
    else:
        backup(sp, prova)
        if not prova:
            sp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for c in cambiato:
            print(f"settings.json: {c}")

    if prova:
        print("\n(--prova: niente è stato scritto)")
    else:
        print("\nFatto. Riavvia Claude Code (o apri una nuova sessione) per caricarlo.")
    if shutil.which("py") is None:
        print("ATTENZIONE: 'py' non è nel PATH: gli hook di Atlas non partiranno. Installa Python da python.org.")


if __name__ == "__main__":
    main()
