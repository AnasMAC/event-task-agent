# Weekly Project Sync — Meeting Notes

**Date:** 2026-12-06  
**Attendees:** You, Alex Rivera, Sam Chen  
**Facilitator:** Alex Rivera  

---

## Agenda
1. Sprint progress & blockers
2. Task Agent MCP server setup
3. Upcoming release timeline
4. Action items & next steps

---

## Discussion Summary
- **MCP Server Progress:** Initial FastMCP setup is in place, and the team agreed to start by supporting task extraction from markdown notes.
- **Data Format:** Action items should follow standard GitHub-flavored Markdown checkboxes (`- [ ]`) with optional owner tags and due dates.
- **API & Testing:** Need unit tests for edge cases (missing owners, nested tasks, and completed items) before integrating with the client.

---

## Key Decisions
- Standardize meeting action items using `@owner` and `(Due: YYYY-MM-DD)` metadata.
- Target an MVP demo by next Friday.

---

## Your Action Items
- [ ] **Implement markdown task parser** — Extract `- [ ]` items, owners, and due dates from meeting notes. *(Priority: High | Due: 2026-12-08)*
- [ ] **Add MCP tool endpoints** in `server.py` to list and create tasks. *(Priority: High | Due: 2026-12-09)*
- [ ] **Write unit tests** covering valid, malformed, and completed task lines. *(Priority: Medium | Due: 2026-12-10)*
- [ ] **Update `README.md`** with setup instructions and example usage. *(Priority: Low | Due: 2026-12-11)*
- [ ] **Share demo recording** with Alex and Sam ahead of Friday's sync. *(Priority: Medium | Due: 2026-12-11)*

---

## Next Meeting
- **Date:** 2026-12-13  
- **Focus:** Demo review and backlog grooming
