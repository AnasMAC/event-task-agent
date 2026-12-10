import shlex
from dataclasses import dataclass

from config import settings
from db import (
    VALID_STATUSES,
    create_event_db,
    create_note_db,
    create_task_db,
    delete_event_db,
    delete_note_db,
    delete_task_db,
    fetch_events,
    fetch_notes,
    fetch_tasks,
    get_event_by_title,
    get_note_by_id,
    update_note_db,
    update_task_db,
)

HELP_TEXT = """
=== Slash Commands (0 Tokens) ===
Events:
  /events                        List all events
  /new-event "<title>"           Create and switch to a new event
  /use "<title>"                 Switch active event (also accepts 1-based index)
  /del-event "<title>"           Delete an event and all its notes, tasks, and history

Notes (scoped to active event):
  /notes                         List frozen notes in the active event
  /note <n>                      Read full content of note #[n]
  /add-note file <path>          Import a local file as an immutable snapshot
  /add-note paste [title]        Paste multi-line text as a frozen note
  /edit-note <n> [new_title]     Rename note #[n]
  /del-note <n>                  Delete note #[n] (linked tasks stay intact)

Tasks (scoped to active event):
  /tasks [pending|done]          List tasks in the active event
  /add-task [title]              Create a task (interactive if no title given)
  /done <n>                      Mark task #[n] as done
  /pending <n>                   Mark task #[n] as pending
  /del-task <n>                  Delete task #[n]

Session:
  /clear                         Clear AI conversation history for the active event
  /help                          Show this help message
  /exit                          Exit the application
""".strip()


@dataclass
class CLIAction:
    handled: bool = True
    active_event: dict | None = None
    event_changed: bool = False
    deleted_event_id: int | None = None
    reset_thread: bool = False
    should_exit: bool = False


def _parse_index(token: str, count: int, label: str) -> int | None:
    if not token.isdigit():
        print(f"ERROR: '{token}' is not a valid {label} number.")
        return None
    idx = int(token)
    if idx < 1 or idx > count:
        print(f"ERROR: {label.capitalize()} #{idx} is out of range (1..{count}).")
        return None
    return idx - 1


def _require_event(active_event: dict | None) -> int | None:
    if active_event is None:
        print('No event selected. Use /new-event "<title>" or /use "<title>" first.')
        return None
    return active_event["id"]


def _read_multiline_paste() -> str:
    print("Paste note content (finish with a line containing only 'END' or '.'):")
    lines: list[str] = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() in {"END", "."}:
            break
        lines.append(line)
    return "\n".join(lines).strip()


def _cmd_events(active_event: dict | None) -> None:
    events = fetch_events()
    if not events:
        print('No events yet. Create one with /new-event "<title>".')
        return
    active_id = active_event["id"] if active_event else None
    print("\n=== Events ===")
    for idx, ev in enumerate(events, start=1):
        marker = "*" if ev["id"] == active_id else " "
        print(
            f"  {marker} [{idx}] {ev['title']} "
            f"({ev['note_count']} note(s), {ev['task_count']} task(s))"
        )


def _cmd_new_event(tokens: list[str], active_event: dict | None) -> CLIAction:
    if len(tokens) < 2:
        print('Usage: /new-event "<title>"')
        return CLIAction(active_event=active_event)
    title = " ".join(tokens[1:]).strip()
    created, event, msg = create_event_db(title=title)
    print(msg)
    if created and event is not None:
        return CLIAction(active_event=event, event_changed=True)
    return CLIAction(active_event=active_event)


def _cmd_use_event(tokens: list[str], active_event: dict | None) -> CLIAction:
    if len(tokens) < 2:
        print('Usage: /use "<title>"')
        return CLIAction(active_event=active_event)

    target = " ".join(tokens[1:]).strip()
    event = get_event_by_title(target)
    if event is None and target.isdigit():
        events = fetch_events()
        idx = int(target)
        if 1 <= idx <= len(events):
            event = events[idx - 1]

    if event is None:
        print(f"ERROR: Event '{target}' not found. Run /events to list available events.")
        return CLIAction(active_event=active_event)

    print(f"Switched to event: {event['title']}")
    return CLIAction(
        active_event={"id": event["id"], "title": event["title"]},
        event_changed=True,
    )


def _cmd_del_event(tokens: list[str], active_event: dict | None) -> CLIAction:
    if len(tokens) < 2:
        print('Usage: /del-event "<title>"')
        return CLIAction(active_event=active_event)

    target = " ".join(tokens[1:]).strip()
    if target.isdigit():
        events = fetch_events()
        idx = int(target)
        if 1 <= idx <= len(events):
            target = events[idx - 1]["title"]

    deleted, deleted_id, msg = delete_event_db(target)
    print(msg)
    if not deleted:
        return CLIAction(active_event=active_event)

    is_active = active_event is not None and active_event["id"] == deleted_id
    return CLIAction(
        active_event=None if is_active else active_event,
        event_changed=is_active,
        deleted_event_id=deleted_id,
    )


def _cmd_notes(event_id: int) -> None:
    notes = fetch_notes(event_id)
    if not notes:
        print("No notes in this event yet. Use /add-note file <path> or /add-note paste.")
        return
    print("\n=== Notes ===")
    for idx, n in enumerate(notes, start=1):
        print(f"  [{idx}] ({n['source_type']}) {n['title']}")


def _cmd_read_note(event_id: int, tokens: list[str]) -> None:
    if len(tokens) != 2:
        print("Usage: /note <n>")
        return
    notes = fetch_notes(event_id)
    pos = _parse_index(tokens[1], len(notes), "note")
    if pos is None:
        return
    note = get_note_by_id(event_id, notes[pos]["id"])
    if note is None:
        print("ERROR: Note not found.")
        return
    print(f"\n=== [{pos + 1}] {note['title']} ({note['source_type']}) ===")
    print(note["content"])


def _cmd_add_note(event_id: int, tokens: list[str]) -> None:
    if len(tokens) < 2:
        print("Usage: /add-note file <path>  OR  /add-note paste [title]")
        return

    mode = tokens[1].lower()
    if mode == "file":
        if len(tokens) < 3:
            print("Usage: /add-note file <path>")
            return
        raw_path = " ".join(tokens[2:])
        try:
            safe_path = settings.resolve_safe_note_path(raw_path)
            content = safe_path.read_text(encoding="utf-8")
        except (ValueError, FileNotFoundError) as exc:
            print(f"ERROR: {exc}")
            return
        _, _, msg = create_note_db(
            event_id=event_id,
            title=safe_path.name,
            content=content,
            source_type="file",
        )
        print(msg)
        return

    if mode == "paste":
        title = " ".join(tokens[2:]).strip() if len(tokens) >= 3 else input("Note title: ").strip()
        if not title:
            print("Aborted: Note title cannot be empty.")
            return
        content = _read_multiline_paste()
        if not content:
            print("Aborted: Note content cannot be empty.")
            return
        _, _, msg = create_note_db(
            event_id=event_id,
            title=title,
            content=content,
            source_type="paste",
        )
        print(msg)
        return

    print("Usage: /add-note file <path>  OR  /add-note paste [title]")


def _cmd_edit_note(event_id: int, tokens: list[str]) -> None:
    if len(tokens) < 2:
        print("Usage: /edit-note <n> [new_title]")
        return
    notes = fetch_notes(event_id)
    pos = _parse_index(tokens[1], len(notes), "note")
    if pos is None:
        return
    new_title = " ".join(tokens[2:]).strip() if len(tokens) >= 3 else input("New note title: ").strip()
    if not new_title:
        print("Aborted: Note title cannot be empty.")
        return
    _, msg = update_note_db(event_id=event_id, note_id=notes[pos]["id"], title=new_title)
    print(msg)


def _cmd_del_note(event_id: int, tokens: list[str]) -> None:
    if len(tokens) != 2:
        print("Usage: /del-note <n>")
        return
    notes = fetch_notes(event_id)
    pos = _parse_index(tokens[1], len(notes), "note")
    if pos is None:
        return
    _, msg = delete_note_db(event_id=event_id, note_id=notes[pos]["id"])
    print(msg)


def _cmd_tasks(event_id: int, tokens: list[str]) -> None:
    status_filter: str | None = None
    if len(tokens) >= 2:
        candidate = tokens[1].lower()
        if candidate not in VALID_STATUSES:
            print("Usage: /tasks [pending|done]")
            return
        status_filter = candidate

    all_tasks = fetch_tasks(event_id)
    if not all_tasks:
        print("No tasks in this event yet. Use /add-task or ask the agent to extract tasks.")
        return

    displayed = [
        (idx, t)
        for idx, t in enumerate(all_tasks, start=1)
        if status_filter is None or t["status"] == status_filter
    ]
    if not displayed:
        print(f"No '{status_filter}' tasks in this event.")
        return

    print("\n=== Tasks ===")
    for idx, t in displayed:
        note_label = t["note_title"] if t["note_title"] else "standalone"
        sched = f" | scheduled: {t['scheduled_time']}" if t["scheduled_time"] else ""
        print(f"  [{idx}] ({t['status']}) {t['title']} [{note_label}{sched}]")


def _cmd_add_task(event_id: int, tokens: list[str]) -> None:
    note_id: int | None = None
    scheduled_time: str | None = None

    if len(tokens) >= 2:
        title = " ".join(tokens[1:]).strip()
    else:
        title = input("Task title: ").strip()
        if not title:
            print("Aborted: Task title cannot be empty.")
            return

        notes = fetch_notes(event_id)
        if notes:
            _cmd_notes(event_id)
            raw_note = input("Link to note number (leave blank for standalone): ").strip()
            if raw_note:
                pos = _parse_index(raw_note, len(notes), "note")
                if pos is None:
                    return
                note_id = notes[pos]["id"]

        raw_sched = input("Scheduled time (optional, e.g. 2026-12-09 18:00): ").strip()
        scheduled_time = raw_sched or None

    _, _, msg = create_task_db(
        event_id=event_id,
        title=title,
        note_id=note_id,
        scheduled_time=scheduled_time,
    )
    print(msg)


def _cmd_set_task_status(event_id: int, tokens: list[str], target_status: str) -> None:
    cmd_name = "/done" if target_status == "done" else "/pending"
    if len(tokens) != 2:
        print(f"Usage: {cmd_name} <n>")
        return
    tasks = fetch_tasks(event_id)
    pos = _parse_index(tokens[1], len(tasks), "task")
    if pos is None:
        return
    _, msg = update_task_db(
        event_id=event_id,
        task_id=tasks[pos]["id"],
        status=target_status,
    )
    print(msg)


def _cmd_del_task(event_id: int, tokens: list[str]) -> None:
    if len(tokens) != 2:
        print("Usage: /del-task <n>")
        return
    tasks = fetch_tasks(event_id)
    pos = _parse_index(tokens[1], len(tasks), "task")
    if pos is None:
        return
    _, msg = delete_task_db(event_id=event_id, task_id=tasks[pos]["id"])
    print(msg)


def handle_cli_command(raw_input: str, active_event: dict | None) -> CLIAction:
    """Route and execute zero-token CLI slash commands."""
    stripped = raw_input.strip()
    if not stripped.startswith("/"):
        return CLIAction(handled=False, active_event=active_event)

    try:
        tokens = shlex.split(stripped)
    except ValueError as exc:
        print(f"ERROR: Invalid command syntax ({exc}).")
        return CLIAction(active_event=active_event)

    if not tokens:
        return CLIAction(active_event=active_event)

    cmd = tokens[0].lower()

    if cmd in {"/help", "/?"}:
        print(HELP_TEXT)
        return CLIAction(active_event=active_event)
    if cmd in {"/exit", "/quit"}:
        return CLIAction(active_event=active_event, should_exit=True)
    if cmd == "/events":
        _cmd_events(active_event)
        return CLIAction(active_event=active_event)
    if cmd == "/new-event":
        return _cmd_new_event(tokens, active_event)
    if cmd == "/use":
        return _cmd_use_event(tokens, active_event)
    if cmd == "/del-event":
        return _cmd_del_event(tokens, active_event)
    if cmd == "/clear":
        if active_event is None:
            print("No active event to clear.")
            return CLIAction(active_event=None)
        print(f"Cleared AI conversation history for event: {active_event['title']}")
        return CLIAction(active_event=active_event, reset_thread=True)

    event_id = _require_event(active_event)
    if event_id is None:
        return CLIAction(active_event=active_event)

    if cmd == "/notes":
        _cmd_notes(event_id)
    elif cmd in {"/note", "/read-note"}:
        _cmd_read_note(event_id, tokens)
    elif cmd == "/add-note":
        _cmd_add_note(event_id, tokens)
    elif cmd == "/edit-note":
        _cmd_edit_note(event_id, tokens)
    elif cmd == "/del-note":
        _cmd_del_note(event_id, tokens)
    elif cmd == "/tasks":
        _cmd_tasks(event_id, tokens)
    elif cmd == "/add-task":
        _cmd_add_task(event_id, tokens)
    elif cmd == "/done":
        _cmd_set_task_status(event_id, tokens, "done")
    elif cmd == "/pending":
        _cmd_set_task_status(event_id, tokens, "pending")
    elif cmd == "/del-task":
        _cmd_del_task(event_id, tokens)
    else:
        print(f"Unknown command '{cmd}'. Type /help for available commands.")

    return CLIAction(active_event=active_event)
