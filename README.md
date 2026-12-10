# herdr-orch

Un coordinateur d'agents de code dans le terminal. Tu parles à une conversation principale, elle délègue chaque tâche à un agent dans son propre onglet [Herdr](https://github.com/ogulcancelik/herdr), et elle fait les récaps en lisant des fichiers Markdown plutôt qu'en gardant tout en contexte.

Indépendant du modèle : Claude Code par défaut, Codex et Gemini CLI pris en charge avec journalisation complète, et n'importe quel agent reconnu par Herdr (OpenCode, Cursor, Amp...) en mode générique.

## Setup

**Une fois par machine**

```bash
git clone git@github.com:henritouchard/herdr-orch.git ~/tools/herdr-orch
~/tools/herdr-orch/install.sh          # lien ~/.local/bin/orch
orch hooks install codex               # seulement si tu utilises Codex
orch hooks install gemini              # seulement si tu utilises Gemini
```

Dépendances : `herdr`, `jq`, `bash`, et la CLI de ton agent (`claude`, `codex`, `gemini`...).

**Une fois par projet**

Pour adopter un projet, existant ou non, la façon recommandée est `orch setup` :

```bash
orch setup ~/code/mon-api              # init + question de confiance de Claude réglée une fois
orch setup ~/code/mon-api --name api   # en choisissant le nom (12 caractères max)
orch up api
```

`orch setup` fait `orch init` sur le dossier, puis, avec le backend claude, ouvre une fois Claude Code dans le projet si le dossier n'est pas encore de confiance (lu dans `~/.claude.json`, jamais modifié) : réponds Yes puis `/exit`. `--no-trust` saute cette étape.

orch repère les fichiers de contexte du projet (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `README.md`, `.agents/` hors orch) et les note dans `config.json` (`context_files`). Le coordinateur les lit au premier échange pour comprendre le projet ; les agents sont priés d'en respecter les conventions. Relancer `orch init` ou `orch setup` rafraîchit cette liste sans rien casser.

`orch init` seul reste possible :

```bash
cd ~/code/mon-api
orch init                              # nom = nom du dossier, backend claude
orch init --name api --backend codex   # ou en choisissant
```

Ça crée `.agents/orch/` à la racine du projet, l'ajoute à `.git/info/exclude` (ton `.gitignore` n'est pas touché), et enregistre le projet dans `~/.agents/orch-projects.json`.

Avec Claude Code : au premier lancement dans un projet, Claude demande de faire confiance au dossier. `orch setup` s'en charge ; sinon lance `claude` une fois dans le projet et accepte (ou réponds dans l'onglet coord au premier `orch up`). Tant que ce n'est pas fait, les agents restent bloqués : orch garde leur demande en attente et `orch send <nom>` l'envoie une fois la question réglée.

**Reprendre un projet Claude cloud**

Pour qu'orch connaisse l'historique d'un projet mené dans Claude (claude.ai, Claude Desktop) :

1. Colle le prompt de [`prompts/export-from-claude-project.md`](prompts/export-from-claude-project.md) dans le chat du projet cloud. Il produit un dossier `orch-export/` (`history.md` + un dossier par fil) et le dépose dans `<projet>/.orch-import/` s'il a accès à ta machine, sinon il te le donne en zip.
2. Adopte le projet local et importe :

```bash
orch setup ~/Projects/mon-projet
cd ~/Projects/mon-projet
orch import .orch-import --dry-run     # voir ce qui serait importé
orch import .orch-import
orch up mon-projet
```

`history.md` devient la mémoire du projet : le coordinateur le lit en premier à chaque session et le tient à jour. Chaque fil devient un agent terminé (ou en attente), avec son résumé et son historique ; un nom déjà pris reçoit le suffixe `-imp`. `orch send <agent> "..."` le relance dans une nouvelle session qui relit son résumé. `.orch-import/` est exclu de git par `orch init`.

**Au quotidien**

```bash
orch up api            # de n'importe où : nouveau workspace Herdr « api » avec le coordinateur
orch up                # depuis un pane Herdr dans le projet : onglet coord dans le workspace courant
orch up --resume       # reprend la dernière conversation du coordinateur
orch projects          # liste des projets
```

Ensuite tu parles au coordinateur. Il crée un agent par nouvelle tâche (`orch spawn`) dans un onglet en arrière-plan, renvoie vers un agent existant quand ta demande prolonge une tâche (`orch send`), et fait les récaps depuis `summary.md`. Tu peux aller dans l'onglet d'un agent quand tu veux (`orch focus <nom>`) et lui parler directement.

**Titre et résumé d'un agent**

Le nom d'un agent (`export-csv`) sert aux commandes ; son titre est ce que tu lis. Le coordinateur donne à chaque agent un titre de 4 mots maximum, et au besoin un résumé d'une à trois phrases :

```bash
orch spawn export-csv --title "Export CSV factures" --summary "Ajoute l'export CSV à la page Factures. Fini quand le test passe." - <<'EOF' ... EOF
orch title export-csv "Export CSV clients"            # corriger le titre après coup
orch title export-csv --summary "Nouveau résumé."     # ou seulement le résumé ("" efface)
orch title export-csv                                 # afficher
```

Un titre de plus de 4 mots est refusé (rien n'est créé, rien n'est tronqué). Le titre apparaît dans l'onglet Herdr, dans `orch list` / `index.md` (colonne « titre »), `orch status`, et dans `orch view` (liste et en-tête, avec le résumé replié, dépliable au clic). Un agent sans titre est affiché sous son nom. `orch send`, `orch focus`... prennent toujours le nom.

Projet déjà initialisé : les consignes du coordinateur (`coord/AGENTS.md`) sont régénérées depuis le gabarit à chaque ouverture de son onglet (`orch up`) et par `orch init`. Un coordinateur déjà ouvert garde les anciennes jusqu'à sa réouverture : ferme son onglet puis `orch up --resume`.

**Lire et répondre dans le navigateur : `orch view`**

```bash
orch view                      # dans un projet : ouvre http://127.0.0.1:7700/<projet> ; ailleurs, l'accueil
orch view calldojo             # la page d'un projet, depuis n'importe où
orch view --port 7800 --no-open
```

Une adresse par projet, donc un onglet de navigateur par projet : `http://localhost:7700/<projet>` (ou `127.0.0.1`) n'affiche que ce projet, sa barre latérale, son coordinateur et ses agents ; les autres projets n'y sont ni affichés ni interrogés, et le titre de l'onglet porte le nom du projet. La racine `/` liste les projets avec un lien vers chacun, ou redirige vers le projet quand il n'y en a qu'un. Un nom inconnu ou invalide dans l'adresse affiche un message et la liste des projets. `/Mon-Projet` et `/<projet>/` redirigent vers `/<projet>`, `/<projet>/<agent>` et les anciens liens `/#/<projet>/<agent>` vers `/<projet>#/<agent>`. Tout ce qui est sous `/api/` reste à l'API : un projet nommé `api` a bien sa page à `/api`, seul le raccourci `/api/<agent>` n'existe pas pour lui. `orch up` rappelle l'adresse du projet quand l'interface tourne.

Interface web locale (Python 3 stdlib, aucune dépendance, écoute seulement sur 127.0.0.1) :

- à gauche, tous les projets et leurs agents avec leur état (pastille verte idle, orange working, rouge blocked, grise done ou fermé), rangés sous le coordinateur en sections repliables idle, blocked, working, done et fermé ; `j` / `k` pour passer d'un agent à l'autre, `/` pour filtrer par nom ou sujet ;
- à droite, la conversation rendue en Markdown (tes messages en bulles, les réponses en texte), le résumé, et au niveau du projet les sujets et l'historique ; tout se rafraîchit seul ;
- sous ton dernier message, tant que l'agent travaille, un bloc « travaille… » montre son activité en direct (texte intermédiaire, outils en cours ● / réussis ✓ / en erreur ✗, dépliables pour voir la commande et le résultat) ; il disparaît quand la réponse est journalisée. Un message envoyé pendant que l'agent travaille s'affiche en dessous, marqué « en attente, pas encore lu » ; quand l'agent le lit (Claude Code le lui remet après l'outil en cours, ou à la fin du tour), la suite de l'activité passe sous ce message. Backend claude : lu dans le transcript de la session (`~/.claude/projects/*/<session>.jsonl`) ; autres backends : fin de l'écran de l'onglet ;
- dans la marge gauche d'une réponse, un petit bouton par agent que ce tour a lancé ou relancé (`orch spawn`, `send`, `new`, `reopen`), avec son titre si la marge est assez large, au survol sinon : un clic ouvre sa conversation, le retour du navigateur ramène à l'endroit quitté. Pendant le tour, le bouton apparaît dès le lancement. Source : `launches.jsonl`, écrit par orch dans le dossier de l'agent qui lance ; pour les tours plus anciens, les commandes `orch` du transcript Claude Code ;
- une zone de réponse en bas (`Ctrl`+`Entrée`) qui passe par `orch send`, et « Nouvel agent » au niveau du projet (`orch spawn`) ;
- `Ctrl`+`D` dicte dans la zone de réponse avec la dictée de Claude Code (`/voice`) : maintenu, on parle tant qu'on tient ; appui bref, la dictée reste ouverte jusqu'au prochain `Ctrl`+`D` ; `Échap` annule. Le texte s'affiche en direct. Envoyer le message (ou lancer le nouvel agent) arrête l'écoute et prend d'abord les derniers mots ; changer d'agent l'arrête aussi. orch ne parle pas lui-même au service de transcription : il simule la barre d'espace maintenue dans l'onglet Herdr de l'agent, recopie ce qui s'écrit dans son prompt, puis l'en retire. Il faut donc un agent Claude Code à l'onglet ouvert, non bloqué, avec `/voice` activé en mode hold et la touche par défaut (dans « Nouvel agent », c'est l'onglet du coordinateur qui sert) ;
- `/` en tout début de message propose les commandes slash de l'agent (`/context`, `/compact`, `/model`, skills, commandes du projet et de l'utilisateur, plugins), filtrées au fil de la frappe : `↑` `↓` choisissent, `Tab` ou `Entrée` complètent, `Échap` ferme, `Ctrl`+`Entrée` envoie et Claude Code exécute la commande. Backend claude seulement : la liste vient de Claude Code lui-même, lancé sans tour de modèle dans le répertoire de l'agent (`claude -p /context`, champ `slash_commands` du message `init`), complétée par les commandes intégrées réservées au terminal (`view/claude-commands.tsv`, relevé de la documentation) ; pas de menu pour les autres backends. Une commande intégrée n'écrit rien dans la conversation : après l'envoi, un encadré montre le terminal de l'agent, avec les touches pour répondre si elle ouvre un écran de choix (marque « ⌨ terminal » dans le menu ; « ⚠ fin de session » pour `/clear`, `/exit`…). Un message qui commence par un `/mot` inconnu part comme du texte (une espace est ajoutée devant, sinon Claude Code le refuse) ; si l'agent travaille, il n'est pas envoyé, car Claude Code le rejetterait en file d'attente ;
- sous la zone de réponse, une ligne d'état : le contexte de la session (jauge, « 84k / 1M · 8 % ») et l'endroit où l'agent travaille dans git, relu toutes les 3 secondes. Une branche du dépôt principal s'affiche avec une icône de branche (`main`), un worktree lié dans une pastille en pointillés (`WORKTREE nom sur branche`), une HEAD détachée en orange avec son commit, un dossier hors dépôt par « hors git ». Les tokens viennent du transcript Claude Code (entrée + cache lu + cache écrit de la dernière réponse, comme la statusline du terminal) et la taille de fenêtre se déduit du modèle ; pour codex et gemini, seule la partie git s'affiche. Le dossier regardé est le répertoire courant réel de la session (celui du transcript), à défaut le `cwd` de l'agent ;
- chaque agent a son URL (`http://127.0.0.1:7700/<projet>#/<agent>`) : clic-milieu ou ↗ pour l'ouvrir dans un onglet du navigateur, retour / avant fonctionnent ;
- un clic sur un lien d'artefact Claude (`https://claude.ai/…/artifact/…`) l'ouvre comme le ferait une autre application (`xdg-open`), parce que claude.ai refuse l'affichage en iframe : le navigateur peut alors le ranger dans une fenêtre à part. Avec Zen, une règle Space Routing sur `claude\.ai/.*artifact` vers « Little Zen » l'affiche dans une petite fenêtre à côté de l'interface. Clic avec `Ctrl`, `Alt` ou `Maj` : comportement normal du navigateur ;
- quand un agent pose une question à choix (outil AskUserQuestion de Claude Code), un encart apparaît juste au-dessus de la zone de saisie, à la place de l'écran du terminal : la question, ses options numérotées avec leur description, et un champ pour une autre réponse. Taper `1`, `2`, `3`… répond dès que le curseur n'est pas dans un champ de saisie (l'encart prend le focus à son apparition si la zone de message est vide ; sinon `Échap` depuis la zone de message, ou un clic dans l'encart). Choix unique : le chiffre choisit, et envoie aussitôt si la question est seule. Choix multiple : les chiffres cochent, `Entrée` valide. Plusieurs questions : elles s'enchaînent, `←` `→` pour revenir, `Entrée` envoie à la fin. Le dernier chiffre mène au champ « autre réponse », où tout s'écrit normalement et `Entrée` valide. Un agent qui attend une réponse est marqué « question » dans la liste ; l'encart disparaît si la réponse est donnée dans le terminal. La question vient du hook `PreToolUse` d'orch (`question.json`, agents lancés ou rouverts depuis cette version), à défaut du transcript. La réponse part en touches dans l'onglet Herdr, l'écran étant relu à chaque étape ; au moindre écart (écran inattendu, texte déjà saisi dans le terminal, récapitulatif différent) rien n'est validé et l'encart propose l'écran du terminal ;
- pour les autres blocages (permission, confiance de dossier, question que l'encart ne sait pas remplir), un encadré montre l'écran de l'agent et des touches (↑ ↓ Entrée Échap Tab 1 2 3 y n, ou une réponse libre) pour répondre sans aller dans le terminal. En ligne de commande : `orch keys <agent> down enter`.

« ouvrir dans le terminal » reste disponible pour basculer sur l'onglet Herdr de l'agent.

## Commandes

| commande | effet |
|---|---|
| `orch init [dossier] [--name N] [--backend B]` | initialise un projet |
| `orch projects` | projets enregistrés |
| `orch up [projet] [--resume] [--backend B]` | coordinateur du projet |
| `orch spawn <nom> [--title T] [--summary S] [--cwd D] [--backend B] <txt\|->` | nouvel agent dans un nouvel onglet (cwd : racine du projet), avec son titre (4 mots max) et son résumé |
| `orch title <nom> [titre] [--summary S]` | affiche ou change le titre / le résumé d'un agent (`""` efface) |
| `orch send <nom> <txt\|->` | message à un agent (rouvre l'onglet s'il a été fermé) |
| `orch new <nom> [txt]` | même agent, nouvelle session (contexte vierge) |
| `orch focus <nom>` | aller sur l'onglet |
| `orch list` / `orch topics` / `orch status` | index des agents / des sujets / état live |
| `orch recap <nom> [--full]` | résumé + dernier échange (ou tout l'historique) |
| `orch live <nom>` | écran actuel de l'agent |
| `orch reopen <nom>` | rouvre un onglet fermé |
| `orch done <nom>` | marque la tâche terminée |
| `orch hooks <install\|uninstall\|status> [backend]` | hooks de journalisation globaux |

## Fichiers (`<projet>/.agents/orch/`)

```
config.json                      nom, racine, backend par défaut
index.md                         tableau des agents : titre, backend, statut, nb de sessions, but
topics.md                        index des sujets, par agent, avec lien vers la dernière session
coord/                           le coordinateur, journalisé comme un agent
agents/<nom>/
  AGENTS.md                      consignes de l'agent
  meta.json                      backend, session courante, onglet, statut, liste des sessions, titre, résumé
  prompt.md                      demande initiale
  summary.md                     But / Sujets / Fait / En cours, tenu à jour par l'agent
  question.json                  question à choix en attente (AskUserQuestion), le temps qu'elle attend
  question-answer.json           ce que l'agent a reçu en réponse à la dernière question
  sessions/<date>_<id8>.md       un fichier par session : chaque prompt et réponse
  launches.jsonl                 agents que celui-ci a lancés ou relancés, et pendant quel tour (boutons de marge d'orch view)
```

## Backends

| backend | consignes | journalisation | reprise après fermeture |
|---|---|---|---|
| `claude` | `--append-system-prompt-file` | hooks passés par `--settings`, rien dans `~/.claude` | `--resume <id>` |
| `codex` | AGENTS.md lu au 1er prompt | hooks dans `~/.codex/hooks.json` (`orch hooks install codex`) | `codex resume <id>` |
| `gemini` | AGENTS.md lu au 1er prompt | hooks BeforeAgent/AfterAgent dans `~/.gemini/settings.json` | `--resume <id>` |
| autre kind Herdr | AGENTS.md lu au 1er prompt | repli : orch note le prompt qu'il envoie et capture l'écran quand l'agent a fini | nouvelle session qui relit `summary.md` |

Les hooks globaux ne font rien hors d'un onglet lancé par `orch` (ils vérifient `ORCH_AGENT`), donc tes autres sessions ne sont pas touchées. Codex peut demander de faire confiance au hook la première fois.

Limite du mode générique : ce que tu tapes directement dans l'onglet n'est pas journalisé, et la « réponse » est une capture d'écran brute.

Ajouter un backend : un fichier `backends/<nom>.sh` qui définit `BACKEND_KIND`, `BACKEND_SETS_ID`, `BACKEND_INSTR`, `BACKEND_HOOKS` et la fonction `backend_args` (voir `claude.sh` et `codex.sh`).

## Comment ça marche

- `orch` crée l'onglet avec `herdr tab create --env ORCH_AGENT=<nom> --env ORCH_HOME=<projet>/.agents/orch`, démarre l'agent avec `herdr agent start <projet>-<nom> --kind <backend>`, puis envoie la demande avec `herdr agent prompt`. Les noms Herdr sont préfixés par le projet parce qu'ils doivent être uniques sur tout le serveur.
- `hooks/orch-hook` reçoit les événements de chaque CLI (UserPromptSubmit/Stop ou BeforeAgent/AfterAgent) et écrit prompt et réponse dans le fichier de la session. Avec Claude Code, il reçoit aussi PreToolUse/PostToolUse pour le seul outil AskUserQuestion et note la question en attente pour `orch view`.
- Chaque agent met à jour son `summary.md`, y compris la section `## Sujets`. `orch index` (appelé par le hook) régénère `index.md` et `topics.md` à partir de ces fichiers, sans appel LLM.
- Le coordinateur ne garde en contexte que ses propres échanges : l'état des agents est lu à la demande sur disque.
