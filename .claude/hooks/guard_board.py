"""PreToolUse hook (Edit|Write): keeps each workflow role in its lane.

Only active when the orchestrator sets BOARD_ROLE; interactive sessions are not affected.
"""
import json
import os
import sys
from pathlib import Path

role = os.environ.get("BOARD_ROLE")
if not role:
    sys.exit(0)

data = json.load(sys.stdin)
target = Path(data.get("tool_input", {}).get("file_path", "")).resolve()
board = Path(os.environ["BOARD_DIR"]).resolve()
ticket = Path(os.environ["BOARD_TICKET"]).resolve()
in_board = board in target.parents

if role == "dev" and in_board:
    print("Le dev ne modifie pas le board : mets ton compte rendu dans ta réponse finale.", file=sys.stderr)
    sys.exit(2)
if role in ("spec", "archi", "review") and target != ticket:
    print(f"Le rôle {role} n'écrit que dans son ticket : {ticket}", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
