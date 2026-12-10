# Event-Scoped Task & Note Agent

A local-first terminal task and note assistant built with **SQLite**, **FastMCP** (`stdio`), **LangGraph**, and **Groq** (`ChatGroq`).

It separates deterministic slash-command CRUD (`/events`, `/notes`, `/tasks`, `/done`) from natural-language task extraction, isolates all data and conversation threads per Event, and requires explicit `[y/n]` approval before any AI-proposed database write executes.

---

## Key Design Choices

- **Event-Scoped Isolation:** Every note, task, and LangGraph conversation thread (`thread_id = "event:<id>"`) belongs to a single Event. Switching events via `/use` switches both database scope and conversation history.
- **Frozen Note Snapshots:** Local Markdown files (`/add-note file <path>`) and pasted text (`/add-note paste`) are imported into SQLite as snapshots deduplicated by SHA-256 hash. The AI agent has no arbitrary filesystem read/write tools.
- **Zero-Token Slash Commands:** Inputs starting with `/` are handled directly in `cli_commands.py` against `db.py` without invoking the LLM. Internal database IDs are hidden from the terminal UI; the CLI uses event titles and 1-based list indices.
- **3-Node LangGraph Loop with Human-in-the-Loop:**
  1. `agent_node` builds a fresh event-scoped `SystemMessage` (including today's date, current notes, and current tasks) and invokes the model.
  2. `approval_node` lets read tools (`list_notes`, `read_note`, `list_tasks`) pass through and pauses on write tools via `interrupt()` for `[y/n]` confirmation.
  3. `tool_node` injects the active `event_id` at runtime (stripped from LLM-facing schemas) and executes the FastMCP tool over `stdio`.
- **SQLite Checkpointing:** Conversation state is persisted on disk in `agent.db` via a custom `SqliteSaver` (`lg_checkpoints`, `lg_blobs`, `lg_writes`).

---

## Project Structure

```text
task-agent/
├── config.py              # Pydantic settings (.env loader & workspace path validation)
├── db.py                  # SQLite schema & CRUD functions (Events, Notes, Tasks)
├── tools/
│   ├── __init__.py        # Exports register_all_tools(mcp)
│   ├── note_tools.py      # Event-scoped MCP tools for notes
│   └── task_tools.py      # Event-scoped MCP tools for tasks
├── cli_commands.py        # Slash-command parser & multi-line paste reader
├── server.py              # FastMCP stdio server entrypoint
├── agent.py               # REPL router, SqliteSaver, and 3-node LangGraph workflow
└── meeting-notes/         # Sample Markdown meeting notes for testing /add-note file
```

---

## Setup

### 1. Create a virtual environment and install dependencies

```bash
python -m venv .venv
source .venv/bin/activate
pip install mcp langchain-core langchain-groq langchain-mcp-adapters langgraph pydantic-settings
```

### 2. Configure `.env`

Create a `.env` file in the project root:

```env
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-120b
MCP_TRANSPORT=stdio
```

> **Note:** Slash commands (`/events`, `/notes`, `/tasks`, `/done`, etc.) work locally without calling Groq. `GROQ_API_KEY` is only required when sending natural-language prompts to the AI agent.

### 3. Run the CLI

```bash
python agent.py
```

---

## Example Workflow

```text
[No Event Selected] > /new-event "PFE Backend"
Created and switched to event: PFE Backend

[PFE Backend] > /add-note file meeting-notes/2026-12-06-weekly-sync.md
Saved note: 2026-12-06-weekly-sync.md

[PFE Backend] > Extract the unchecked action items from the weekly sync note
```

When the AI proposes `create_task` calls, the terminal pauses for confirmation:

```text
=== HUMAN APPROVAL REQUIRED ===
  1. create_task({'title': 'Implement markdown task parser', 'note_id': 1})
Approve these database writes? [y/n]: y
```

---

## Slash Commands (0 LLM Tokens)

| Category | Command | Description |
| --- | --- | --- |
| **Events** | `/events` | List all events with note and task counts |
| | `/new-event "<title>"` | Create a new event and switch to it |
| | `/use "<title>"` | Switch active event (also accepts 1-based index) |
| | `/del-event "<title>"` | Delete an event, its notes/tasks, and its thread history |
| **Notes** | `/notes` | List frozen notes in the active event |
| | `/note <n>` | Print full content of note `#<n>` |
| | `/add-note file <path>` | Import a local file inside the workspace as a frozen snapshot |
| | `/add-note paste [title]` | Enter multi-line text (`END` or `.` to finish) |
| | `/edit-note <n> [new_title]` | Rename note `#<n>` |
| | `/del-note <n>` | Delete note `#<n>` (linked tasks remain as standalone) |
| **Tasks** | `/tasks [pending\|done]` | List tasks in the active event |
| | `/add-task [title]` | Create a task (interactive prompts if title is omitted) |
| | `/done <n>` | Mark task `#<n>` as `done` |
| | `/pending <n>` | Mark task `#<n>` as `pending` |
| | `/del-task <n>` | Delete task `#<n>` |
| **Session** | `/clear` | Clear AI conversation history for the active event |
| | `/help` | Show available commands |
| | `/exit` | Exit the REPL |

---

## MCP Tools (`server.py`)

- **Notes (`tools/note_tools.py`):**
  - Auto-approved reads: `list_notes`, `read_note`
  - Approval-gated writes: `create_note` (paste only), `update_note`, `delete_note`
- **Tasks (`tools/task_tools.py`):**
  - Auto-approved reads: `list_tasks`
  - Approval-gated writes: `create_task`, `update_task`, `delete_task`

---

## SQLite Schema (`agent.db`)

- `events` — `id`, `title` (unique), `description`, `created_at`
- `notes` — `id`, `event_id` (`ON DELETE CASCADE`), `title`, `source_type` (`file` \| `paste`), `content`, `content_hash`, `created_at`, `UNIQUE(event_id, content_hash)`
- `tasks` — `id`, `event_id` (`ON DELETE CASCADE`), `note_id` (`ON DELETE SET NULL`, nullable), `task_hash`, `title`, `scheduled_time`, `status` (`pending` \| `done`), `created_at`, `UNIQUE(event_id, task_hash)`
- `lg_checkpoints`, `lg_blobs`, `lg_writes` — LangGraph `SqliteSaver` state tables
