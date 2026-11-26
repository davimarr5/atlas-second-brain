# Atlas

Un secondo cervello per [Claude Code](https://claude.com/claude-code) che **si ricorda da solo**.

Atlas è un vault di [Obsidian](https://obsidian.md) (note in Markdown) più qualche script Python
che si agganciano a Claude Code. Ogni chat parte sapendo dove eri rimasto, e quello che decidi
viene salvato senza che tu debba chiederlo:

- **hot cache**: un riassunto breve di cosa è in corso, caricato all'inizio di ogni chat;
- **note di sessione**: a fine lavoro Claude scrive cosa è stato fatto e deciso, progetto per progetto;
- **registro delle decisioni**: prima di una scelta importante Claude guarda cosa avevi deciso,
  e te lo dice se stai per fare il contrario;
- **copia delle chat**: ogni conversazione viene archiviata nella cartella del suo progetto;
- **`_privato`**: salute, soldi, persone restano sul tuo PC e non finiscono mai su GitHub.

Tutto è in italiano: le istruzioni per Claude, gli script, i messaggi.

## Requisiti

- **Windows 10 o 11.** Su macOS e Linux oggi non funziona: gli script usano il lanciatore `py`.
- [Python 3.10 o più recente](https://www.python.org/downloads/windows/), installato con il
  lanciatore `py`.
- [Git](https://git-scm.com/download/win) e un account GitHub.
- [Claude Code](https://claude.com/claude-code), con un abbonamento Claude o una chiave API.
- Obsidian è facoltativo: serve solo per leggere e scrivere le note comodamente.

## Installazione

> ⚠️ **Prima regola: Atlas va salvato in una repo GitHub PRIVATA, tua.** Questa repo è pubblica:
> se fai push qui (o su un fork, che su GitHub è pubblico anche lui) le tue note diventano
> pubbliche. Per questo il salvataggio automatico non fa push finché non hai completato il punto 4.

Apri PowerShell e segui i passi nell'ordine.

**1. Scarica Atlas** nella cartella che preferisci (qui `C:\Atlas`):

```powershell
git clone https://github.com/davimarr5/atlas-second-brain.git C:\Atlas
cd C:\Atlas
py -m pip install -r requirements.txt
```

**2. Personalizzalo.** Ti chiede nome, due righe su di te e gli interessi, poi crea il tuo
`claude/CLAUDE.md`, le cartelle del vault e `atlas-config.json`. Non usa la rete e scrive solo
dentro Atlas.

```powershell
py scripts/atlas-benvenuto.py
```

**3. Accendi le protezioni e collega Claude Code.**

```powershell
git config core.hooksPath scripts/hooks
py scripts/atlas-setup-claude.py
```

Il primo comando attiva due controlli di git: uno blocca i commit con file privati, l'altro
blocca ogni push di git che non va verso la tua repo privata, anche fatto a mano o da Claude.
Non li ferma `git push --no-verify`, né un caricamento fatto senza git (dal sito di GitHub o
da un suo strumento): lì conta solo che tu non lo faccia.

Il secondo prepara Claude Code:
- **sostituisce** `~/.claude/CLAUDE.md` con una riga che importa il tuo `claude/CLAUDE.md`
  (se ne avevi uno, resta nella copia `CLAUDE.md.bak-<data>`: riporta lì quello che ti serve);
- in `~/.claude/settings.json` fa usare a Claude Code la cartella `claude/memoria/` di Atlas
  per la memoria automatica (i ricordi che aveva già restano dove erano, non li sposta);
- aggiunge tre hook (inizio chat, fine chat, fine risposta). Gli altri tuoi hook restano com'erano.

Prima di toccare i file ne salva una copia `.bak-<data>`. Puoi rilanciarlo quando vuoi.

**4. Collega la tua repo privata.** Crea su GitHub una repo nuova, **privata** e vuota, poi
sposta `origin` su di lei:

```powershell
git remote rename origin upstream
git remote add origin https://github.com/<tuo-account>/<tua-repo-privata>.git
```

Ora, e solo ora che `origin` è la tua repo privata, apri `atlas-config.json` e aggiungi
`"repo_privata": true` (senza, nessun push parte). Poi fai il primo push:

```powershell
git push -u origin main
```

Se vuoi che anche la hot cache vada nella tua repo privata (così la ritrovi sugli altri PC),
crea infine il file `ObsidianVault\_atlas\hot\.gitignore` con dentro una riga sola: `!*.md`.

`upstream` resta collegato a questa repo: ti serve per scaricare gli aggiornamenti
(`git pull upstream main`). Ogni push verso `upstream`, o verso un indirizzo uguale al suo,
viene rifiutato.

**5. Controlla che sia tutto a posto.**

```powershell
py scripts/atlas-guard.py
py scripts/atlas-doctor.py
```

Poi apri Claude Code da una cartella qualsiasi: la chat deve partire con la memoria di Atlas.

**6. Salvataggio automatico (facoltativo).** `atlas-autocommit.py` salva in git il lavoro ogni
volta che gira, anche le note scritte a mano in Obsidian. Per farlo girare ogni 30 minuti:

```powershell
schtasks /Create /SC MINUTE /MO 30 /TN "Atlas autocommit" /TR "pyw C:\Atlas\scripts\atlas-autocommit.py"
```

Cambia `C:\Atlas` se l'hai messo altrove. Se il percorso contiene spazi servono le virgolette
interne: `/TR "pyw \"C:\Cartella con spazi\Atlas\scripts\atlas-autocommit.py\""`. Il registro
sta in `_backups\autocommit.log`. Per vedere cosa farebbe senza toccare niente:
`py scripts/atlas-autocommit.py --prova`.

## Su un secondo PC

Clona la **tua repo privata** (non questa), poi rifai i passi 2 e 3 e la parte del passo 4
su `atlas-config.json` e su `ObsidianVault\_atlas\hot\.gitignore`: la configurazione, il
`CLAUDE.md` generato e quel `.gitignore` restano sul PC e non viaggiano con la repo. Finché non
li rimetti, `atlas-guard.py` segnala la hot cache come file privato in git e il salvataggio
automatico si ferma: è voluto.

## Cosa resta sul tuo PC e cosa va su GitHub

Su GitHub (nella **tua** repo privata) vanno solo testo e codice: note, progetti, registro delle
decisioni, script. Restano sempre sul PC:

| Cosa | Dove |
|---|---|
| Il tuo `CLAUDE.md` e la configurazione | `claude/CLAUDE.md`, `atlas-config.json` |
| La memoria automatica di Claude Code | `claude/memoria/` |
| Profilo e cose personali | `ObsidianVault/memory/profilo.md`, `ObsidianVault/_privato/` |
| Copie grezze delle chat, indici, file in arrivo | `projects/*/sessioni/_raw/`, `_atlas/` (tranne la hot cache, se l'hai attivata al passo 4), `inbox/` |
| Chiavi e password | da nessuna parte: non metterle mai in Atlas |

Le protezioni sono quattro, una dietro l'altra: il `.gitignore`, il controllo prima di ogni
commit (`scripts/hooks/pre-commit`, blocca anche un `git add -f`), quello prima di ogni push
(`scripts/hooks/pre-push`, solo verso la tua repo privata) e `atlas-guard.py`, che segnala come
critico un file privato finito in git.

## Gli script

| Script | A cosa serve |
|---|---|
| `atlas-benvenuto.py` | personalizza Atlas la prima volta |
| `atlas-setup-claude.py` | collega Atlas a Claude Code (CLAUDE.md, memoria, hook) |
| `atlas-session.py` | hook delle chat: carica la memoria, archivia, scrive note e hot cache |
| `atlas-autocommit.py` | salva il lavoro in git e fa push solo verso la repo privata |
| `atlas-pushcheck.py` | la regola del push, usata dall'hook pre-push, da autocommit e da guard |
| `atlas-guard.py` | controlla che niente di privato sia esposto e che il sync non abbia fatto danni |
| `atlas-doctor.py` | check-up del vault: link rotti, note orfane, cartelle |
| `atlas-index.py` | indice del vault |
| `atlas-convert.py` | converte PDF, Word e PowerPoint dalla `inbox` in Markdown |

## Limiti noti

- Funziona solo su Windows.
- Non è ancora verificato l'import `@percorso` di Claude Code quando il percorso di Atlas contiene
  spazi (per esempio `C:\Users\Nome Cognome\Atlas`). Se non viene caricato, la riga di riserva
  che `atlas-setup-claude.py` scrive in `~/.claude/CLAUDE.md` dice a Claude di leggerlo da solo;
  in ogni caso conviene una cartella senza spazi.
- Il passo 4 e l'attività pianificata vanno fatti a mano: un installer unico non c'è ancora.
- È un progetto personale reso pubblico: le segnalazioni sono benvenute, ma il supporto è a tempo perso.

## Licenza

[MIT](LICENSE).
