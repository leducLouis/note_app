"""PostToolUse hook (Edit|Write): runs the test suite after each code change."""
import json
import os
import subprocess
import sys
from pathlib import Path

path = json.load(sys.stdin).get("tool_input", {}).get("file_path", "")
if not path.endswith((".py", ".html", ".css", ".js")):
    sys.exit(0)

project = Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))
python = project / ".venv" / "bin" / "python"
python = str(python) if python.exists() else sys.executable
proc = subprocess.run([python, "-m", "pytest", "-q", "-x"], cwd=project,
                      capture_output=True, text=True)
if proc.returncode != 0:
    print("Les tests ne passent plus :\n" + proc.stdout[-3000:], file=sys.stderr)
    sys.exit(2)
sys.exit(0)
