# Architecture Migration & Refactor — Meeting Notes

**Date:** 2026-12-07  
**Attendees:** You, Alex Rivera, Maya Patel  
**Facilitator:** Alex Rivera  

---

## Agenda
1. Review decoupled `task-agent` package structure
2. Modular MCP tool registration (`tools/`)
3. Zero-token CLI slash commands (`cli_commands.py`)
4. Next steps and testing plan

---

## Discussion Summary
- **Package Structure:** Migrated monolithic `server.py` tools into domain modules (`tools/note_tools.py` and `tools/task_tools.py`) wired via `register_all_tools(mcp)` to prevent circular imports.
- **Database Layer:** `db.py` now handles both notes (including pasted notes and local Markdown files with SHA-256 deduplication) and tasks with pure CRUD functions shared by MCP tools and the CLI.
- **CLI Productivity:** Added `cli_commands.py` so users can list, create, update, and delete notes and tasks via slash commands (`/notes`, `/tasks`, `/add-note`, `/done`, etc.) without spending LLM tokens.

---

## Key Decisions
- Keep `server.py` minimal (~15 lines) as a pure FastMCP stdio entrypoint.
- Route all slash commands through `cli_commands.py` before invoking the LangGraph 3-node loop in `agent.py`.
- Require human-in-the-loop approval in `approval_node` for all note and task write tools.

---

## Your Action Items
- [ ] **Run end-to-end interactive test** of `agent.py` with Groq LLM and human approval prompts. *(Priority: High | Due: 2026-12-08)*
- [ ] **Add pytest suite** covering `db.py` CRUD operations, legacy migration, and `cli_commands.py`. *(Priority: High | Due: 2026-12-09)*
- [ ] **Implement Notion provider** under `providers/` using the `NoteProvider` protocol. *(Priority: Medium | Due: 2026-12-12)*
- [ ] **Document slash commands** (`/notes`, `/tasks`, `/add-note`, `/sync`) in project docs. *(Priority: Low | Due: 2026-12-11)*

---

## Next Meeting
- **Date:** 2026-12-14  
- **Focus:** Automated test coverage & Notion provider integration
