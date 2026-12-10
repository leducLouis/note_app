"""MCP server exposing the ticket board, like a Jira or GitLab connector would.

    claude mcp add board -- "$(pwd)/.venv/bin/python" "$(pwd)/tools/board_mcp.py"
"""
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board  # noqa: E402

READ_ONLY = ToolAnnotations(readOnlyHint=True)
server = MCPServer("board", instructions="Ticket board of note_app: one Markdown file per ticket, one folder per column.")


def find(ticket_id):
    try:
        return board.find(ticket_id)
    except LookupError as e:
        raise ToolError(str(e)) from None


@server.tool(annotations=READ_ONLY)
def list_tickets(column: str | None = None) -> list[dict]:
    """List tickets with their column and cost. Column names: Backlog, Spec, Spec à valider, Archi, Dev, Review, Done, Need human."""
    tickets = []
    for path in board.all_tickets():
        name = board.COLUMNS[path.parent.name]
        if column and column.lower() != name.lower():
            continue
        meta = board.read_meta(path)
        tickets.append({"id": meta["id"], "title": meta["titre"], "column": name,
                        "cost_usd": meta.get("cout", "0")})
    return tickets


@server.tool(annotations=READ_ONLY)
def read_ticket(ticket_id: str) -> str:
    """Full Markdown content of a ticket: need, questions, specs, review and comment log."""
    return find(ticket_id).read_text(encoding="utf-8")


@server.tool()
def add_comment(ticket_id: str, text: str) -> str:
    """Append a comment to the ticket log. Does not move the ticket."""
    board.comment(find(ticket_id), "mcp", text)
    return "ok"


if __name__ == "__main__":
    server.run()
