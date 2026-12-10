# Architecture & Design Review — Meeting Notes

**Date:** 2026-12-03  
**Attendees:** You, Maya Patel, Jordan Kim  
**Facilitator:** Maya Patel  

---

## Agenda
1. Task extraction pipeline architecture
2. Storage format vs. stateless file scanning
3. Error handling and malformed Markdown edge cases

---

## Discussion Summary
- **Stateless Scanning:** Scanning Markdown files directly from the `meeting-notes/` directory keeps the workflow lightweight without requiring an external database right away.
- **Task Schema:** Each parsed task should capture `title`, `completed`, `priority`, `due_date`, and `source_file`.
- **Edge Cases:** Need graceful handling for nested subtasks, tasks without metadata, and empty note files.

---

## Key Decisions
- Start with local filesystem scanning for `.md` files before adding external integrations.
- Return structured JSON payloads from all MCP task tools.

---

## Your Action Items
- [x] **Set up FastMCP project skeleton** in `server.py`. *(Priority: High | Due: 2026-12-04)*
- [ ] **Define Pydantic models** for parsed tasks and meeting metadata. *(Priority: High | Due: 2026-12-07)*
- [ ] **Handle nested checklist indentation** so subtasks link to their parent task. *(Priority: Medium | Due: 2026-12-09)*
- [ ] **Add logging for malformed lines** instead of failing the entire file parse. *(Priority: Medium | Due: 2026-12-10)*
- [ ] **Benchmark scanning 500+ markdown files** to verify response latency stays under 200ms. *(Priority: Low | Due: 2026-12-14)*

---

## Next Meeting
- **Date:** 2026-12-10  
- **Focus:** Review Pydantic schemas and parser benchmarks
