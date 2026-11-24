"""
Atlas Benvenuto: personalizza Atlas per chi lo installa.

Chiede nome, due righe su di sé e gli interessi, poi scrive:
  - claude/CLAUDE.md (dal modello claude/CLAUDE.modello.md)
  - le cartelle del vault, una per interesse
  - memory/profilo.md, memory/registro-decisioni.md, _privato/README.md

Scrive solo dentro --dest (di base la cartella di Atlas). Non tocca ~/.claude,
non crea attività pianificate, non usa la rete.

Uso:
    py scripts/atlas-benvenuto.py --risposte risposte.json [--dest CARTELLA] [--prova]
    py scripts/atlas-benvenuto.py            (fa le domande nel terminale)

risposte.json:
    {"nome": "Anna", "chi_e": "Studio medicina e suono il violino.",
     "interessi": ["medicina", "musica", "ricette"],
     "cartella_file": "D:/Drive/Atlas-file"}      (facoltativa)
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace")

ATLAS = Path(__file__).resolve().parents[1]
MODELLO = ATLAS / "claude" / "CLAUDE.modello.md"
FISSE = ("inbox", "memory", "projects", "_privato", "_atlas")
RISERVATI = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
VIETATI = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class Errore(Exception):
    pass


def testo(valore, campo, massimo, righe=False):
    if not isinstance(valore, str):
        raise Errore(f"'{campo}' deve essere un testo")
    v = valore.strip()
    if not righe:
        v = " ".join(v.split())
    if not v:
        raise Errore(f"'{campo}' è vuoto")
    if len(v) > massimo:
        raise Errore(f"'{campo}' è troppo lungo (massimo {massimo} caratteri)")
    if "{{" in v or "}}" in v:
        raise Errore(f"'{campo}' non può contenere {{{{ o }}}}")
    return v


def cartella(interesse):
    """Nome di cartella valido su Windows, o errore."""
    nome = VIETATI.sub("", interesse).strip(" .").lower()
    nome = re.sub(r"\s+", "-", nome)[:40].strip("-.")
    if not nome or set(nome) <= {"."}:
        raise Errore(f"l'interesse '{interesse}' non dà un nome di cartella valido")
    if nome.split(".")[0] in RISERVATI:
        raise Errore(f"'{interesse}' è un nome riservato da Windows")
    return nome


def pulisci(r):
    if not isinstance(r, dict):
        raise Errore("le risposte devono essere un oggetto JSON")
    nome = testo(r.get("nome", ""), "nome", 60)
    chi_e = testo(r.get("chi_e", ""), "chi_e", 800, righe=True)
    interessi = r.get("interessi", [])
    if isinstance(interessi, str):
        interessi = interessi.split(",")
    if isinstance(interessi, list):
        interessi = [i for i in interessi if not (isinstance(i, str) and not i.strip())]
    if not isinstance(interessi, list) or not interessi:
        raise Errore("'interessi' deve essere una lista con almeno un elemento")
    if len(interessi) > 15:
        raise Errore("al massimo 15 interessi")
    puliti, cartelle = [], []
    for i in interessi:
        t = testo(i, "interessi", 60)
        c = cartella(t)
        if c in FISSE:
            raise Errore(f"'{t}' è già una cartella di Atlas, scegli un altro nome")
        if c in cartelle:
            gia = puliti[cartelle.index(c)]
            if gia.casefold() != t.casefold():
                raise Errore(f"'{gia}' e '{t}' danno la stessa cartella ({c}): accorciali o rendili diversi")
            continue
        puliti.append(t)
        cartelle.append(c)
    file = r.get("cartella_file") or None
    if file is not None:
        file = testo(file, "cartella_file", 260)
        if ".." in Path(file).parts:
            raise Errore("'cartella_file' non può contenere '..'")
        if not Path(file).is_absolute():
            raise Errore("'cartella_file' deve essere un percorso completo")
        # I due punti vanno bene solo dopo la lettera del disco (D:).
        if re.search(r'[<>"|?*`\x00-\x1f]', file) or ":" in file[2:]:
            raise Errore("'cartella_file' contiene caratteri non validi in un percorso")
        file = str(Path(file))
    return {"nome": nome, "chi_e": chi_e, "interessi": puliti, "cartelle": cartelle, "cartella_file": file}


def chiedi():
    print("Benvenuto in Atlas. Tre domande e poi è pronto.\n")
    nome = input("Come ti chiami? ")
    chi_e = input("Dimmi in una o due frasi chi sei e cosa fai: ")
    interessi = input("Di cosa vuoi tenere le note? (separati da virgola, es. lavoro, ricette, viaggi) ")
    file = input("Cartella per PDF e file pesanti, fuori da Atlas (invio per saltare): ").strip()
    return {"nome": nome, "chi_e": chi_e, "interessi": interessi, "cartella_file": file or None}


def compila(modello, d, dest):
    blocco = re.compile(r"<!-- se:file -->\n(.*?)<!-- /se:file -->\n", re.S)
    modello = blocco.sub(lambda m: m.group(1) if d["cartella_file"] else "", modello)
    valori = {
        "NOME": d["nome"],
        "CHI_E": d["chi_e"],
        "INTERESSI": ", ".join(d["interessi"]),
        "CARTELLE_VAULT": ", ".join(f"`{c}`" for c in d["cartelle"]),
        "CARTELLA_FILE": d["cartella_file"] or "",
        "ATLAS": str(dest),
        "ATLAS_POSIX": dest.as_posix(),
    }
    # Una passata sola: un valore che contiene {{X}} non viene risostituito.
    risultato = re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: valori[m.group(1)], modello)
    if re.search(r"\{\{[A-Z_]+\}\}", risultato):
        raise Errore("nel CLAUDE.md è rimasto un segnaposto")
    return risultato


def scrivi(p, contenuto, prova, sovrascrivi=True):
    if p.exists() and not sovrascrivi:
        print(f"  = {p} (c'è già, lasciato com'è)")
        return
    print(f"  + {p}")
    if not prova:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(contenuto, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--risposte", help="file JSON con le risposte")
    ap.add_argument("--dest", default=str(ATLAS), help="cartella di Atlas da personalizzare")
    ap.add_argument("--prova", action="store_true", help="mostra cosa farebbe")
    ap.add_argument("--sovrascrivi", action="store_true", help="riscrive anche profilo e CLAUDE.md esistenti")
    a = ap.parse_args()

    try:
        # utf-8-sig: il Blocco note e PowerShell 5.1 salvano con il BOM.
        grezze = json.loads(Path(a.risposte).read_text(encoding="utf-8-sig")) if a.risposte else chiedi()
        d = pulisci(grezze)
        dest = Path(a.dest).resolve()
        if not dest.is_dir():
            raise Errore(f"la cartella --dest non esiste: {dest}")
        if d["cartella_file"]:
            f = Path(d["cartella_file"]).resolve()
            if f == dest or dest in f.parents:
                raise Errore("'cartella_file' deve stare fuori dalla cartella di Atlas")
        if (dest / "claude" / "CLAUDE.md").exists() and not a.sovrascrivi:
            raise Errore("questo Atlas è già personalizzato (c'è claude/CLAUDE.md). "
                         "Per rifarlo da capo aggiungi --sovrascrivi")
        claude_md = compila(MODELLO.read_text(encoding="utf-8"), d, dest)
    except (EOFError, KeyboardInterrupt):
        sys.exit("\nInterrotto: niente è stato scritto.")
    except UnicodeDecodeError:
        sys.exit("Errore: il file delle risposte non è in UTF-8. Salvalo di nuovo come UTF-8.")
    except json.JSONDecodeError as e:
        sys.exit(f"Errore: il file delle risposte non è un JSON valido (riga {e.lineno}, colonna {e.colno}).")
    except (Errore, OSError) as e:
        sys.exit(f"Errore: {e}")

    vault = dest / "ObsidianVault"
    oggi = date.today().isoformat()
    print(f"Atlas di {d['nome']} in {dest}")
    for c in (*FISSE, *d["cartelle"], "_atlas/hot"):
        print(f"  + {vault / c}/")
        if not a.prova:
            (vault / c).mkdir(parents=True, exist_ok=True)
    scrivi(dest / "claude" / "CLAUDE.md", claude_md, a.prova, a.sovrascrivi)
    # atlas-session.py legge da qui il nome (nei messaggi a Claude) e il vault.
    # Con --sovrascrivi si tengono le voci aggiunte a mano (i progetti collegati).
    try:
        config = json.loads((dest / "atlas-config.json").read_text(encoding="utf-8-sig"))
        config = config if isinstance(config, dict) else {}
    except (OSError, ValueError):
        config = {}
    config["nome"] = d["nome"]
    config.setdefault("progetti_collegati", {})
    config.pop("cartella_file", None)
    if d["cartella_file"]:
        config["cartella_file"] = Path(d["cartella_file"]).as_posix()
    # Se il vault e' quello accanto agli script non serve scriverlo: cosi' la cartella
    # si puo' spostare senza che gli hook scrivano nel percorso vecchio.
    if dest == ATLAS.resolve():
        config.pop("vault_path", None)
    else:
        config["vault_path"] = vault.as_posix()
    scrivi(dest / "atlas-config.json", json.dumps(config, indent=2, ensure_ascii=False) + "\n",
           a.prova, a.sovrascrivi)
    interessi = "\n".join(f"- {i} (`{c}/`)" for i, c in zip(d["interessi"], d["cartelle"]))
    scrivi(vault / "memory" / "profilo.md",
           f"---\naggiornato: {oggi}\n---\n\n# {d['nome']}\n\n{d['chi_e']}\n\n## Interessi\n{interessi}\n",
           a.prova, a.sovrascrivi)
    scrivi(vault / "memory" / "registro-decisioni.md",
           "# Registro delle decisioni\n\nUna riga per decisione: data, argomento, cosa si è deciso e perché.\n",
           a.prova, sovrascrivi=False)
    scrivi(vault / "_atlas" / "hot" / "_global.md",
           f"---\naggiornato: {oggi}\n---\n\n# Hot cache\n\nAtlas appena installato.\n",
           a.prova, sovrascrivi=False)
    scrivi(vault / "_privato" / "README.md",
           "# Privato\n\nCose personali. Non va mai su GitHub.\n", a.prova, sovrascrivi=False)
    print("\nFatto." if not a.prova else "\n(--prova: niente è stato scritto)")


if __name__ == "__main__":
    main()
