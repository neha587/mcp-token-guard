"""Wire-level payload inspector that measures prompt text tokens vs. tool-schema tokens."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List

from lazyloader.token_auditor import count_tokens, measure_schema_tokens


@dataclass
class RequestPayloadReport:
    agent_name: str
    turn: int
    user_prompt: str
    message_tokens: int
    schema_tokens: int
    total_input_tokens: int
    exposed_tool_count: int
    exposed_tool_names: List[str]
    tools_invoked: List[str]


class PayloadInspector:
    """Captures every outbound LLM request and separates prompt tokens from tool-schema tokens."""

    def __init__(self, model: str = "gpt-4o"):
        self.model = model
        self.reports: List[RequestPayloadReport] = []

    def record_request(
        self,
        agent_name: str,
        turn: int,
        user_prompt: str,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        tools_invoked: List[str] | None = None,
    ) -> RequestPayloadReport:
        serialized_messages = json.dumps(messages, separators=(",", ":"), default=str)
        message_tokens = count_tokens(serialized_messages, model=self.model)
        schema_tokens = measure_schema_tokens(tools, model=self.model)
        tool_names = [t.get("function", t).get("name", "unknown") for t in tools]

        report = RequestPayloadReport(
            agent_name=agent_name,
            turn=turn,
            user_prompt=user_prompt,
            message_tokens=message_tokens,
            schema_tokens=schema_tokens,
            total_input_tokens=message_tokens + schema_tokens,
            exposed_tool_count=len(tools),
            exposed_tool_names=tool_names,
            tools_invoked=list(tools_invoked or []),
        )
        self.reports.append(report)
        return report

    def total_schema_tokens(self, agent_name: str | None = None) -> int:
        items = self.reports if agent_name is None else [r for r in self.reports if r.agent_name == agent_name]
        return sum(r.schema_tokens for r in items)

    def total_input_tokens(self, agent_name: str | None = None) -> int:
        items = self.reports if agent_name is None else [r for r in self.reports if r.agent_name == agent_name]
        return sum(r.total_input_tokens for r in items)
