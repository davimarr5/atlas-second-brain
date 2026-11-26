"""
ATLAS Pushcheck — il push parte solo verso la repo PRIVATA di chi usa Atlas.

Chi clona la repo pubblica di Atlas ha come `origin` la repo pubblica (o un suo fork,
che su GitHub e' pubblico anche lui): un push da li' metterebbe in pubblico note e
decisioni. La regola, una sola per tutti (hook pre-push, atlas-autocommit, atlas-guard):
  1. atlas-config.json deve avere "repo_privata": true, che si mette solo dopo aver
     collegato origin alla propria repo privata (vedi il README);
  2. la destinazione non deve essere la repo pubblica: ne' un indirizzo del remote
     `upstream` (scaricamento o push) ne' uno di REPO_PUBBLICHE.

Uso:
    py scripts/atlas-pushcheck.py [--repo CARTELLA] [URL ...]
Senza URL controlla gli indirizzi di push di origin. Esce con 0 se il push e' ammesso,
1 se no (e scrive il motivo).
"""
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

for s in (sys.stdout, sys.stderr):
    try:
        s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Gli indirizzi della repo pubblica di Atlas, nella forma di indirizzo(): host/percorso
# (es. "github.com/account/atlas"). Si scrive qui quando la repo e' pubblicata: protegge
# anche chi non ha il remote upstream (un fork, o origin mai rinominato).
REPO_PUBBLICHE: tuple[str, ...] = ("github.com/davimarr5/atlas-second-brain",)
ALIAS_HOST = {"www.github.com": "github.com", "ssh.github.com": "github.com"}
SENZA_FINESTRA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def indirizzo(url: str) -> str:
    """Lo stesso repo scritto in modi diversi da' la stessa stringa "host/percorso":
    git@github.com:a/b.git, https://user:token@www.github.com:443/a/b/ e
    ssh://git@ssh.github.com:443/a/b -> github.com/a/b. Un percorso locale diventa
    il percorso con le barre in avanti, minuscolo."""
    u = url.strip().replace("\\", "/")
    if "://" in u:
        parti = urlsplit(u)
        host, percorso = (parti.hostname or ""), parti.path
    elif len(u) > 1 and u[1] == ":" and u[0].isalpha():    # C:/... (Windows)
        host, percorso = "", u
    elif len(u) > 2 and u[0] == "/" and u[1].isalpha() and u[2] == "/":  # /c/... (Git Bash)
        host, percorso = "", f"{u[1]}:{u[2:]}"
    elif ":" in u.split("/", 1)[0]:                         # git@host:a/b (forma scp)
        host, percorso = u.split(":", 1)
        host = host.rsplit("@", 1)[-1]
    else:
        host, percorso = "", u
    host = ALIAS_HOST.get(host.lower(), host.lower())
    pezzi = [p for p in percorso.lower().split("/") if p]
    if pezzi:
        pezzi[-1] = pezzi[-1].removesuffix(".git")
    return "/".join([host, *pezzi]) if host else "/".join(pezzi)


def git(repo: Path, *args):
    try:
        p = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", creationflags=SENZA_FINESTRA)
    except OSError as e:
        return 1, str(e)
    return p.returncode, p.stdout or ""


def repo_privata(repo: Path) -> bool:
    try:
        cfg = json.loads((repo / "atlas-config.json").read_text(encoding="utf-8-sig"))
        return isinstance(cfg, dict) and cfg.get("repo_privata") is True
    except (OSError, ValueError):
        return False


def indirizzi_remote(repo: Path, nome: str) -> list[str]:
    tutti = []
    for extra in ([], ["--push"]):
        rc, out = git(repo, "remote", "get-url", *extra, "--all", nome)
        if rc == 0:
            tutti += [r.strip() for r in out.splitlines() if r.strip()]
    return tutti


def motivo_per_non_pushare(repo: Path, destinazioni: list[str] | None = None) -> str | None:
    """None se il push e' ammesso, altrimenti il motivo. Senza destinazioni guarda
    gli indirizzi di push di origin (quelli dove git manda davvero)."""
    if not repo_privata(repo):
        return ('push spento: manca "repo_privata": true in atlas-config.json '
                "(collega prima origin a una tua repo PRIVATA, vedi il README)")
    if destinazioni is None:
        rc, out = git(repo, "remote", "get-url", "--push", "--all", "origin")
        destinazioni = [r.strip() for r in out.splitlines() if r.strip()] if rc == 0 else []
        if not destinazioni:
            return "push spento: nessun remote origin"
    upstream = {indirizzo(assoluto(repo, u)) for u in indirizzi_remote(repo, "upstream")}
    # Per REPO_PUBBLICHE conta solo account/repo: con un alias SSH (git@github-lavoro:a/b)
    # l'host cambia ma la repo e' la stessa.
    pubbliche = {account_repo(u) for u in REPO_PUBBLICHE}
    for d in destinazioni:
        dove = indirizzo(assoluto(repo, d))
        if dove in upstream or account_repo(dove) in pubbliche:
            return f"push spento: {d} e' la repo pubblica di Atlas, non la tua repo privata"
    return None


def account_repo(dove: str) -> str:
    """'github.com/a/b' -> 'a/b': le ultime due parti dell'indirizzo normalizzato."""
    return "/".join(dove.split("/")[-2:])


def assoluto(repo: Path, url: str) -> str:
    """Un percorso relativo (../pub.git) si legge dalla cartella di Atlas, come fa git."""
    u = url.strip()
    if "://" in u or ":" in u.replace("\\", "/").split("/", 1)[0] or not u:
        return u                      # URL, forma scp o percorso con lettera di disco
    if u.startswith(("/", "\\")):
        return u
    return str((repo / u).resolve())


def main():
    args = sys.argv[1:]
    repo = Path(__file__).resolve().parents[1]
    if len(args) >= 2 and args[0] == "--repo":
        repo, args = Path(args[1]), args[2:]
    motivo = motivo_per_non_pushare(repo, args or None)
    if motivo:
        print(motivo, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
