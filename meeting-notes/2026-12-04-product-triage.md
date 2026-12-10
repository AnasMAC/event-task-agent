# Product & Backlog Triage — Meeting Notes

**Date:** 2026-12-04  
**Attendees:** You, Alex Rivera, Taylor Brooks  
**Facilitator:** Taylor Brooks  

---

## Agenda
1. Review incoming user requests
2. Prioritize v1 MCP tools
3. Identify quick wins for this week

---

## Discussion Summary
- **Filtering Requests:** Users want to filter tasks by completion status (`open` vs. `done`), priority (`High`, `Medium`, `Low`), and overdue dates.
- **Task Toggling:** Being able to mark a checkbox `- [ ]` as `- [x]` directly from an MCP tool call is the most requested feature after listing tasks.
- **Summary Tool:** A daily digest prompt/tool summarizing what is due today or this week would save manual review time.

---

## Key Decisions
- Ship `list_tasks`, `complete_task`, and `add_task` in v1.
- Defer calendar syncing and Slack notifications to v2.

---

## Your Action Items
- [ ] **Implement `list_tasks` filter parameters** (`status`, `priority`, `due_before`). *(Priority: High | Due: 2026-12-08)*
- [ ] **Build `complete_task` tool** to safely toggle `- [ ]` to `- [x]` in place. *(Priority: High | Due: 2026-12-09)*
- [ ] **Add date validation helper** to flag invalid `YYYY-MM-DD` due dates cleanly. *(Priority: Medium | Due: 2026-12-10)*
- [ ] **Draft v1 release checklist** and share in the team channel. *(Priority: Low | Due: 2026-12-12)*

---

## Next Meeting
- **Date:** 2026-12-11  
- **Focus:** v1 release readiness check
