# Workflow par tickets avec des agents

Un board façon Jira, en fichiers Markdown, et un orchestrateur qui fait passer chaque ticket entre quatre agents Claude Code.

```
Backlog → Spec → Spec à valider → Archi → Dev → Review → Done
            ↑          (humain)                 │
            └──────────── Need human ←──────────┘
```

| Colonne | Qui | Ce qui se passe |
|---|---|---|
| Backlog | humain | tickets créés par `/epique` ou `board.py new` |
| Spec | agent `/spec` | spec fonctionnelle dans le ticket, ou questions → Need human |
| Spec à valider | humain | `valider` ou `refuser "motif"` |
| Archi | agent `/archi` | spec technique dans le ticket |
| Dev | agent `/dev` | code + tests sur la branche `tache/<id>`, dans `.worktrees/<id>` |
| Review | agent `/review` | OK → Done et merge dans main ; sinon retour en Dev (3 essais max) |
| Need human | humain | répondre dans le ticket puis `reprendre` |

## Installation (une fois)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export ANTHROPIC_API_KEY=...        # dans le terminal, pas dans un fichier du dépôt
python3 tools/board.py init
```

## Utilisation

Trois terminaux :

```bash
# 1. le board dans le navigateur : http://localhost:8000
python3 tools/board.py serve

# 2. l'orchestrateur (s'arrête de lancer des agents au-delà du budget)
python3 tools/board.py run --paralleles 3 --budget 5

# 3. vous : créer les tickets puis piloter
claude                               # puis : /epique <votre épique>
python3 tools/board.py start all     # Backlog → Spec
python3 tools/board.py valider T-002
python3 tools/board.py refuser T-003 "il manque le cas de la note vide"
python3 tools/board.py reprendre T-004
python3 tools/board.py show
```

On peut aussi glisser les fichiers d'un dossier de `board/` à l'autre dans l'éditeur : c'est le drag and drop du board.

## Ce qui fait tourner le workflow

| Brique | Fichier | Rôle |
|---|---|---|
| Skills | `.claude/skills/*/SKILL.md` | un rôle par skill ; la ligne `model:` choisit le modèle du rôle |
| Mode headless | `tools/board.py` | lance `claude -p "/<rôle> <ticket>"` et lit le JSON (statut, coût, modèle) |
| Hooks | `.claude/hooks/` | chaque rôle n'écrit que là où il doit ; pas de commit sur main ; tests après chaque modification |
| Permissions | `.claude/settings.json` | commandes autorisées et interdites, sans prompt |
| Worktrees | `.worktrees/<id>` | une copie de travail par ticket, sur sa branche |
| MCP (bonus) | `tools/board_mcp.py` | le board vu comme un connecteur Jira/GitLab |

Brancher le board en MCP dans une session interactive :

```bash
claude mcp add board -- "$(pwd)/.venv/bin/python" "$(pwd)/tools/board_mcp.py"
```

## Choix à connaître

- Un seul ticket à la fois en Dev/Review : chaque branche part d'un main à jour, donc pas de conflit au merge. Spec et Archi tournent en parallèle.
- Les agents finissent par `STATUT: OK`, `STATUT: BESOIN_HUMAIN` ou `STATUT: A_REPRENDRE`. Une réponse sans statut, une erreur ou un dépassement de budget envoient le ticket en Need human.
- Chaque étape est plafonnée à 2 $ et 20 minutes (`STEP_BUDGET`, `STEP_TIMEOUT` dans `board.py`).
- `board/` et `.worktrees/` ne sont pas versionnés : le board est un état local, comme un Jira.
