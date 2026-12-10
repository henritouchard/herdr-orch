# herdr-orch

Un coordinateur Claude Code dans le terminal, qui délègue chaque tâche à un agent Claude Code dans son propre onglet [Herdr](https://github.com/ogulcancelik/herdr), et qui garde tout l'historique en fichiers Markdown pour ne pas saturer son contexte.

## Installation

```bash
git clone git@github.com:henritouchard/herdr-orch.git ~/tools/herdr-orch
~/tools/herdr-orch/install.sh        # lien ~/.local/bin/orch
```

Dépendances : `herdr`, `claude` (Claude Code ≥ 2.1), `jq`, `bash`.

## Utilisation

Depuis n'importe quel pane Herdr :

```bash
orch up            # ouvre l'onglet fixe « coord » avec le coordinateur
orch up --resume   # idem, en reprenant la dernière conversation du coordinateur
```

Ensuite tu parles au coordinateur normalement. Il :

- crée un agent par nouvelle tâche (`orch spawn`), dans un onglet Herdr nommé comme l'agent, sans te faire changer d'onglet ;
- renvoie vers un agent existant quand ta demande prolonge une tâche (`orch send`) ;
- fait un récap en lisant le `summary.md` de l'agent, et ne fouille l'historique complet qu'en cas de besoin.

Tu peux aller dans l'onglet d'un agent à tout moment (`orch focus <nom>` ou la barre latérale Herdr) et lui parler directement : c'est aussi journalisé.

## Commandes

| commande | effet |
|---|---|
| `orch up [--resume]` | onglet fixe du coordinateur |
| `orch spawn <nom> [--cwd D] <txt\|->` | nouvel agent dans un nouvel onglet |
| `orch send <nom> <txt\|->` | message à un agent (rouvre l'onglet s'il a été fermé) |
| `orch new <nom> [txt]` | même agent, nouvelle session Claude (contexte vierge) |
| `orch focus <nom>` | aller sur l'onglet |
| `orch list` / `orch topics` / `orch status` | index des agents / des sujets / état live |
| `orch recap <nom> [--full]` | résumé + dernier échange (ou tout l'historique) |
| `orch live <nom>` | écran actuel de l'agent |
| `orch reopen <nom>` | rouvre un onglet fermé avec `claude --resume` |
| `orch done <nom>` | marque la tâche terminée |

## Fichiers (`$ORCH_HOME`, défaut `~/.orch`)

```
index.md                         tableau des agents : statut, nb de sessions, but
topics.md                        index des sujets, par agent, avec lien vers la dernière session
coord/                           le coordinateur, journalisé comme un agent
agents/<nom>/
  meta.json                      session courante, onglet, statut, liste des sessions
  prompt.md                      demande initiale
  summary.md                     But / Sujets / Fait / En cours, tenu à jour par l'agent
  sessions/<date>_<id8>.md       un fichier par session Claude : chaque prompt et réponse
  settings.json                  hooks + permissions passés via --settings
  system-prompt.md               consignes ajoutées via --append-system-prompt-file
```

## Comment ça marche

- `orch` crée l'onglet avec `herdr tab create --env ORCH_AGENT=<nom>`, puis `herdr agent start <nom> --kind claude -- --settings … --session-id …`, puis `herdr agent prompt`.
- Les hooks Claude Code `UserPromptSubmit` et `Stop` (`hooks/orch-hook`) écrivent prompt et réponse finale dans le fichier de session. Ils ne s'activent que si `ORCH_AGENT` est défini : tes autres sessions Claude ne sont pas touchées, et rien n'est écrit dans `~/.claude/settings.json`.
- Chaque agent met à jour son `summary.md` (consigne dans son prompt système), y compris une section `## Sujets`. `orch index` (appelé par le hook) régénère `index.md` et `topics.md` à partir de ces fichiers, sans appel LLM.
- Le coordinateur n'a en contexte que ses propres échanges : l'état des agents est lu à la demande sur disque.
