from mcp.server.fastmcp import FastMCP
from db import create_task_db, delete_task_db, fetch_tasks, update_task_db


def register_task_tools(mcp: FastMCP) -> None:
    @mcp.tool()
    def list_tasks(
        event_id: int,
        note_id: int | None = None,
        status: str | None = None,
    ) -> str:
        """List tasks in the active event, optionally filtered by note_id or status ('pending'/'done')."""
        tasks = fetch_tasks(event_id=event_id, note_id=note_id, status=status)
        if not tasks:
            return "NO_TASKS: No matching tasks found in this event."
        lines = []
        for t in tasks:
            note_info = (
                f"note #{t['note_id']}: {t['note_title']}"
                if t["note_id"] is not None
                else "standalone"
            )
            sched = f" | scheduled: {t['scheduled_time']}" if t["scheduled_time"] else ""
            lines.append(
                f"- [task_id={t['id']}] ({t['status']}) {t['title']} [{note_info}{sched}]"
            )
        return "TASKS:\n" + "\n".join(lines)

    @mcp.tool()
    def create_task(
        event_id: int,
        title: str,
        note_id: int | None = None,
        scheduled_time: str | None = None,
    ) -> str:
        """Create an actionable task in the active event (linked to note_id or standalone, idempotent)."""
        if not title.strip():
            return "ERROR: Task title cannot be empty."
        _, _, msg = create_task_db(
            event_id=event_id,
            title=title,
            note_id=note_id,
            scheduled_time=scheduled_time,
        )
        return msg

    @mcp.tool()
    def update_task(
        event_id: int,
        task_id: int,
        title: str | None = None,
        status: str | None = None,
        scheduled_time: str | None = None,
    ) -> str:
        """Update a task's title, status ('pending'/'done'), and/or scheduled_time in the active event."""
        _, msg = update_task_db(
            event_id=event_id,
            task_id=task_id,
            title=title,
            status=status,
            scheduled_time=scheduled_time,
        )
        return msg

    @mcp.tool()
    def delete_task(event_id: int, task_id: int) -> str:
        """Delete a task from the active event by task_id."""
        _, msg = delete_task_db(event_id=event_id, task_id=task_id)
        return msg
