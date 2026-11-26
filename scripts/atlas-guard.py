"""
ATLAS Guard — Controllo di sicurezza del repository.

Un programma di sincronizzazione (Syncthing, OneDrive...) puo' riportare la cartella
a una versione vecchia senza che nessuno se ne accorga: si perde lavoro, e un
.gitignore tornato indietro fa pubblicare con `git add -A` le note private.

Controlla cinque cose, tutte in sola lettura:
  1. le esclusioni dei file privati sono ancora attive
  2. niente di sensibile e' tracciato o in stage (e il pre-commit e' attivo)
  3. nessun index.lock orfano che blocchi git in silenzio
  4. nessun file riportato indietro da un sync
  5. il lavoro non e' fermo qui da troppo tempo

Uso:
    python atlas-guard.py [--repo PERCORSO] [--max-giorni N] [--quiet]

Codice di uscita:
    0  tutto a posto
    1  problemi non critici (lavoro non committato, backup vecchio)
    2  PROBLEMA CRITICO (file privati esposti, rollback in corso)
"""

import os
import sys
import json
import argparse
import subprocess
from pathlib import Path
from datetime import datetime, timedelta

# Windows: stdout di default (cp1252) corrompe accenti e simboli.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    import colorama; colorama.init()
    G = "\033[92m"; Y = "\033[93m"; C = "\033[96m"
    DIM = "\033[2m"; RESET = "\033[0m"; BOLD = "\033[1m"; R = "\033[91m"
except ImportError:
    G = Y = C = DIM = RESET = BOLD = R = ""

CONFIG_PATH = Path(__file__).parent.parent / "atlas-config.json"
REPO_DEFAULT = str(Path(__file__).resolve().parents[1])  # la cartella sopra scripts/
# Lanciato da pyw (task "Atlas Autocommit") ogni git aprirebbe una scheda di
# terminale che lampeggia: senza finestra l'output arriva lo stesso dalle pipe.
SENZA_FINESTRA = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Percorsi che non devono MAI finire nel repo. Se uno di questi diventa
# tracciabile, il controllo e' critico: sono note personali e l'indice in
# chiaro che le contiene.
PERCORSI_PRIVATI = [
    "ObsidianVault/_privato/",
    "ObsidianVault/_atlas/privato.db",
    "ObsidianVault/_atlas/index.md",
    "ObsidianVault/_atlas/index.json",
    "ObsidianVault/_atlas/hot/vecchia.txt",
    "ObsidianVault/_atlas/hot/sotto/nota.md",
    ".env",
    "atlas-config.json",
    # Generati per chi installa: nome, descrizione, memoria, copie delle chat.
    "claude/CLAUDE.md",
    "claude/memoria/",
    "ObsidianVault/memory/profilo.md",
    "ObsidianVault/projects/esempio/sessioni/_raw/chat.jsonl",
    "ObsidianVault/inbox/appunto.md",
]

# Oltre questi giorni senza commit il lavoro non e' protetto da un rollback.
MAX_GIORNI_DEFAULT = 3

problemi = []      # (gravita, messaggio) — gravita: "critico" | "avviso"


def segnala(gravita: str, msg: str):
    problemi.append((gravita, msg))


def git(repo: Path, *args, check=False):
    """Esegue git e ritorna (returncode, stdout). Non solleva mai."""
    try:
        p = subprocess.run(
            ["git", "-c", "core.quotepath=false", *args], cwd=repo, capture_output=True, text=True,
            encoding="utf-8", errors="replace", creationflags=SENZA_FINESTRA,
        )
        return p.returncode, (p.stdout or "").strip()
    except FileNotFoundError:
        if check:
            print(f"{R}git non trovato nel PATH.{RESET}")
            sys.exit(2)
        return 1, ""


def repo_da_config() -> str:
    """Il repo e' la cartella che contiene il vault."""
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            if cfg.get("vault_path"):
                return str(Path(cfg["vault_path"]).parent)
        except Exception:
            pass
    return REPO_DEFAULT


def motivo_push(repo: Path) -> str | None:
    """Perche' non si puo' fare push (regola in atlas-pushcheck.py), o None."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "atlas_pushcheck", Path(__file__).with_name("atlas-pushcheck.py"))
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo.motivo_per_non_pushare(repo)
    except Exception as e:
        return f"controllo del push non disponibile ({e})"


def repo_privata(repo: Path) -> bool:
    """True se l'installer ha collegato una repo privata: solo allora la hot cache
    puo' stare in git (come fa il pre-commit)."""
    try:
        cfg = json.loads((repo / "atlas-config.json").read_text(encoding="utf-8-sig"))
        return isinstance(cfg, dict) and cfg.get("repo_privata") is True
    except (OSError, ValueError):
        return False


# ── 1. Le esclusioni dei file privati reggono ancora ──────────────────────────

def check_esclusioni(repo: Path):
    print(f"\n{BOLD}{C}1. Esclusioni dei file privati{RESET}")
    # Senza repo privata collegata anche la hot cache deve restare esclusa.
    elenco = PERCORSI_PRIVATI + ([] if repo_privata(repo) else ["ObsidianVault/_atlas/hot/_global.md"])
    for p in elenco:
        # check-ignore risponde 0 se il percorso e' ignorato. Funziona anche
        # su percorsi inesistenti: e' esattamente cio' che vogliamo sapere,
        # ovvero se il .gitignore li coprirebbe se comparissero.
        rc, _ = git(repo, "check-ignore", "-q", p)
        if rc == 0:
            print(f"  {G}ok{RESET} {p} {DIM}escluso{RESET}")
        else:
            print(f"  {R}!! {p} NON e' escluso dal .gitignore{RESET}")
            segnala("critico",
                    f"{p} non e' piu' escluso: un `git add -A` lo pubblicherebbe")


# ── 2. Niente di sensibile tracciato o in stage ───────────────────────────────

def check_tracciati(repo: Path):
    print(f"\n{BOLD}{C}2. File sensibili nel repository{RESET}")
    rc, tracked = git(repo, "ls-files")
    # Solo aggiunti o cambiati: un file privato tolto con `git rm --cached` e non
    # ancora committato e' la correzione in corso, non un problema.
    rc2, staged = git(repo, "diff", "--cached", "--name-only", "--diff-filter=ACMR")
    _, tolti = git(repo, "diff", "--cached", "--name-only", "--diff-filter=D")
    via = set(tolti.splitlines())
    tutti = [l for l in (tracked + "\n" + staged).splitlines() if l.strip() and l not in via]

    spie = ("_privato/", "privato.db", ".env", "atlas-config.json", "claude/CLAUDE.md",
            "claude/memoria/", "memory/profilo.md", "sessioni/_raw/",
            "ObsidianVault/_atlas/", "ObsidianVault/inbox/")
    def hot(l: str) -> bool:
        return l.startswith("ObsidianVault/_atlas/hot/") and l.endswith(".md") and l.count("/") == 3

    colpevoli = sorted({l for l in tutti if any(s in l for s in spie)
                        and l != "ObsidianVault/inbox/README.md"
                        and not (hot(l) and repo_privata(repo))})

    if colpevoli:
        for c in colpevoli:
            print(f"  {R}!! tracciato o in stage: {c}{RESET}")
        segnala("critico",
                f"{len(colpevoli)} file privati sono dentro il repo: vanno "
                f"rimossi con `git rm --cached` prima di qualsiasi push")
    else:
        print(f"  {G}ok{RESET} {DIM}nessun file privato tracciato o in stage{RESET}")

    _, hooks = git(repo, "config", "--get", "core.hooksPath")
    cartella = Path(hooks.strip()).expanduser() if hooks.strip() else repo / ".git" / "hooks"
    if not cartella.is_absolute():
        cartella = repo / cartella
    for hook in ("pre-commit", "pre-push"):
        if (cartella / hook).is_file():
            print(f"  {G}ok{RESET} {DIM}{hook} attivo{RESET}")
        else:
            print(f"  {Y}! {hook} non attivo: git config core.hooksPath scripts/hooks{RESET}")
            segnala("avviso", f"{hook} non attivo (git config core.hooksPath scripts/hooks)")


# ── 3. index.lock orfano ──────────────────────────────────────────────────────

def check_lock(repo: Path):
    print(f"\n{BOLD}{C}3. Lock di git{RESET}")
    lock = repo / ".git" / "index.lock"
    if not lock.exists():
        print(f"  {G}ok{RESET} {DIM}nessun lock attivo{RESET}")
        return
    eta = datetime.now() - datetime.fromtimestamp(lock.stat().st_mtime)
    ore = eta.total_seconds() / 3600
    if ore < 1:
        print(f"  {DIM}- lock recente ({int(eta.total_seconds()/60)} min): "
              f"probabilmente c'e' un git in corso{RESET}")
    else:
        print(f"  {Y}! index.lock fermo da {int(ore)} ore{RESET}")
        print(f"    {DIM}Blocca ogni comando git in silenzio. "
              f"Se non hai git aperti: elimina .git/index.lock{RESET}")
        segnala("avviso", f"index.lock orfano da {int(ore)} ore")


# ── 4. Rollback da sync ───────────────────────────────────────────────────────

def check_rollback(repo: Path):
    """
    Firma di un rollback: un file tracciato ha contenuto DIVERSO da HEAD ma
    e' stato scritto PRIMA dell'ultimo commit che lo riguarda. Se l'avessi
    modificato tu, la scrittura sarebbe successiva. Se e' anteriore, qualcuno
    ci ha messo sopra una copia vecchia.
    """
    print(f"\n{BOLD}{C}4. File riportati indietro da un sync{RESET}")
    rc, modificati = git(repo, "diff", "--name-only")
    modificati = [l for l in modificati.splitlines() if l.strip()]
    if not modificati:
        print(f"  {G}ok{RESET} {DIM}nessuna modifica locale da controllare{RESET}")
        return

    sospetti = []
    for rel in modificati:
        f = repo / rel
        if not f.exists():
            continue
        rc, data_commit = git(repo, "log", "-1", "--format=%ct", "--", rel)
        if rc != 0 or not data_commit.isdigit():
            continue
        mtime = f.stat().st_mtime
        # Margine di un'ora: gli orologi dei PC non sono allineati al secondo.
        if mtime < int(data_commit) - 3600:
            giorni = (int(data_commit) - mtime) / 86400
            sospetti.append((giorni, rel))

    if sospetti:
        sospetti.sort(reverse=True)
        print(f"  {R}!! {len(sospetti)} file sono piu' VECCHI del commit "
              f"che li ha toccati:{RESET}")
        for giorni, rel in sospetti[:10]:
            print(f"    {DIM}{rel}{RESET} {R}(indietro di {giorni:.0f} giorni){RESET}")
        if len(sospetti) > 10:
            print(f"    {DIM}...e altri {len(sospetti)-10}{RESET}")
        print(f"    {DIM}Quasi certamente un sync ha sovrascritto lavoro piu' "
              f"recente.{RESET}")
        print(f"    {DIM}Confronta con `git diff` e recupera con "
              f"`git checkout HEAD -- <file>`.{RESET}")
        segnala("critico",
                f"{len(sospetti)} file riportati indietro da un sync")
    else:
        print(f"  {G}ok{RESET} {DIM}{len(modificati)} file modificati, "
              f"tutti scritti dopo il loro ultimo commit{RESET}")


# ── 5. Quanto lavoro non e' protetto ──────────────────────────────────────────

def check_scoperto(repo: Path, max_giorni: int):
    print(f"\n{BOLD}{C}5. Lavoro non ancora al sicuro{RESET}")

    rc, sporco = git(repo, "status", "--porcelain")
    n_sporchi = len([l for l in sporco.splitlines() if l.strip()])

    rc, ultimo = git(repo, "log", "-1", "--format=%ct")
    giorni_dal_commit = None
    if rc == 0 and ultimo.isdigit():
        giorni_dal_commit = (datetime.now().timestamp() - int(ultimo)) / 86400

    if n_sporchi == 0:
        print(f"  {G}ok{RESET} {DIM}working tree pulito{RESET}")
    else:
        liv = "avviso" if giorni_dal_commit and giorni_dal_commit > max_giorni else None
        print(f"  {Y}! {n_sporchi} file non committati{RESET}")
        if liv:
            print(f"    {DIM}Ultimo commit {giorni_dal_commit:.0f} giorni fa: "
                  f"finche' resta qui, un sync se lo puo' mangiare.{RESET}")
            segnala("avviso",
                    f"{n_sporchi} file non committati, ultimo commit "
                    f"{giorni_dal_commit:.0f} giorni fa")

    # Commit locali non ancora sul remote
    rc, conteggio = git(repo, "rev-list", "--count", "@{u}..HEAD")
    if rc == 0 and conteggio.isdigit() and int(conteggio) > 0:
        print(f"  {Y}! {conteggio} commit non pushati{RESET}")
        motivo = motivo_push(repo)
        if motivo and ("repo_privata" in motivo or "repo pubblica" in motivo):
            # Senza repo privata (o con origin = la repo pubblica) il push non va fatto.
            print(f"    {DIM}Sono solo su questo PC, ed e' giusto cosi': {motivo}.{RESET}")
        elif motivo:
            print(f"    {Y}Sono solo su questo PC e il push non puo' partire: {motivo}.{RESET}")
        else:
            print(f"    {DIM}Sono solo su questo PC. `git push` per metterli "
                  f"al sicuro.{RESET}")
        segnala("avviso", f"{conteggio} commit non pushati")
    elif rc == 0:
        print(f"  {G}ok{RESET} {DIM}allineato con il remote{RESET}")

    # Backup: il bundle piu' recente in _backups/
    backups = sorted((repo / "_backups").glob("atlas-*.bundle")) \
        if (repo / "_backups").exists() else []
    if not backups:
        print(f"  {Y}! nessun bundle in _backups/{RESET}")
        print(f"    {DIM}Crealo con: git bundle create "
              f"_backups/atlas-AAAA-MM-GG.bundle --all{RESET}")
        segnala("avviso", "nessun backup locale della storia git")
    else:
        ultimo_b = backups[-1]
        eta_b = (datetime.now()
                 - datetime.fromtimestamp(ultimo_b.stat().st_mtime)).days
        if eta_b > 14:
            print(f"  {Y}! backup piu' recente: {ultimo_b.name} "
                  f"({eta_b} giorni fa){RESET}")
            segnala("avviso", f"backup vecchio di {eta_b} giorni")
        else:
            print(f"  {G}ok{RESET} {DIM}backup: {ultimo_b.name} "
                  f"({eta_b} giorni fa){RESET}")

    # Versioning di Syncthing: senza, un file sovrascritto e' perso.
    if (repo / ".stfolder").exists() and not (repo / ".stversions").exists():
        print(f"  {DIM}- Syncthing non ha il versioning attivo: un file "
              f"sovrascritto{RESET}")
        print(f"    {DIM}  non e' recuperabile se non da git. "
              f"Valuta 'Simple File Versioning'.{RESET}")


def main():
    ap = argparse.ArgumentParser(
        description="ATLAS Guard — controllo di sicurezza del repository.")
    ap.add_argument("--repo", default=None,
                    help="percorso del repository (default: dalla config)")
    ap.add_argument("--max-giorni", type=int, default=MAX_GIORNI_DEFAULT,
                    help=f"giorni tollerati senza commit (default: {MAX_GIORNI_DEFAULT})")
    ap.add_argument("--quiet", action="store_true",
                    help="stampa solo i problemi trovati")
    args = ap.parse_args()

    repo = Path(args.repo or repo_da_config()).expanduser().resolve()
    if not (repo / ".git").exists():
        print(f"{R}Non e' un repository git: {repo}{RESET}")
        sys.exit(2)

    git(repo, "--version", check=True)

    if not args.quiet:
        print(f"\n{BOLD}ATLAS Guard{RESET}")
        print(f"{DIM}Repo: {repo}{RESET}")
        print(f"{DIM}Data: {datetime.now():%Y-%m-%d %H:%M}{RESET}")

    check_esclusioni(repo)
    check_tracciati(repo)
    check_lock(repo)
    check_rollback(repo)
    check_scoperto(repo, args.max_giorni)

    critici = [m for g, m in problemi if g == "critico"]
    avvisi = [m for g, m in problemi if g == "avviso"]

    print(f"\n{BOLD}Riepilogo{RESET}")
    if not problemi:
        print(f"  {G}Atlas e' al sicuro: nessun problema.{RESET}")
        sys.exit(0)

    for m in critici:
        print(f"  {R}CRITICO{RESET}  {m}")
    for m in avvisi:
        print(f"  {Y}avviso {RESET}  {m}")

    sys.exit(2 if critici else 1)


if __name__ == "__main__":
    main()
