# note_app

Application Flask de prise de notes : connexion, notes privées, dépôt d'images, administration des comptes.

## Stack et commandes
- Python 3.10+, Flask 3, SQLite (trois bases dans `database_file/`), templates Jinja dans `templates/`, CSS/JS dans `static/`.
- Accès aux données uniquement via `database.py`, requêtes SQL toujours paramétrées.
- Tests : `.venv/bin/python -m pytest -q`. Les tests utilisent des bases temporaires (`tests/conftest.py`).
- Comptes de test : admin/admin, test/123456, alice/alice.

## Conventions
- Pas de nouvelle dépendance sans validation humaine.
- Pas de JavaScript lourd : HTML + CSS, un peu de JS natif si besoin.
- Chaque fonctionnalité a ses tests dans `tests/test_<id du ticket>.py`. `tests/test_app.py` ne se modifie pas.
- Messages de commit : `<id du ticket> : <résumé>`.

## Workflow par tickets
Le travail passe par le board `board/` (un dossier par colonne, un fichier Markdown par ticket) piloté par `tools/board.py`.
- Colonnes : Backlog → Spec → Spec à valider (humain) → Archi → Dev → Review → Done, plus Need human.
- Un rôle = un skill (`/spec`, `/archi`, `/dev`, `/review`), lancé par l'orchestrateur en mode headless.
- Chaque ticket a sa branche `tache/<id>` et son worktree dans `.worktrees/<id>`. Rien ne se commite sur main.
- Chaque rôle termine sa réponse par une ligne `STATUT: OK`, `STATUT: BESOIN_HUMAIN` ou `STATUT: A_REPRENDRE`.
