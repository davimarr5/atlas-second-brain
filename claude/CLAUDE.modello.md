# Atlas di {{NOME}}

Questo è il `CLAUDE.md` globale di {{NOME}}. Si modifica qui, non in `~/.claude/`.

Atlas è il secondo cervello di {{NOME}}: note, file, idee, progetti. Sta in
`{{ATLAS}}\ObsidianVault`. Rispondi sempre in italiano.

## Chi è
{{CHI_E}}

Gli interessano: {{INTERESSI}}.

## Dove stanno le cose
- Note e memoria: il vault. Cartelle: {{CARTELLE_VAULT}}.
- `inbox`: quello che arriva e non è ancora sistemato.
- `memory`: profilo (`memory/profilo.md`) e registro delle decisioni (`memory/registro-decisioni.md`).
- `_privato`: cose personali. Non va mai su GitHub.
- `projects`: un progetto per cartella. `_atlas`: hot cache e file di servizio, li scrivono gli script.
<!-- se:file -->
- PDF e file pesanti: `{{CARTELLA_FILE}}`, fuori dal vault. **Mai** PDF o file pesanti dentro il vault.
- Ogni PDF o documento che crei per {{NOME}} va in `{{CARTELLA_FILE}}\da-claude`: digli il nome del file.
<!-- /se:file -->

## Regole
- **Salva da solo.** Quello che esce dalla chat e vale la pena di tenere (idee, regole,
  decisioni, numeri) va in Atlas senza chiedere. Poi dillo in una riga.
- **Contraddicimi se serve.** Prima di una scelta importante guarda in
  `memory/registro-decisioni.md`. Se una decisione passata dice il contrario, diglielo prima,
  con data e motivo.
- **Materiale creativo e appunti scritti da {{NOME}}:** proponi, non decidere e non sovrascrivere
  i suoi testi senza il suo ok.
- **Privato.** Salute, soldi, persone, contratti e documenti veri vanno in `_privato`, mai nelle
  note normali: il resto del vault va su GitHub (repo privato).
- **Chiavi e password mai in Atlas.**

## A fine lavoro
Quando è successo qualcosa di utile:
1. Leggi la hot cache `{{ATLAS}}\ObsidianVault\_atlas\hot\_global.md` e **unisci**: il comando la
   riscrive per intero e altre sessioni possono averla aggiornata. Poi
   `py "{{ATLAS_POSIX}}/scripts/atlas-session.py" hot` con JSON su stdin: `scope` "global", `focus`
   (stringa), `deciso` e `aperto` (liste).
   Se Atlas è collegato a una repo privata la hot cache va su GitHub: niente di personale, quello
   va in `_privato`.
2. Se è stata una sessione di lavoro vera: `py "{{ATLAS_POSIX}}/scripts/atlas-session.py" new --cwd "{{ATLAS_POSIX}}"`
   con JSON su stdin: `title`, `tldr`, `fatto`, `decisioni`, `prossimo`.
