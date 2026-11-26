"""
ATLAS Autocommit — Salva da solo il lavoro su git e GitHub.

Senza questo script il commit lo farebbe solo Claude a fine sessione: gli
appunti scritti a mano in Obsidian resterebbero fuori da git anche per giorni.

Pensato per girare ogni 30 minuti da un'attivita' pianificata di Windows
(la creera' l'installer; per ora va creata a mano). A ogni giro:
  1. lavora solo sul ramo main
  2. si ferma se git e' a meta' di un merge/rebase o bloccato da un lock
  3. chiede ad atlas-guard.py se e' sicuro: con un problema critico (file
     privati esposti, file riportati indietro da un sync) non committa
  4. committa tutto cio' che il .gitignore ammette (con il pre-commit, se attivo)
  5. fa push su origin main, ma solo verso la repo PRIVATA di chi usa Atlas:
     serve "repo_privata": true in atlas-config.json e origin diverso da
     upstream (la repo pubblica). Se la rete manca, riprova al giro dopo

Il registro sta in _backups/autocommit.log (fuori da git e da Syncthing).

Uso:
    py atlas-autocommit.py [--prova]
"""

import sys
import json
import argparse
import subprocess
from pathlib import Path
from datetime import datetime
from collections import Counter

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

CONFIG_PATH = Path(__file__).parent.parent / "atlas-config.json"
REPO_DEFAULT = str(Path(__file__).resolve().parents[1])  # la cartella sopra scripts/
RAMO = "main"
RIGHE_LOG = 500
OPERAZIONI_IN_CORSO = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
                       "rebase-merge", "rebase-apply", "index.lock")
# Gira sotto pyw, senza console: ogni git ne aprirebbe una nuova, cioe' una
# scheda di Windows Terminal che lampeggia ogni 30 minuti.
SENZA_FINESTRA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def repo_da_config() -> str:
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            if cfg.get("vault_path"):
                return str(Path(cfg["vault_path"]).parent)
        except Exception:
            pass
    return REPO_DEFAULT


def git(repo: Path, *args):
    try:
        p = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=repo,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=SENZA_FINESTRA)
    except OSError as e:  # cartella che non esiste, git mancante
        return 1, str(e)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def scrivi_log(repo: Path, riga: str):
    print(riga)
    log = repo / "_backups" / "autocommit.log"
    try:
        log.parent.mkdir(exist_ok=True)
        righe = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        righe.append(f"{datetime.now():%Y-%m-%d %H:%M} {riga}")
        log.write_text("\n".join(righe[-RIGHE_LOG:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def aree(file: list[str]) -> str:
    """Le cartelle toccate, le piu' frequenti prima: 'lavoro, dnd'."""
    conta = Counter()
    for f in file:
        parti = f.removeprefix("ObsidianVault/").split("/")
        conta[parti[0] if len(parti) > 1 else "radice"] += 1
    return ", ".join(nome for nome, _ in conta.most_common(4))


def repo_privata(repo: Path) -> bool:
    """Come in atlas-guard: la hot cache va in git solo con "repo_privata": true."""
    try:
        cfg = json.loads((repo / "atlas-config.json").read_text(encoding="utf-8-sig"))
        return isinstance(cfg, dict) and cfg.get("repo_privata") is True
    except (OSError, ValueError):
        return False


def motivo_per_fermarsi(repo: Path) -> str | None:
    if not (repo / ".git").exists():
        return f"{repo} non e' un repository git"
    _, ramo = git(repo, "symbolic-ref", "--short", "-q", "HEAD")
    if ramo.strip() != RAMO:
        return f"ramo {ramo.strip()}, non {RAMO}"
    for nome in OPERAZIONI_IN_CORSO:
        if (repo / ".git" / nome).exists():
            return f"git occupato ({nome})"
    guard = subprocess.run([sys.executable, str(repo / "scripts" / "atlas-guard.py"),
                            "--repo", str(repo), "--quiet"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=SENZA_FINESTRA)
    if guard.returncode >= 2:
        return "atlas-guard ha trovato un problema critico: lancia py scripts/atlas-guard.py"
    return None


def indirizzo(url: str) -> str:
    """Lo stesso repo scritto in modi diversi da' la stessa stringa:
    git@github.com:a/b.git, https://github.com/a/b/ e ssh://git@github.com/a/b -> github.com/a/b."""
    u = url.strip().lower().rstrip("/").removesuffix(".git")
    for prefisso in ("https://", "http://", "ssh://", "git://"):
        u = u.removeprefix(prefisso)
    u = u.split("@", 1)[-1]           # toglie utente@ (git@, token@)
    return u.replace(":", "/", 1) if "/" in u.split(":", 1)[-1] else u


def motivo_per_non_pushare(repo: Path) -> str | None:
    """Il push parte solo verso la repo privata di chi usa Atlas, mai verso quella pubblica.

    Chi clona la repo pubblica ha come `origin` la repo pubblica (o un suo fork, che su
    GitHub e' pubblico anche lui): un push da li' metterebbe in pubblico note e decisioni.
    Quindi serve "repo_privata": true in atlas-config.json, che si mette solo dopo aver
    collegato origin alla propria repo privata, e origin non deve coincidere con upstream."""
    if not repo_privata(repo):
        return ('push spento: manca "repo_privata": true in atlas-config.json '
                "(collega prima origin a una tua repo PRIVATA, vedi il README)")
    rc_o, origin = git(repo, "remote", "get-url", "origin")
    if rc_o != 0 or not origin.strip():
        return "push spento: nessun remote origin"
    rc_u, upstream = git(repo, "remote", "get-url", "upstream")
    if rc_u == 0 and upstream.strip() and indirizzo(origin) == indirizzo(upstream):
        return "push spento: origin e upstream sono la stessa repo (quella pubblica)"
    return None


def push(repo: Path):
    motivo = motivo_per_non_pushare(repo)
    if motivo:
        scrivi_log(repo, motivo)
        return
    rc, out = git(repo, "push", "origin", RAMO)
    if rc != 0:
        scrivi_log(repo, f"push non riuscito, riprovo al prossimo giro: {out.strip()[-200:]}")


def main():
    ap = argparse.ArgumentParser(description="Salva da solo il lavoro di Atlas su git")
    ap.add_argument("--prova", action="store_true", help="mostra cosa farebbe, senza committare")
    args = ap.parse_args()

    repo = Path(repo_da_config())
    motivo = motivo_per_fermarsi(repo)
    if motivo:
        scrivi_log(repo, f"fermo: {motivo}")
        return 1 if "critico" in motivo else 0

    _, stato = git(repo, "status", "--porcelain")
    if not stato.strip():
        rc_av, avanti = git(repo, "rev-list", "--count", f"origin/{RAMO}..HEAD")
        if rc_av == 0 and avanti.strip() not in ("", "0"):
            push(repo)  # un push fallito in un giro precedente
        return 0

    if args.prova:
        print(stato)
        return 0

    git(repo, "add", "-A")
    if not repo_privata(repo):
        # Senza il flag la hot cache resta locale: il pre-commit la bloccherebbe e con lei
        # tutto il salvataggio. (Se hot/.gitignore riammette _global.md senza flag, guard e'
        # gia' critico e ci si ferma prima: l'installer scrive origin, poi il flag, poi hot/.gitignore.)
        git(repo, "reset", "-q", "--", "ObsidianVault/_atlas/hot")
    _, in_stage = git(repo, "diff", "--cached", "--name-only")
    file = in_stage.splitlines()
    if not file:
        rc_av, avanti = git(repo, "rev-list", "--count", f"origin/{RAMO}..HEAD")
        if rc_av == 0 and avanti.strip() not in ("", "0"):
            push(repo)  # un push fallito in un giro precedente
        return 0

    messaggio = f"auto: salvataggio automatico, {len(file)} file ({aree(file)})"
    rc, out = git(repo, "commit", "-m", messaggio)
    if rc != 0:
        git(repo, "reset", "-q")  # toglie dallo stage, il lavoro resta com'era
        scrivi_log(repo, f"commit bloccato: {out.strip()[-300:]}")
        return 1

    scrivi_log(repo, messaggio)
    push(repo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
