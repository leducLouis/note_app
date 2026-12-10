"""PreToolUse hook (Bash): refuses any git commit on main/master."""
import json
import subprocess
import sys

command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
if "git commit" in command:
    branch = subprocess.run(["git", "branch", "--show-current"],
                            capture_output=True, text=True).stdout.strip()
    if branch in ("main", "master"):
        print("Pas de commit sur main : travaille sur la branche du ticket.", file=sys.stderr)
        sys.exit(2)
sys.exit(0)
