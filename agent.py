import asyncio
import copy
import random
import sqlite3
import sys
from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import date
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_groq import ChatGroq
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    SerializerProtocol,
    get_checkpoint_id,
    get_checkpoint_metadata,
    writes_sort_key,
)
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

from cli_commands import handle_cli_command
from config import settings
from db import fetch_notes, fetch_tasks, get_event_by_id, init_db

WRITE_TOOLS = {
    "create_note",
    "update_note",
    "delete_note",
    "create_task",
    "update_task",
    "delete_task",
}


class SqliteSaver(BaseCheckpointSaver[str]):
    """Persistent SQLite checkpointer storing LangGraph threads inside agent.db."""

    def __init__(
        self,
        db_path: Path,
        *,
        serde: SerializerProtocol | None = None,
    ) -> None:
        super().__init__(serde=serde)
        self.db_path = db_path
        self._init_tables()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tables(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS lg_checkpoints (
                    thread_id TEXT NOT NULL,
                    checkpoint_ns TEXT NOT NULL DEFAULT '',
                    checkpoint_id TEXT NOT NULL,
                    parent_checkpoint_id TEXT,
                    type TEXT,
                    checkpoint BLOB NOT NULL,
                    metadata BLOB NOT NULL,
                    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
                );

                CREATE TABLE IF NOT EXISTS lg_blobs (
                    thread_id TEXT NOT NULL,
                    checkpoint_ns TEXT NOT NULL DEFAULT '',
                    channel TEXT NOT NULL,
                    version TEXT NOT NULL,
                    type TEXT NOT NULL,
                    blob BLOB,
                    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
                );

                CREATE TABLE IF NOT EXISTS lg_writes (
                    thread_id TEXT NOT NULL,
                    checkpoint_ns TEXT NOT NULL DEFAULT '',
                    checkpoint_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    idx INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    type TEXT,
                    value BLOB,
                    task_path TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
                );
                """
            )

    def get_next_version(self, current: str | None, channel: None) -> str:
        if current is None:
            current_v = 0
        elif isinstance(current, int):
            current_v = current
        else:
            current_v = int(str(current).split(".")[0])
        return f"{current_v + 1:032}.{random.random():016}"

    def _load_blobs(
        self,
        conn: sqlite3.Connection,
        thread_id: str,
        checkpoint_ns: str,
        versions: ChannelVersions,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for channel, version in versions.items():
            row = conn.execute(
                """
                SELECT type, blob FROM lg_blobs
                WHERE thread_id = ? AND checkpoint_ns = ? AND channel = ? AND version = ?
                """,
                (thread_id, checkpoint_ns, channel, str(version)),
            ).fetchone()
            if row is None or row["type"] == "empty":
                continue
            result[channel] = self.serde.loads_typed((row["type"], row["blob"]))
        return result

    def _ordered_writes(
        self,
        conn: sqlite3.Connection,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
    ) -> list[tuple[str, str, Any]]:
        rows = conn.execute(
            """
            SELECT task_id, idx, channel, type, value, task_path
            FROM lg_writes
            WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
            """,
            (thread_id, checkpoint_ns, checkpoint_id),
        ).fetchall()
        ordered = sorted(
            rows,
            key=lambda r: writes_sort_key(r["task_path"], r["task_id"], r["idx"]),
        )
        return [
            (
                r["task_id"],
                r["channel"],
                self.serde.loads_typed((r["type"], r["value"])),
            )
            for r in ordered
        ]

    def _row_to_tuple(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
    ) -> CheckpointTuple:
        thread_id = row["thread_id"]
        checkpoint_ns = row["checkpoint_ns"]
        checkpoint_id = row["checkpoint_id"]
        parent_id = row["parent_checkpoint_id"]

        checkpoint_data: Checkpoint = self.serde.loads_typed(
            (row["type"], row["checkpoint"])
        )
        metadata: CheckpointMetadata = self.serde.loads_typed(
            ("msgpack", row["metadata"])
        )
        channel_values = self._load_blobs(
            conn,
            thread_id,
            checkpoint_ns,
            checkpoint_data["channel_versions"],
        )
        pending_writes = self._ordered_writes(
            conn, thread_id, checkpoint_ns, checkpoint_id
        )

        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": checkpoint_id,
                }
            },
            checkpoint={**checkpoint_data, "channel_values": channel_values},
            metadata=metadata,
            parent_config=(
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": parent_id,
                    }
                }
                if parent_id
                else None
            ),
            pending_writes=pending_writes,
        )

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id: str = config["configurable"]["thread_id"]
        checkpoint_ns: str = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)

        with self._connect() as conn:
            if checkpoint_id:
                row = conn.execute(
                    """
                    SELECT * FROM lg_checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                    """,
                    (thread_id, checkpoint_ns, checkpoint_id),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM lg_checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ?
                    ORDER BY checkpoint_id DESC
                    LIMIT 1
                    """,
                    (thread_id, checkpoint_ns),
                ).fetchone()

            if row is None:
                return None
            return self._row_to_tuple(conn, row)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        query = "SELECT * FROM lg_checkpoints"
        clauses: list[str] = []
        params: list[Any] = []

        if config:
            clauses.append("thread_id = ?")
            params.append(config["configurable"]["thread_id"])
            if "checkpoint_ns" in config["configurable"]:
                clauses.append("checkpoint_ns = ?")
                params.append(config["configurable"]["checkpoint_ns"])
            if cfg_id := get_checkpoint_id(config):
                clauses.append("checkpoint_id = ?")
                params.append(cfg_id)

        if before and (before_id := get_checkpoint_id(before)):
            clauses.append("checkpoint_id < ?")
            params.append(before_id)

        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY checkpoint_id DESC"

        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            remaining = limit
            for row in rows:
                if remaining is not None and remaining <= 0:
                    break
                item = self._row_to_tuple(conn, row)
                if filter and not all(
                    v == item.metadata.get(k) for k, v in filter.items()
                ):
                    continue
                if remaining is not None:
                    remaining -= 1
                yield item

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        c = checkpoint.copy()
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        values: dict[str, Any] = c.pop("channel_values")  # type: ignore[misc]

        ckpt_type, ckpt_bytes = self.serde.dumps_typed(c)
        _, meta_bytes = self.serde.dumps_typed(
            get_checkpoint_metadata(config, metadata)
        )
        parent_id = config["configurable"].get("checkpoint_id")

        with self._connect() as conn:
            for channel, version in new_versions.items():
                blob_type, blob_bytes = (
                    self.serde.dumps_typed(values[channel])
                    if channel in values
                    else ("empty", b"")
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO lg_blobs
                    (thread_id, checkpoint_ns, channel, version, type, blob)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (thread_id, checkpoint_ns, channel, str(version), blob_type, blob_bytes),
                )

            conn.execute(
                """
                INSERT OR REPLACE INTO lg_checkpoints
                (thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id,
                    checkpoint_ns,
                    checkpoint["id"],
                    parent_id,
                    ckpt_type,
                    ckpt_bytes,
                    meta_bytes,
                ),
            )

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = config["configurable"]["checkpoint_id"]

        with self._connect() as conn:
            for idx, (channel, value) in enumerate(writes):
                mapped_idx = WRITES_IDX_MAP.get(channel, idx)
                val_type, val_bytes = self.serde.dumps_typed(value)
                sql = (
                    "INSERT OR IGNORE"
                    if mapped_idx >= 0
                    else "INSERT OR REPLACE"
                )
                conn.execute(
                    f"""
                    {sql} INTO lg_writes
                    (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, value, task_path)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        thread_id,
                        checkpoint_ns,
                        checkpoint_id,
                        task_id,
                        mapped_idx,
                        channel,
                        val_type,
                        val_bytes,
                        task_path,
                    ),
                )

    def delete_thread(self, thread_id: str) -> None:
        with self._connect() as conn:
            for table in ("lg_checkpoints", "lg_blobs", "lg_writes"):
                conn.execute(f"DELETE FROM {table} WHERE thread_id = ?", (thread_id,))

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return self.get_tuple(config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        for item in self.list(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        self.put_writes(config, writes, task_id, task_path=task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        self.delete_thread(thread_id)


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    event_id: int


def _strip_event_id_from_tool(tool):
    """Hide internal event_id from the LLM schema so the runtime injects it securely."""
    if isinstance(tool.args_schema, dict):
        schema = copy.deepcopy(tool.args_schema)
    elif hasattr(tool.args_schema, "model_json_schema"):
        schema = tool.args_schema.model_json_schema()
    else:
        return tool

    props = schema.get("properties")
    if isinstance(props, dict):
        props.pop("event_id", None)
    required = schema.get("required")
    if isinstance(required, list) and "event_id" in required:
        required.remove("event_id")
    return tool.model_copy(update={"args_schema": schema})


def build_event_system_prompt(event_id: int) -> str:
    """Build a fresh event-scoped system prompt from SQLite snapshots."""
    event = get_event_by_id(event_id)
    event_title = event["title"] if event else f"Event #{event_id}"
    today = date.today().isoformat()

    notes = fetch_notes(event_id)
    notes_summary = (
        "\n".join(
            f"- [note_id={n['id']}] ({n['source_type']}) {n['title']}"
            for n in notes
        )
        if notes
        else "None yet."
    )

    tasks = fetch_tasks(event_id)
    tasks_summary = (
        "\n".join(
            f"- [task_id={t['id']}] ({t['status']}) {t['title']}"
            + (f" [note_id={t['note_id']}]" if t["note_id"] else " [standalone]")
            + (f" (scheduled: {t['scheduled_time']})" if t["scheduled_time"] else "")
            for t in tasks
        )
        if tasks
        else "None yet."
    )

    return (
        f"You are a precise task and note assistant scoped strictly to the event '{event_title}'.\n"
        f"Today's date: {today}\n"
        "Rules:\n"
        "1. All tools are automatically scoped to the active event; never reference other events.\n"
        "2. Call read_note(note_id) to inspect a note's frozen snapshot before extracting tasks.\n"
        "3. Never create duplicate notes or tasks (review EXISTING_TASKS first).\n"
        "4. Never create tasks for items already checked [x].\n"
        "5. Link extracted tasks to note_id when derived from a note, or omit note_id for standalone tasks.\n"
        "6. Use scheduled_time (e.g., '2026-12-09 18:00') when time estimates or schedules are requested, always scheduling on or after today's date.\n\n"
        f"EXISTING_NOTES_IN_EVENT:\n{notes_summary}\n\n"
        f"EXISTING_TASKS_IN_EVENT:\n{tasks_summary}"
    )


def build_graph(tools: list, llm, checkpointer: SqliteSaver):
    tools_by_name = {t.name: t for t in tools}
    scoped_llm_tools = [_strip_event_id_from_tool(t) for t in tools]
    llm_with_tools = llm.bind_tools(scoped_llm_tools)

    def agent_node(state: AgentState):
        system_msg = SystemMessage(content=build_event_system_prompt(state["event_id"]))
        response = llm_with_tools.invoke([system_msg, *state["messages"]])
        return {"messages": [response]}

    def approval_node(state: AgentState):
        last_msg: AIMessage = state["messages"][-1]
        write_calls = [tc for tc in last_msg.tool_calls if tc["name"] in WRITE_TOOLS]

        if not write_calls:
            return Command(goto="tool_node")

        sanitized_actions = [
            {
                "name": tc["name"],
                "args": {k: v for k, v in tc["args"].items() if k != "event_id"},
            }
            for tc in write_calls
        ]
        decision = interrupt({"proposed_actions": sanitized_actions})
        if decision.get("approved"):
            return Command(goto="tool_node")

        rejections = [
            ToolMessage(
                tool_call_id=tc["id"],
                content="ACTION_REJECTED_BY_USER: Do not retry this write.",
            )
            for tc in last_msg.tool_calls
        ]
        return Command(goto="agent_node", update={"messages": rejections})

    async def tool_node(state: AgentState):
        last_msg: AIMessage = state["messages"][-1]
        outputs = []
        for tc in last_msg.tool_calls:
            tool = tools_by_name[tc["name"]]
            injected_args = {**tc["args"], "event_id": state["event_id"]}
            result = await tool.ainvoke(injected_args)
            outputs.append(ToolMessage(tool_call_id=tc["id"], content=str(result)))
        return {"messages": outputs}

    def route_after_agent(state: AgentState):
        last_msg = state["messages"][-1]
        if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
            return "approval_node"
        return END

    graph = StateGraph(AgentState)
    graph.add_node("agent_node", agent_node)
    graph.add_node("approval_node", approval_node)
    graph.add_node("tool_node", tool_node)

    graph.add_edge(START, "agent_node")
    graph.add_conditional_edges("agent_node", route_after_agent, ["approval_node", END])
    graph.add_edge("tool_node", "agent_node")

    return graph.compile(checkpointer=checkpointer)


async def _init_agent_runtime(checkpointer: SqliteSaver):
    server_script = str(Path(__file__).parent / "server.py")
    mcp_client = MultiServerMCPClient(
        {
            "task-agent": {
                "command": sys.executable,
                "args": [server_script],
                "transport": "stdio",
            }
        }
    )
    tools = await mcp_client.get_tools()
    llm = ChatGroq(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        temperature=0,
    )
    return build_graph(tools, llm, checkpointer)


async def main() -> None:
    init_db()
    checkpointer = SqliteSaver(settings.db_path)
    app = None
    active_event: dict | None = None

    print('Event-Scoped Task & Note Agent ready. Type /help for commands or /new-event "<title>" to start.')

    while True:
        label = active_event["title"] if active_event else "No Event Selected"
        try:
            user_input = input(f"\n[{label}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break

        if not user_input:
            continue

        if user_input.lower() in {"exit", "quit"}:
            print("Goodbye.")
            break

        if user_input.startswith("/"):
            action = handle_cli_command(user_input, active_event)
            if action.deleted_event_id is not None:
                checkpointer.delete_thread(f"event:{action.deleted_event_id}")
            if action.reset_thread and active_event is not None:
                checkpointer.delete_thread(f"event:{active_event['id']}")
            if action.event_changed:
                active_event = action.active_event
            if action.should_exit:
                print("Goodbye.")
                break
            continue

        if active_event is None:
            print('No event selected. Use /new-event "<title>" or /use "<title>" first.')
            continue

        if not settings.groq_api_key:
            print("ERROR: GROQ_API_KEY is not set in .env or environment.")
            continue

        if app is None:
            app = await _init_agent_runtime(checkpointer)

        config = {"configurable": {"thread_id": f"event:{active_event['id']}"}}
        result = await app.ainvoke(
            {
                "messages": [HumanMessage(content=user_input)],
                "event_id": active_event["id"],
            },
            config=config,
        )

        while "__interrupt__" in result:
            payload = result["__interrupt__"][0].value
            print("\n=== HUMAN APPROVAL REQUIRED ===")
            for idx, act in enumerate(payload["proposed_actions"], start=1):
                print(f"  {idx}. {act['name']}({act['args']})")

            confirm = input("Approve these database writes? [y/n]: ").strip().lower()
            approved = confirm in {"y", "yes"}
            result = await app.ainvoke(
                Command(resume={"approved": approved}),
                config=config,
            )

        print(f"\nAgent: {result['messages'][-1].content}")


if __name__ == "__main__":
    asyncio.run(main())
