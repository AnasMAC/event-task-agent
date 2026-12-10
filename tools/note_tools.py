from mcp.server.fastmcp import FastMCP
from db import (
    create_note_db,
    delete_note_db,
    fetch_notes,
    get_note_by_id,
    update_note_db,
)


def register_note_tools(mcp: FastMCP) -> None:
    @mcp.tool()
    def list_notes(event_id: int) -> str:
        """List all frozen note snapshots stored under the active event."""
        notes = fetch_notes(event_id=event_id)
        if not notes:
            return "NO_NOTES: No notes exist in this event yet."
        lines = [
            f"- [note_id={n['id']}] ({n['source_type']}) {n['title']}"
            for n in notes
        ]
        return "NOTES:\n" + "\n".join(lines)

    @mcp.tool()
    def read_note(event_id: int, note_id: int) -> str:
        """Read the full frozen content of a note in the active event."""
        note = get_note_by_id(event_id=event_id, note_id=note_id)
        if not note:
            return f"ERROR: Note #{note_id} not found in this event. Call list_notes first."
        return f"=== [note_id={note['id']}] {note['title']} ({note['source_type']}) ===\n{note['content']}"

    @mcp.tool()
    def create_note(event_id: int, title: str, content: str) -> str:
        """Save a new pasted note snapshot under the active event (SHA-256 deduplicated)."""
        if not title.strip() or not content.strip():
            return "ERROR: Both title and content are required."
        _, _, msg = create_note_db(
            event_id=event_id,
            title=title,
            content=content,
            source_type="paste",
        )
        return msg

    @mcp.tool()
    def update_note(
        event_id: int,
        note_id: int,
        title: str | None = None,
        content: str | None = None,
    ) -> str:
        """Update an existing note's title and/or content in the active event."""
        _, msg = update_note_db(
            event_id=event_id,
            note_id=note_id,
            title=title,
            content=content,
        )
        return msg

    @mcp.tool()
    def delete_note(event_id: int, note_id: int) -> str:
        """Delete a note from the active event (linked tasks remain as standalone tasks)."""
        _, msg = delete_note_db(event_id=event_id, note_id=note_id)
        return msg
