"""
ATLAS Doctor — Check-up di salute del vault.
Controlla date scadute ancora aperte e la qualita' dei collegamenti tra le note. NON modifica nulla: legge e produce un report.

Uso:
    python atlas-doctor.py [--vault PERCORSO] [--report]

Opzioni:
    --vault    percorso del vault Obsidian. Se omesso si legge `vault_path`
               da atlas-config.json (come fa atlas-index.py); la cartella
               corrente è solo l'ultimo ripiego.
    --report   salva anche un report in _atlas/DOCTOR_REPORT.md

Codice di uscita: 0 se tutto ok, 1 se ci sono problemi (utile per automazioni).
"""

import re
import sys
import json
import argparse
from pathlib import Path
from datetime import datetime
from collections import defaultdict, Counter

# Windows: stdout di default (cp1252) corrompe emoji/accenti del vault.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    import colorama; colorama.init()
    G = "\033[92m"; Y = "\033[93m"; B = "\033[94m"; C = "\033[96m"
    DIM = "\033[2m"; RESET = "\033[0m"; BOLD = "\033[1m"; R = "\033[91m"
except ImportError:
    G = Y = B = C = DIM = RESET = BOLD = R = ""

# ── Configurazione ────────────────────────────────────────────────────────────

# Percorso del vault: stessa fonte di verità di atlas-index.py.
CONFIG_PATH = Path(__file__).parent.parent / "atlas-config.json"
VAULT_DEFAULT = str(Path(__file__).resolve().parents[1] / "ObsidianVault")

# Un vault vero contiene almeno una di queste. Se non c'è nulla, il percorso
# è sbagliato: meglio fermarsi che produrre un check-up falsamente tranquillo
# (puntando alla radice di Atlas invece che al vault il check-up esce quasi vuoto).
VAULT_MARKERS = ("_atlas", "memory", "projects")


def vault_da_config() -> str:
    """Legge vault_path da atlas-config.json; se manca, usa il default."""
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            if cfg.get("vault_path"):
                return cfg["vault_path"]
        except Exception:
            pass
    return VAULT_DEFAULT


def sembra_un_vault(vault: Path) -> bool:
    return any((vault / m).exists() for m in VAULT_MARKERS)

# Qualità dei collegamenti (sezione 5-7)
INDEX_JSON = "_atlas/index.json"
STALE_NOTE_DAYS = 365  # nota "stantia" oltre un anno — MA solo se la data è attendibile
FM_DATE_RE = re.compile(
    r"^(?:aggiornato|updated|data|date):\s*(\d{4})-(\d{1,2})-(\d{1,2})",
    re.MULTILINE | re.IGNORECASE)
# stem troppo comuni/ambigui: non generano suggerimenti di collegamento
GENERIC_STEMS = {
    "readme", "index", "note", "appunti", "home", "moc", "argomenti",
    "profilo", "roadmap", "template", "untitled",
}

PLACEHOLDERS = [
    "da verificare", "da compilare", "da recuperare", "da definire",
    "da aggiungere", "tbd", "todo", "<!--",
]

DATE_PATTERNS = [
    re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b"),   # DD/MM/YYYY o DD-MM-YYYY
    re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"),          # YYYY-MM-DD
]

# righe con data passata segnalate solo se "vive" (scadenza aperta)
LIVE_KEYWORDS = ["check-in", "scadenz", "deadline", "esame", "consegna", "prossim"]
DONE_MARKERS = ["✅", "superat", "fatto", "[x]", "~~", "chiuso", "annullat"]

SEP_ROW = re.compile(r"^\|[\s:\-|]+\|$")

report_lines = []  # accumulo per --report


def strip_ansi(s: str) -> str:
    return re.sub(r"\033\[[0-9;]*m", "", s)


def out(line: str = "", plain=None):
    """Stampa a schermo (con colori) e accumula versione pulita per il report."""
    print(line)
    report_lines.append(plain if plain is not None else strip_ansi(line))


# ── Parsing date ──────────────────────────────────────────────────────────────

def parse_dates(text: str):
    found = []
    for m in DATE_PATTERNS[0].finditer(text):
        d, mo, y = map(int, m.groups())
        try:
            found.append(datetime(y, mo, d))
        except ValueError:
            pass
    for m in DATE_PATTERNS[1].finditer(text):
        y, mo, d = map(int, m.groups())
        try:
            found.append(datetime(y, mo, d))
        except ValueError:
            pass
    return found


def count_empty_value_cells(text: str) -> int:
    """Conta le righe-tabella il cui valore (ultima cella) è vuoto o '~'.
    Lavora riga per riga per non sforare tra righe diverse."""
    empty = 0
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|") or not s.endswith("|"):
            continue
        if SEP_ROW.match(s):          # salta i separatori |---|---|
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if cells[-1] in ("", "~"):    # valore mancante
            empty += 1
    return empty


def frontmatter_stato(text: str) -> str:
    m = re.search(r"stato:\s*(.+)", text)
    return m.group(1).strip() if m else "?"


# ── Controlli ─────────────────────────────────────────────────────────────────

def check_past_dates(vault: Path, issues: list):
    out(f"\n{BOLD}{C}1. Date scadute ancora aperte{RESET}")
    now = datetime.now()
    targets = ["memory/open-loops.md", "memory/projects.md"]
    found_any = False
    for name in targets:
        p = vault / name
        if not p.exists():
            continue
        for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            low = ln.lower()
            if not any(k in low for k in LIVE_KEYWORDS):
                continue
            if any(dm in low for dm in DONE_MARKERS):
                continue
            past = [d for d in parse_dates(ln) if d < now]
            if past:
                found_any = True
                snippet = ln.strip()[:90]
                out(f"  {Y}! {name}: {snippet}{RESET}", f"  [!] {name}: {snippet}")
                issues.append(f"data scaduta in {name}")
    if not found_any:
        out(f"  {G}ok nessuna scadenza passata rimasta aperta{RESET}",
            "  [OK] nessuna scadenza passata aperta")


# ── Qualità dei collegamenti (grafo del vault) ─────────────────────────────────
# Legge _atlas/index.json (che ora include i wikilink uscenti di ogni nota).
# La cartella privata e le cartelle "_"/"." non sono nell'indice: privacy garantita a monte.

def load_index_notes(vault: Path):
    p = vault / INDEX_JSON
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("notes", [])
    except Exception:
        return None


def _norm(s: str) -> str:
    return s.strip().lower()


def build_resolver(notes: list) -> dict:
    """Chiave→[path] per risoluzione stile Obsidian: titolo, stem, path con/senza .md."""
    res = defaultdict(list)
    for n in notes:
        path = n["path"]
        keys = {_norm(Path(path).stem), _norm(path), _norm(n.get("title", ""))}
        if path.endswith(".md"):
            keys.add(_norm(path[:-3]))
        for k in keys:
            if k:
                res[k].append(path)
    return res


def resolve_link(tgt: str, res: dict):
    for key in (_norm(tgt), _norm(Path(tgt).stem)):
        if key in res:
            return res[key][0]
    return None


def build_graph(notes: list):
    """Ritorna (resolver, outdeg, indeg, dead_links) risolvendo i link dell'indice."""
    res = build_resolver(notes)
    outdeg, indeg = defaultdict(set), defaultdict(set)
    dead = []
    for n in notes:
        for tg in n.get("links", []):
            r = resolve_link(tg, res)
            if r is None:
                dead.append((n["path"], tg))
            else:
                outdeg[n["path"]].add(r)
                indeg[r].add(n["path"])
    return res, outdeg, indeg, dead


def check_link_quality(vault: Path, issues: list, notes: list):
    out(f"\n{BOLD}{C}2. Qualità dei collegamenti{RESET}")
    _, outdeg, indeg, dead = build_graph(notes)

    # Link morti — errori precisi
    if dead:
        out(f"  {Y}! {len(dead)} link morti (puntano a note inesistenti):{RESET}",
            f"  [!] {len(dead)} link morti:")
        for src, tg in dead:
            out(f"    {DIM}{src}{RESET} -> {R}[[{tg}]]{RESET}", f"      {src} -> [[{tg}]]")
            issues.append(f"link morto in {src} -> {tg}")
    else:
        out(f"  {G}ok nessun link morto{RESET}", "  [OK] nessun link morto")

    # Orfane — conteggio + per area (lista completa solo nel report, sarebbe rumore)
    orphans = [n["path"] for n in notes
               if not outdeg.get(n["path"]) and not indeg.get(n["path"])]
    tot = len(notes)
    if orphans:
        by_area = Counter(p.split("/")[0] if "/" in p else "(radice)" for p in orphans)
        ripart = ", ".join(f"{a}: {c}" for a, c in by_area.most_common())
        out(f"  {DIM}- {len(orphans)}/{tot} note orfane (nessun link entrante né uscente){RESET}",
            f"  [-] {len(orphans)}/{tot} note orfane")
        out(f"    {DIM}per area -> {ripart}{RESET}", f"      per area -> {ripart}")
        # lista completa solo nel report (non a schermo)
        report_lines.append("      note orfane (elenco completo):")
        for p in sorted(orphans):
            report_lines.append(f"        - {p}")
    else:
        out(f"  {G}ok nessuna nota orfana{RESET}", "  [OK] nessuna nota orfana")


def note_real_date(vault: Path, n: dict):
    """(data, da_frontmatter). Preferisce la data del frontmatter; ripiega su mtime.
    Il mtime su questo PC riflette la copia dei file, non la scrittura: inaffidabile."""
    try:
        head = (vault / n["path"]).read_text(encoding="utf-8", errors="ignore")[:500]
    except Exception:
        head = ""
    m = FM_DATE_RE.search(head)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))), True
        except ValueError:
            pass
    try:
        return datetime.strptime(n["modified"], "%Y-%m-%d"), False
    except Exception:
        return None, False


def check_stale_notes(vault: Path, issues: list, notes: list):
    out(f"\n{BOLD}{C}3. Note stantie{RESET}")
    now = datetime.now()
    fm_stale, have_fm = [], 0
    for n in notes:
        d, is_fm = note_real_date(vault, n)
        if d is None:
            continue
        if is_fm:
            have_fm += 1
        if (now - d).days > STALE_NOTE_DAYS and is_fm:
            fm_stale.append((n["path"], (now - d).days))

    if fm_stale:
        out(f"  {Y}! {len(fm_stale)} note non aggiornate da oltre {STALE_NOTE_DAYS} giorni "
            f"(data frontmatter):{RESET}", f"  [!] {len(fm_stale)} note stantie:")
        for p, age in sorted(fm_stale, key=lambda x: -x[1]):
            out(f"    {DIM}{p}{RESET} ({age} gg)", f"      {p} ({age} gg)")
            issues.append(f"nota stantia: {p}")
    else:
        out(f"  {G}ok nessuna nota stantia con data attendibile{RESET}",
            "  [OK] nessuna nota stantia con data attendibile")
    out(f"  {DIM}({have_fm}/{len(notes)} note hanno una data nel frontmatter; per le altre "
        f"il mtime non è attendibile su questo PC e viene ignorato){RESET}",
        f"  ({have_fm}/{len(notes)} con data frontmatter; mtime ignorato perché inaffidabile)")


def check_missing_links(vault: Path, notes: list):
    """Opt-in (--suggest): titolo di B citato nel corpo di A ma non linkato.
    Filtri forti: scarta stem generici, ambigui (>1 nota), o troppo corti."""
    out(f"\n{BOLD}{C}4. Collegamenti mancanti (suggerimenti){RESET}")
    res, outdeg, _, _ = build_graph(notes)

    stem_count = Counter(_norm(Path(n["path"]).stem) for n in notes)
    candidates = {}  # stem_originale -> path
    for n in notes:
        stem = Path(n["path"]).stem
        ns = _norm(stem)
        if len(stem) <= 4 or stem.isdigit() or ns in GENERIC_STEMS:
            continue
        if stem_count[ns] > 1:  # ambiguo: più note con lo stesso nome
            continue
        candidates[stem] = n["path"]

    patterns = {stem: re.compile(rf"(?<!\w){re.escape(stem)}(?!\w)", re.IGNORECASE)
                for stem in candidates}

    suggestions = defaultdict(list)  # src -> [stem...]
    for n in notes:
        src = n["path"]
        try:
            text = (vault / src).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        clean = re.sub(r"!?\[\[[^\]]+\]\]", " ", text)   # via i wikilink esistenti
        clean = re.sub(r"`[^`]+`", " ", clean)            # via il codice inline
        for stem, tpath in candidates.items():
            if tpath == src or tpath in outdeg.get(src, ()):
                continue
            if patterns[stem].search(clean):
                suggestions[src].append(stem)

    if not suggestions:
        out(f"  {G}ok nessun collegamento mancante evidente{RESET}",
            "  [OK] nessun collegamento mancante evidente")
        return
    tot = sum(len(v) for v in suggestions.values())
    out(f"  {DIM}{tot} possibili collegamenti in {len(suggestions)} note "
        f"(suggerimenti, non errori):{RESET}", f"  {tot} possibili collegamenti:")
    for src in sorted(suggestions):
        tgs = ", ".join(f"[[{s}]]" for s in sorted(set(suggestions[src]))[:6])
        out(f"    {DIM}{src}{RESET} -> {tgs}", f"      {src} -> {tgs}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description="Check-up di salute del vault ATLAS.")
    ap.add_argument("--vault", default=None,
                    help="percorso del vault Obsidian "
                         "(default: vault_path in atlas-config.json)")
    ap.add_argument("--report", action="store_true", help="salva _atlas/DOCTOR_REPORT.md")
    ap.add_argument("--suggest", action="store_true",
                    help="mostra anche i suggerimenti di collegamenti mancanti (rumorosi)")
    args = ap.parse_args()

    vault = Path(args.vault or vault_da_config()).expanduser().resolve()
    if not vault.exists():
        print(f"{R}Vault non trovato: {vault}{RESET}")
        sys.exit(2)

    # Ripiego: se il percorso da config non è un vault ma lo è la cartella
    # corrente, usa quella (utile quando si lancia da dentro il vault).
    if not sembra_un_vault(vault):
        cwd = Path.cwd().resolve()
        if sembra_un_vault(cwd):
            vault = cwd
        else:
            print(f"{R}Non sembra un vault: {vault}{RESET}")
            print(f"{DIM}  Nessuna di queste cartelle: "
                  f"{', '.join(VAULT_MARKERS)}{RESET}")
            print(f"{DIM}  Correggi vault_path in atlas-config.json "
                  f"oppure passa --vault.{RESET}")
            sys.exit(2)

    out(f"{BOLD}{B}ATLAS Doctor{RESET}")
    out(f"{DIM}Vault: {vault}{RESET}", f"Vault: {vault}")
    out(f"{DIM}Data check: {datetime.now():%Y-%m-%d %H:%M}{RESET}",
        f"Data check: {datetime.now():%Y-%m-%d %H:%M}")

    issues = []
    check_past_dates(vault, issues)

    notes = load_index_notes(vault)
    if notes is None:
        out(f"\n{Y}! Indice _atlas/index.json assente o illeggibile: "
            f"salto i controlli sui collegamenti (rigenera con atlas-index.py).{RESET}",
            "  [!] index.json assente: saltati i controlli sui collegamenti")
    elif not any("links" in n for n in notes):
        out(f"\n{Y}! index.json non contiene i wikilink (versione vecchia): "
            f"rigeneralo con atlas-index.py per i controlli sui collegamenti.{RESET}",
            "  [!] index.json senza campo 'links': rigenera con atlas-index.py")
    else:
        check_link_quality(vault, issues, notes)
        check_stale_notes(vault, issues, notes)
        if args.suggest:
            check_missing_links(vault, notes)

    out(f"\n{BOLD}{C}Riepilogo{RESET}")
    if not issues:
        out(f"  {G}{BOLD}ok Vault in salute - nessun problema rilevato.{RESET}",
            "  [OK] Vault in salute.")
    else:
        out(f"  {Y}{BOLD}Trovati {len(issues)} punti da sistemare.{RESET}",
            f"  Trovati {len(issues)} punti da sistemare.")
        out(f"  {DIM}Suggerimento: chiedi a Claude di sistemare i punti segnalati.{RESET}",
            "  Suggerimento: chiedi a Claude di sistemare i punti segnalati.")

    if args.report:
        rp = vault / "_atlas/DOCTOR_REPORT.md"
        rp.parent.mkdir(parents=True, exist_ok=True)
        header = f"# ATLAS Doctor - Report {datetime.now():%Y-%m-%d %H:%M}\n\n```\n"
        rp.write_text(header + "\n".join(report_lines) + "\n```\n", encoding="utf-8")
        print(f"\n{G}Report salvato in {rp}{RESET}")

    sys.exit(1 if issues else 0)


if __name__ == "__main__":
    main()
