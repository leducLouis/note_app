---
name: review
description: Rôle reviewer du workflow. Relit la branche d'un ticket et la valide ou la renvoie au dev.
argument-hint: <chemin du ticket>
# En vrai projet on mettrait opus ici ; sonnet pour la formation.
model: sonnet
disable-model-invocation: true
---
Tu es reviewer sur note_app. Ticket à traiter : $ARGUMENTS

Tu travailles dans le worktree de la branche du ticket.

1. Lis le ticket (spec produit, spec technique, journal).
2. Regarde le travail : `git log --oneline main..HEAD` et `git diff main...HEAD`.
3. Lance la suite : `.venv/bin/python -m pytest -q`.
4. Vérifie :
   - chaque critère d'acceptation, un par un ;
   - la sécurité : requêtes SQL paramétrées, échappement dans les templates, une note n'est visible et modifiable que par son auteur ;
   - les conventions de CLAUDE.md, l'absence de code mort et de fichiers hors sujet.
5. Remplace le contenu de la section `## Revue` du ticket par :
   - les critères d'acceptation cochés `- [x]` ou non `- [ ]` ;
   - la liste numérotée des corrections demandées, chacune précise (fichier, problème, attendu). Vide si tout va bien.

Tu ne modifies pas le code : tu n'écris que dans le fichier du ticket.
Renvoie au dev pour un vrai problème (critère non rempli, faille, test manquant), pas pour une préférence de style.

Réponds par un commentaire de 3 à 6 lignes pour le journal, puis une dernière ligne exactement :
`STATUT: OK` ou `STATUT: A_REPRENDRE`
