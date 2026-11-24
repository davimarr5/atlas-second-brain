"""
ATLAS Convert — Converte docx / pdf / pptx in file .md per Obsidian
Uso: python atlas-convert.py [--dir CARTELLA] [--out DESTINAZIONE]
"""

import os
import sys
import argparse
from pathlib import Path
from datetime import datetime

# Windows: lo stdout di default (cp1252) si blocca sui caratteri dei PDF.
# Protetto: senza console (pyw) stdout e' None.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    import colorama; colorama.init()
    G="\033[92m"; Y="\033[93m"; B="\033[94m"; C="\033[96m"
    DIM="\033[2m"; RESET="\033[0m"; BOLD="\033[1m"; R="\033[91m"
except ImportError:
    G=Y=B=C=DIM=RESET=BOLD=R=""


# ── Convertitori ─────────────────────────────────────────────────────────────

def convert_docx(src: Path) -> str:
    if src.suffix.lower() == ".doc":
        return ("_Formato .doc legacy (Word 97-2003) non supportato direttamente. "
                "Apri il file in Word o LibreOffice e salvalo come .docx, poi riconvertilo._")
    try:
        from docx import Document
        doc = Document(src)
        lines = []
        for para in doc.paragraphs:
            style = para.style.name.lower() if para.style and para.style.name else ""
            text = para.text.strip()
            if not text:
                lines.append("")
                continue
            if "heading 1" in style:
                lines.append(f"# {text}")
            elif "heading 2" in style:
                lines.append(f"## {text}")
            elif "heading 3" in style:
                lines.append(f"### {text}")
            else:
                lines.append(text)

        # Tabelle
        for table in doc.tables:
            rows = []
            for i, row in enumerate(table.rows):
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                rows.append("| " + " | ".join(cells) + " |")
                if i == 0:
                    rows.append("| " + " | ".join(["---"] * len(cells)) + " |")
            lines.extend(["", *rows, ""])

        return "\n".join(lines)
    except Exception as e:
        return f"_Errore conversione docx: {e}_"


def convert_pdf(src: Path) -> str:
    try:
        from pdfminer.high_level import extract_text
        text = extract_text(str(src))
        # Pulizia base
        lines = []
        for line in text.splitlines():
            stripped = line.strip()
            if stripped:
                lines.append(stripped)
            elif lines and lines[-1] != "":
                lines.append("")
        return "\n".join(lines)
    except Exception as e:
        return f"_Errore conversione pdf: {e}_"


def convert_pptx(src: Path) -> str:
    if src.suffix.lower() == ".ppt":
        return ("_Formato .ppt legacy (PowerPoint 97-2003) non supportato direttamente. "
                "Apri il file in PowerPoint o LibreOffice e salvalo come .pptx, poi riconvertilo._")
    try:
        from pptx import Presentation
        prs = Presentation(src)
        slides = []
        for i, slide in enumerate(prs.slides, 1):
            slide_lines = [f"## Slide {i}"]
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    text = shape.text.strip()
                    # Prima casella di testo = titolo della slide
                    if len(slide_lines) == 1:
                        slide_lines[0] = f"## Slide {i}: {text}"
                    else:
                        for line in text.splitlines():
                            if line.strip():
                                slide_lines.append(f"- {line.strip()}")
            slides.append("\n".join(slide_lines))
        return "\n\n---\n\n".join(slides)
    except Exception as e:
        return f"_Errore conversione pptx: {e}_"


def convert_txt(src: Path) -> str:
    try:
        return src.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"_Errore lettura txt: {e}_"


CONVERTERS = {
    ".docx": convert_docx,
    ".doc": convert_docx,
    ".pdf": convert_pdf,
    ".pptx": convert_pptx,
    ".ppt": convert_pptx,
    ".txt": convert_txt,
}


# ── Frontmatter YAML ─────────────────────────────────────────────────────────

def make_frontmatter(src: Path, category: str = "") -> str:
    stat = src.stat()
    created = datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d")
    modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d")
    return (
        "---\n"
        f"titolo: \"{src.stem}\"\n"
        f"sorgente: \"{src.suffix.lstrip('.')}\"\n"
        f"categoria: \"{category}\"\n"
        f"creato: {created}\n"
        f"modificato: {modified}\n"
        f"convertito: {datetime.now().strftime('%Y-%m-%d')}\n"
        "tags: []\n"
        "---\n\n"
    )


# ── Processamento ─────────────────────────────────────────────────────────────

def process_file(src: Path, out_dir: Path, category: str = "", force: bool = False):
    ext = src.suffix.lower()
    if ext not in CONVERTERS:
        return None, "skip"

    out_path = out_dir / (src.stem + ".md")

    # Gestione conflitti
    if out_path.exists() and not force:
        counter = 1
        while out_path.exists():
            out_path = out_dir / f"{src.stem}_{counter}.md"
            counter += 1

    try:
        content = CONVERTERS[ext](src)
        frontmatter = make_frontmatter(src, category)
        full = frontmatter + f"# {src.stem}\n\n" + content
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_text(full, encoding="utf-8")
        return out_path, "ok"
    except Exception as e:
        return None, f"errore: {e}"


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="ATLAS Convert — docx/pdf/pptx → .md")
    # Di base la inbox del vault, in entrata e in uscita: e' esclusa da git, quindi un
    # documento personale convertito non finisce su GitHub prima di essere sistemato.
    vault = Path(__file__).resolve().parents[1] / "ObsidianVault"
    try:
        import json
        cfg = json.loads((vault.parent / "atlas-config.json").read_text(encoding="utf-8-sig"))
        if isinstance(cfg, dict) and isinstance(cfg.get("vault_path"), str) and Path(cfg["vault_path"]).is_absolute():
            vault = Path(cfg["vault_path"])
    except (OSError, ValueError):
        pass
    inbox = str(vault / "inbox")
    parser.add_argument("--dir", "-d", help="Cartella sorgente (default: la inbox del vault)", default=inbox)
    parser.add_argument("--out", "-o", help="Cartella output (default: la inbox del vault)", default=inbox)
    parser.add_argument("--force", "-f", action="store_true", help="Sovrascrive file esistenti")
    parser.add_argument("--recursive", "-r", action="store_true", help="Cerca in sottocartelle")
    args = parser.parse_args()

    src_dir = Path(args.dir)
    out_dir = Path(args.out)

    print(f"\n{BOLD}{C}ATLAS Convert{RESET}")
    print(f"{'─'*40}")
    print(f"  Sorgente : {src_dir}")
    print(f"  Output   : {out_dir}")
    print(f"{'─'*40}\n")

    if not src_dir.exists():
        print(f"{R}✗ Cartella sorgente non trovata: {src_dir}{RESET}")
        sys.exit(1)

    pattern = "**/*" if args.recursive else "*"
    files = [f for f in src_dir.glob(pattern)
             if f.is_file() and f.suffix.lower() in CONVERTERS]

    if not files:
        print(f"{Y}Nessun file da convertire trovato in {src_dir}{RESET}")
        print(f"{DIM}Formati supportati: {', '.join(CONVERTERS.keys())}{RESET}")
        sys.exit(0)

    print(f"  Trovati {BOLD}{len(files)}{RESET} file da convertire\n")

    ok_count = skip_count = err_count = 0

    for src in files:
        # Determina categoria dalla cartella padre
        category = src.parent.name if src.parent != src_dir else ""
        out_sub = out_dir / (src.parent.relative_to(src_dir) if args.recursive else Path(""))

        out_path, status = process_file(src, out_sub, category, args.force)

        if status == "ok":
            print(f"  {G}✓{RESET} {src.name} → {out_path.name}")
            ok_count += 1
        elif status == "skip":
            skip_count += 1
        else:
            print(f"  {R}✗{RESET} {src.name}: {status}")
            err_count += 1

    print(f"\n{'─'*40}")
    print(f"  {G}✓ Convertiti:{RESET} {ok_count}")
    if skip_count:
        print(f"  {DIM}Saltati: {skip_count}{RESET}")
    if err_count:
        print(f"  {R}✗ Errori: {err_count}{RESET}")


if __name__ == "__main__":
    main()
