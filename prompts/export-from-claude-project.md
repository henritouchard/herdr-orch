# Export d'un projet Claude vers orch

Colle tout ce qui suit dans le chat du projet Claude (claude.ai, Claude Desktop) dont tu veux reprendre l'historique.

---

Je reprends ce projet dans orch, un coordinateur d'agents en terminal. Exporte tout ce que tu sais du projet dans le format exact ci-dessous, pour que le coordinateur et ses agents puissent continuer sans perdre l'historique.

Parcours tout ce à quoi tu as accès : les fils et sessions du projet, ses fichiers, tes notes et mémoires. Résume fidèlement, sans inventer : quand tu n'es pas sûr, dis-le. Écris en français, dates au format AAAA-MM-JJ.

## Arborescence à produire

```
orch-export/
  history.md
  agents/
    projet-chat/            le chat principal du projet
      summary.md
      meta.json
      sessions/AAAA-MM-JJ_import.md
    <nom-du-fil>/           un dossier par fil, session ou tâche distincte
      summary.md
      meta.json
      sessions/AAAA-MM-JJ_import.md
```

`<nom-du-fil>` : court, en minuscules, lettres, chiffres et tirets, 19 caractères maximum, commence par une lettre, unique.

## history.md (mémoire du projet, 150 lignes maximum)

```
# <Nom du projet>

## Projet
But, contexte, public, stack, dépôts et liens utiles.

## Décisions
- AAAA-MM-JJ : décision, et pourquoi.

## État actuel
Ce qui marche, ce qui est en cours, ce qui bloque.

## Préférences
Façon de travailler, conventions, choses à éviter.

## Questions ouvertes
- ...

## Threads
- <nom-du-fil> : une ligne sur son sujet et son état.
```

## agents/<nom>/summary.md (40 lignes maximum)

```
# <nom>

## But
Une ou deux phrases.

## Sujets
- Une puce par sujet abordé, formulée pour être retrouvée par recherche.

## Fait
- Résultats, décisions, fichiers, branches, PR (chemins et liens exacts).

## En cours / questions
- Ce qui reste, ce qui bloque, ce qui attend une réponse.
```

## agents/<nom>/sessions/AAAA-MM-JJ_import.md

Les échanges importants du fil, dans l'ordre. Résume les longs passages, garde mot pour mot les demandes et décisions clés.

```
# <nom> : historique importé

### Prompt (AAAA-MM-JJ)

<la demande>

### Réponse (AAAA-MM-JJ)

<la réponse, résumée si longue>
```

## agents/<nom>/meta.json

```json
{"name": "<nom>", "title": "<titre lisible>", "goal": "<but en une phrase>", "status": "done", "created": "AAAA-MM-JJ", "updated": "AAAA-MM-JJ"}
```

`status` vaut `done` si le fil est terminé, `idle` s'il reste du travail.

## Où écrire

1. Écris l'arborescence dans `/mnt/project-files/orch-export/` si ce dossier est accessible, sinon dans ton espace de travail.
2. Si tu as accès à mon ordinateur, copie `orch-export/` vers `~/Projects/<projet>/.orch-import/`.
3. Sinon, fais-en un zip et donne-le-moi en pièce jointe.

Termine par la liste des fichiers produits et ce que tu n'as pas pu exporter.
