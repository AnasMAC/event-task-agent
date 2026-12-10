import hashlib
import sqlite3
from datetime import datetime, timezone

from config import settings

VALID_STATUSES = {"pending", "done"}
VALID_SOURCE_TYPES = {"file", "paste"}


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def compute_content_hash(content: str) -> str:
    normalized = content.replace("\r\n", "\n").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_task_hash(event_id: int, title: str) -> str:
    normalized = f"{event_id}::{title.strip().lower()}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT UNIQUE NOT NULL,
                description TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                source_type TEXT NOT NULL,
                content TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(event_id, content_hash),
                FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL,
                note_id INTEGER,
                task_hash TEXT NOT NULL,
                title TEXT NOT NULL,
                scheduled_time TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                UNIQUE(event_id, task_hash),
                FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
                FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE SET NULL
            );
            """
        )


# ---------------------------------------------------------------------------
# Events CRUD
# ---------------------------------------------------------------------------


def create_event_db(
    title: str,
    description: str = "",
) -> tuple[bool, dict | None, str]:
    clean_title = title.strip()
    if not clean_title:
        return False, None, "ERROR: Event title cannot be empty."

    now_utc = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id, title, description, created_at FROM events WHERE LOWER(title) = LOWER(?)",
            (clean_title,),
        ).fetchone()
        if existing is not None:
            return (
                False,
                dict(existing),
                f"ERROR: Event '{existing['title']}' already exists.",
            )

        cursor = conn.execute(
            "INSERT INTO events (title, description, created_at) VALUES (?, ?, ?)",
            (clean_title, description.strip(), now_utc),
        )
        row = conn.execute(
            "SELECT id, title, description, created_at FROM events WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
        return True, dict(row), f"Created and switched to event: {clean_title}"


def fetch_events() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT
                e.id,
                e.title,
                e.description,
                e.created_at,
                (SELECT COUNT(*) FROM notes n WHERE n.event_id = e.id) AS note_count,
                (SELECT COUNT(*) FROM tasks t WHERE t.event_id = e.id) AS task_count
            FROM events e
            ORDER BY e.id ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def get_event_by_title(title: str) -> dict | None:
    clean_title = title.strip()
    if not clean_title:
        return None
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, title, description, created_at FROM events WHERE LOWER(title) = LOWER(?)",
            (clean_title,),
        ).fetchone()
        return dict(row) if row else None


def get_event_by_id(event_id: int) -> dict | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, title, description, created_at FROM events WHERE id = ?",
            (event_id,),
        ).fetchone()
        return dict(row) if row else None


def delete_event_db(title: str) -> tuple[bool, int | None, str]:
    clean_title = title.strip()
    if not clean_title:
        return False, None, "ERROR: Event title cannot be empty."

    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, title FROM events WHERE LOWER(title) = LOWER(?)",
            (clean_title,),
        ).fetchone()
        if row is None:
            return False, None, f"ERROR: Event '{clean_title}' not found."

        event_id = row["id"]
        note_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM notes WHERE event_id = ?",
            (event_id,),
        ).fetchone()["cnt"]
        task_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM tasks WHERE event_id = ?",
            (event_id,),
        ).fetchone()["cnt"]

        conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
        return (
            True,
            event_id,
            f"Deleted event '{row['title']}' ({note_count} note(s), {task_count} task(s)).",
        )


# ---------------------------------------------------------------------------
# Notes CRUD (Event-Scoped Frozen Snapshots)
# ---------------------------------------------------------------------------


def create_note_db(
    event_id: int,
    title: str,
    content: str,
    source_type: str = "paste",
) -> tuple[bool, int, str]:
    """Save a frozen note snapshot under an event (deduplicated by SHA-256 within the event)."""
    clean_title = title.strip()
    clean_content = content.replace("\r\n", "\n").strip()
    clean_source = source_type.strip().lower()

    if clean_source not in VALID_SOURCE_TYPES:
        return False, -1, f"ERROR: Invalid source_type '{source_type}'."
    if not clean_title or not clean_content:
        return False, -1, "ERROR: Both title and content are required."

    content_hash = compute_content_hash(clean_content)
    now_utc = datetime.now(timezone.utc).isoformat()

    with get_connection() as conn:
        event_row = conn.execute(
            "SELECT id FROM events WHERE id = ?",
            (event_id,),
        ).fetchone()
        if event_row is None:
            return False, -1, "ERROR: Active event not found."

        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO notes (event_id, title, source_type, content, content_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (event_id, clean_title, clean_source, clean_content, content_hash, now_utc),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT id, title FROM notes WHERE event_id = ? AND content_hash = ?",
                (event_id, content_hash),
            ).fetchone()
            return (
                False,
                existing["id"],
                f"DUPLICATE_SKIPPED: Note '{existing['title']}' already exists in this event.",
            )

        return True, cursor.lastrowid, f"Saved note: {clean_title}"


def fetch_notes(event_id: int) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, event_id, title, source_type, content_hash, created_at
            FROM notes
            WHERE event_id = ?
            ORDER BY id ASC
            """,
            (event_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_note_by_id(event_id: int, note_id: int) -> dict | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, event_id, title, source_type, content, content_hash, created_at
            FROM notes
            WHERE id = ? AND event_id = ?
            """,
            (note_id, event_id),
        ).fetchone()
        return dict(row) if row else None


def update_note_db(
    event_id: int,
    note_id: int,
    title: str | None = None,
    content: str | None = None,
) -> tuple[bool, str]:
    if title is None and content is None:
        return False, "ERROR: Provide title and/or content to update."

    clean_title = title.strip() if title is not None else None
    clean_content = (
        content.replace("\r\n", "\n").strip() if content is not None else None
    )

    if clean_title is not None and not clean_title:
        return False, "ERROR: New title cannot be empty."
    if clean_content is not None and not clean_content:
        return False, "ERROR: New content cannot be empty."

    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, title, content, content_hash FROM notes WHERE id = ? AND event_id = ?",
            (note_id, event_id),
        ).fetchone()
        if row is None:
            return False, f"ERROR: Note #{note_id} not found in the active event."

        new_title = clean_title if clean_title is not None else row["title"]
        new_content = clean_content if clean_content is not None else row["content"]
        new_hash = (
            compute_content_hash(new_content)
            if clean_content is not None
            else row["content_hash"]
        )

        if new_title == row["title"] and new_content == row["content"]:
            return False, f"NO_CHANGE: Note '{row['title']}' is unchanged."

        try:
            conn.execute(
                "UPDATE notes SET title = ?, content = ?, content_hash = ? WHERE id = ? AND event_id = ?",
                (new_title, new_content, new_hash, note_id, event_id),
            )
        except sqlite3.IntegrityError:
            return (
                False,
                "ERROR: Another note with identical content already exists in this event.",
            )

        return True, f"Updated note: {new_title}"


def delete_note_db(event_id: int, note_id: int) -> tuple[bool, str]:
    """Delete a note in the active event; linked tasks stay intact with note_id = NULL."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, title FROM notes WHERE id = ? AND event_id = ?",
            (note_id, event_id),
        ).fetchone()
        if row is None:
            return False, f"ERROR: Note #{note_id} not found in the active event."

        linked_tasks = conn.execute(
            "SELECT COUNT(*) AS cnt FROM tasks WHERE event_id = ? AND note_id = ?",
            (event_id, note_id),
        ).fetchone()["cnt"]

        conn.execute(
            "DELETE FROM notes WHERE id = ? AND event_id = ?",
            (note_id, event_id),
        )
        suffix = (
            f" ({linked_tasks} linked task(s) kept as standalone)"
            if linked_tasks
            else ""
        )
        return True, f"Deleted note '{row['title']}'{suffix}."


# ---------------------------------------------------------------------------
# Tasks CRUD (Event-Scoped)
# ---------------------------------------------------------------------------


def create_task_db(
    event_id: int,
    title: str,
    note_id: int | None = None,
    scheduled_time: str | None = None,
) -> tuple[bool, int, str]:
    """Insert an idempotent task under an event (optionally linked to a note in the same event)."""
    clean_title = title.strip()
    if not clean_title:
        return False, -1, "ERROR: Task title cannot be empty."

    clean_schedule = (
        scheduled_time.strip()
        if scheduled_time and scheduled_time.strip()
        else None
    )
    now_utc = datetime.now(timezone.utc).isoformat()

    with get_connection() as conn:
        event_row = conn.execute(
            "SELECT id FROM events WHERE id = ?",
            (event_id,),
        ).fetchone()
        if event_row is None:
            return False, -1, "ERROR: Active event not found."

        if note_id is not None:
            note = conn.execute(
                "SELECT id FROM notes WHERE id = ? AND event_id = ?",
                (note_id, event_id),
            ).fetchone()
            if note is None:
                return (
                    False,
                    -1,
                    f"ERROR: Note #{note_id} does not exist in the active event.",
                )

        task_hash = compute_task_hash(event_id, clean_title)
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO tasks (event_id, note_id, task_hash, title, scheduled_time, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (event_id, note_id, task_hash, clean_title, clean_schedule, now_utc),
        )
        if cursor.rowcount == 0:
            existing = conn.execute(
                "SELECT id, title FROM tasks WHERE event_id = ? AND task_hash = ?",
                (event_id, task_hash),
            ).fetchone()
            return (
                False,
                existing["id"],
                f"DUPLICATE_SKIPPED: Task '{existing['title']}' already exists in this event.",
            )

        return True, cursor.lastrowid, f"Created task: {clean_title}"


def fetch_tasks(
    event_id: int,
    note_id: int | None = None,
    status: str | None = None,
) -> list[dict]:
    query = """
        SELECT
            t.id,
            t.event_id,
            t.note_id,
            n.title AS note_title,
            t.title,
            t.scheduled_time,
            t.status,
            t.created_at
        FROM tasks t
        LEFT JOIN notes n ON n.id = t.note_id
        WHERE t.event_id = ?
    """
    params: list = [event_id]

    if note_id is not None:
        query += " AND t.note_id = ?"
        params.append(note_id)
    if status:
        query += " AND t.status = ?"
        params.append(status.strip().lower())

    query += " ORDER BY t.id ASC"

    with get_connection() as conn:
        rows = conn.execute(query, tuple(params)).fetchall()
        return [dict(row) for row in rows]


def update_task_db(
    event_id: int,
    task_id: int,
    title: str | None = None,
    status: str | None = None,
    scheduled_time: str | None = None,
) -> tuple[bool, str]:
    if title is None and status is None and scheduled_time is None:
        return False, "ERROR: Provide title, status, and/or scheduled_time to update."

    clean_title = title.strip() if title is not None else None
    if clean_title is not None and not clean_title:
        return False, "ERROR: Task title cannot be empty."

    clean_status = status.strip().lower() if status is not None else None
    if clean_status is not None and clean_status not in VALID_STATUSES:
        return (
            False,
            f"ERROR: Invalid status '{status}'. Allowed values: {sorted(VALID_STATUSES)}.",
        )

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, task_hash, title, scheduled_time, status
            FROM tasks
            WHERE id = ? AND event_id = ?
            """,
            (task_id, event_id),
        ).fetchone()
        if row is None:
            return False, f"ERROR: Task #{task_id} not found in the active event."

        new_title = clean_title if clean_title is not None else row["title"]
        new_status = clean_status if clean_status is not None else row["status"]
        if scheduled_time is not None:
            new_schedule = scheduled_time.strip() or None
        else:
            new_schedule = row["scheduled_time"]

        if (
            new_title == row["title"]
            and new_status == row["status"]
            and new_schedule == row["scheduled_time"]
        ):
            return False, f"NO_CHANGE: Task '{row['title']}' is unchanged."

        new_hash = (
            compute_task_hash(event_id, new_title)
            if clean_title is not None
            else row["task_hash"]
        )

        try:
            conn.execute(
                """
                UPDATE tasks
                SET title = ?, task_hash = ?, scheduled_time = ?, status = ?
                WHERE id = ? AND event_id = ?
                """,
                (new_title, new_hash, new_schedule, new_status, task_id, event_id),
            )
        except sqlite3.IntegrityError:
            return (
                False,
                f"ERROR: A task titled '{new_title}' already exists in this event.",
            )

        sched_part = f", scheduled={new_schedule}" if new_schedule else ""
        return True, f"Updated task: {new_title} [status={new_status}{sched_part}]"


def delete_task_db(event_id: int, task_id: int) -> tuple[bool, str]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, title FROM tasks WHERE id = ? AND event_id = ?",
            (task_id, event_id),
        ).fetchone()
        if row is None:
            return False, f"ERROR: Task #{task_id} not found in the active event."

        conn.execute(
            "DELETE FROM tasks WHERE id = ? AND event_id = ?",
            (task_id, event_id),
        )
        return True, f"Deleted task '{row['title']}'."
