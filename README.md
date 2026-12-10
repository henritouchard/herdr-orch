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


**Lire et répondre dans le navigateur : `orch view`**

```bash
orch view                      # http://127.0.0.1:7700, ouvre le navigateur
orch view --port 7800 --no-open
```

Interface web locale (Python 3 stdlib, aucune dépendance, écoute seulement sur 127.0.0.1) :

- à gauche, tous les projets et leurs agents avec leur état (pastille verte idle, orange working, rouge blocked, grise done ou fermé) ; `j` / `k` pour passer d'un agent à l'autre, `/` pour filtrer par nom ou sujet ;
- à droite, la conversation rendue en Markdown (tes messages en bulles, les réponses en texte), le résumé, et au niveau du projet les sujets et l'historique ; tout se rafraîchit seul ;
- sous ton dernier message, tant que l'agent travaille, un bloc « travaille… » montre son activité en direct (texte intermédiaire, outils en cours ● / réussis ✓ / en erreur ✗, dépliables pour voir la commande et le résultat) ; il disparaît quand la réponse est journalisée. Backend claude : lu dans le transcript de la session (`~/.claude/projects/*/<session>.jsonl`) ; autres backends : fin de l'écran de l'onglet ;
- une zone de réponse en bas (`Ctrl`+`Entrée`) qui passe par `orch send`, et « Nouvel agent » au niveau du projet (`orch spawn`) ;
- chaque agent a son URL (`http://127.0.0.1:7700/#/<projet>/<agent>`) : clic-milieu ou ↗ pour l'ouvrir dans un onglet du navigateur, retour / avant fonctionnent ;
- quand un agent est bloqué (question à choix, permission, confiance de dossier), un encadré montre son écran et des touches (↑ ↓ Entrée Échap Tab 1 2 3 y n, ou une réponse libre) pour répondre sans aller dans le terminal. En ligne de commande : `orch keys <agent> down enter`.

« ouvrir dans le terminal » reste disponible pour basculer sur l'onglet Herdr de l'agent.

## Commandes

| commande | effet |
|---|---|
| `orch init [dossier] [--name N] [--backend B]` | initialise un projet |
| `orch projects` | projets enregistrés |
| `orch up [projet] [--resume] [--backend B]` | coordinateur du projet |
| `orch spawn <nom> [--cwd D] [--backend B] <txt\|->` | nouvel agent dans un nouvel onglet (cwd : racine du projet) |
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
index.md                         tableau des agents : backend, statut, nb de sessions, but
topics.md                        index des sujets, par agent, avec lien vers la dernière session
coord/                           le coordinateur, journalisé comme un agent
agents/<nom>/
  AGENTS.md                      consignes de l'agent
  meta.json                      backend, session courante, onglet, statut, liste des sessions
  prompt.md                      demande initiale
  summary.md                     But / Sujets / Fait / En cours, tenu à jour par l'agent
  sessions/<date>_<id8>.md       un fichier par session : chaque prompt et réponse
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
- `hooks/orch-hook` reçoit les événements de chaque CLI (UserPromptSubmit/Stop ou BeforeAgent/AfterAgent) et écrit prompt et réponse dans le fichier de la session.
- Chaque agent met à jour son `summary.md`, y compris la section `## Sujets`. `orch index` (appelé par le hook) régénère `index.md` et `topics.md` à partir de ces fichiers, sans appel LLM.
- Le coordinateur ne garde en contexte que ses propres échanges : l'état des agents est lu à la demande sur disque.
