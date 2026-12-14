"""Wire-level payload inspector proving what is actually sent to the LLM on each turn."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List

from mcp_token_guard import count_tokens, measure_schema_tokens


@dataclass
class TurnPayloadSnapshot:
    mode: str
    turn: int
    user_prompt: str
    message_tokens: int
    schema_tokens: int
    total_input_tokens: int
    exposed_tool_count: int
    exposed_tool_names: List[str]
    tools_invoked: List[str]


class PayloadInspector:
    """Measures outbound LLM payloads (messages vs. tools) using tiktoken."""

    def __init__(self, model: str = "gpt-4o"):
        self.model = model
        self.snapshots: List[TurnPayloadSnapshot] = []

    def inspect_request(
        self,
        mode: str,
        turn: int,
        user_prompt: str,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        tools_invoked: List[str] | None = None,
    ) -> TurnPayloadSnapshot:
        serialized_messages = json.dumps(messages, separators=(",", ":"), default=str)
        message_tokens = count_tokens(serialized_messages, model=self.model)
        schema_tokens = measure_schema_tokens(tools, model=self.model) if tools else 0
        tool_names = [t.get("function", t).get("name", "unknown") for t in tools]
        snap = TurnPayloadSnapshot(
            mode=mode,
            turn=turn,
            user_prompt=user_prompt,
            message_tokens=message_tokens,
            schema_tokens=schema_tokens,
            total_input_tokens=message_tokens + schema_tokens,
            exposed_tool_count=len(tools),
            exposed_tool_names=tool_names,
            tools_invoked=list(tools_invoked or []),
        )
        self.snapshots.append(snap)
        return snap

    def total_schema_tokens(self, mode: str) -> int:
        return sum(s.schema_tokens for s in self.snapshots if s.mode == mode)

    def total_input_tokens(self, mode: str) -> int:
        return sum(s.total_input_tokens for s in self.snapshots if s.mode == mode)
