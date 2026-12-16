"""Wire-level payload inspector + Microsoft Agent Framework ChatMiddleware."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List

from lazyloader.token_auditor import count_tokens, measure_schema_tokens


@dataclass
class RequestPayloadReport:
    agent_name: str
    turn: int
    user_prompt: str
    request_stage: str
    message_tokens: int
    schema_tokens: int
    total_input_tokens: int
    exposed_tool_count: int
    exposed_tool_names: List[str]
    tools_invoked: List[str]


def _serialize_maf_tool(tool: Any) -> Dict[str, Any]:
    """Convert a MAF FunctionTool or dict into an OpenAI JSON schema dict."""
    if isinstance(tool, dict):
        return tool
    if hasattr(tool, "to_json_schema_spec"):
        return tool.to_json_schema_spec()
    return {"type": "function", "function": {"name": getattr(tool, "name", str(tool)), "description": getattr(tool, "description", "")}}


def _serialize_maf_message(msg: Any) -> Dict[str, Any]:
    """Convert a MAF Message or dict into a JSON-serializable dict for token counting."""
    if isinstance(msg, dict):
        return msg
    if hasattr(msg, "to_dict"):
        return msg.to_dict()
    return {"role": str(getattr(msg, "role", "user")), "text": str(getattr(msg, "text", msg))}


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
        messages: List[Any],
        tools: List[Any],
        tools_invoked: List[str] | None = None,
    ) -> RequestPayloadReport:
        norm_messages = [_serialize_maf_message(m) for m in messages]
        norm_tools = [_serialize_maf_tool(t) for t in tools]

        serialized_messages = json.dumps(norm_messages, separators=(",", ":"), default=str)
        message_tokens = count_tokens(serialized_messages, model=self.model)
        schema_tokens = measure_schema_tokens(norm_tools, model=self.model)
        tool_names = [t.get("function", t).get("name", "unknown") for t in norm_tools]

        last_role = norm_messages[-1].get("role", "user") if norm_messages else "user"
        request_stage = "tool result" if str(last_role) == "tool" else "user prompt"

        report = RequestPayloadReport(
            agent_name=agent_name,
            turn=turn,
            user_prompt=user_prompt,
            request_stage=request_stage,
            message_tokens=message_tokens,
            schema_tokens=schema_tokens,
            total_input_tokens=message_tokens + schema_tokens,
            exposed_tool_count=len(norm_tools),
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


try:
    from agent_framework import ChatContext, ChatMiddleware

    class MAFPayloadInspectorMiddleware(ChatMiddleware):
        """
        MAF ChatMiddleware that intercepts every outbound LLM call made by an Agent.

        It inspects `context.options["tools"]` and `context.messages` right before the
        chat client is invoked—proving how many tool schemas the framework actually sends.
        """

        def __init__(self, agent_name: str, inspector: PayloadInspector):
            self.agent_name = agent_name
            self.inspector = inspector
            self.current_turn: int = 0
            self.current_prompt: str = ""

        def set_turn(self, turn: int, user_prompt: str) -> None:
            self.current_turn = turn
            self.current_prompt = user_prompt

        async def process(self, context: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
            tools = list(context.options.get("tools") or []) if context.options else []
            self.inspector.record_request(
                agent_name=self.agent_name,
                turn=self.current_turn,
                user_prompt=self.current_prompt,
                messages=list(context.messages),
                tools=tools,
            )
            await call_next()
except ImportError:
    MAFPayloadInspectorMiddleware = None  # type: ignore[assignment,misc]

