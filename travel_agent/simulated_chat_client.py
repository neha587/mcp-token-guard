"""MAF-compatible ChatClient factory (live OpenAI/Azure OpenAI or deterministic local simulator)."""

from __future__ import annotations

import os
from typing import Any, Mapping, Sequence

from agent_framework import BaseChatClient, ChatMiddlewareLayer, ChatResponse, Content, FunctionInvocationLayer, Message


class SimulatedTravelChatClient(FunctionInvocationLayer[Any], ChatMiddlewareLayer[Any], BaseChatClient):
    """
    Deterministic MAF ChatClient used when no live LLM API key is configured.

    Inherits from `FunctionInvocationLayer` + `BaseChatClient`, so Microsoft Agent
    Framework runs its full real pipeline: MCP tool discovery, ChatMiddleware
    inspection, function-call execution on the MCP server, and multi-turn history.
    """

    def __init__(self, use_lazyloader: bool = False):
        super().__init__()
        self.use_lazyloader = use_lazyloader

    async def _inner_get_response(
        self,
        *,
        messages: Sequence[Message],
        stream: bool,
        options: Mapping[str, Any],
        **kwargs: Any,
    ) -> ChatResponse:
        last_msg = messages[-1]
        last_role = str(getattr(last_msg, "role", ""))
        last_text = getattr(last_msg, "text", "") or ""

        # If MAF just executed tool(s) and sent us the tool result, produce the assistant answer
        if last_role == "tool":
            # In LazyLoader mode, after search_tools returns schemas, call call_tool next
            if self.use_lazyloader and any(
                getattr(c, "type", "") == "function_call" and getattr(c, "name", "") == "search_tools"
                for m in messages[-2:-1]
                for c in (getattr(m, "contents", None) or [])
            ):
                prev_args = ""
                for c in getattr(messages[-2], "contents", []) or []:
                    if getattr(c, "type", "") == "function_call":
                        prev_args = str(getattr(c, "arguments", ""))
                if "calculate_per_diem" in prev_args:
                    return ChatResponse(messages=[Message("assistant", [
                        Content.from_function_call(
                            "call_pd",
                            "call_tool",
                            arguments={"tool_name": "calculate_per_diem", "arguments": {"city": "London", "country_code": "GB", "trip_days": 4}},
                        )
                    ])])
                return ChatResponse(messages=[Message("assistant", [
                    Content.from_function_call(
                        "call_fl",
                        "call_tool",
                        arguments={"tool_name": "search_flights", "arguments": {"origin_airport": "BLR", "destination_airport": "SEA", "departure_date": "2026-12-22"}},
                    ),
                    Content.from_function_call(
                        "call_po",
                        "call_tool",
                        arguments={"tool_name": "check_travel_policy", "arguments": {"trip_type": "international", "advance_booking_days": 8, "flight_duration_hours": 16.5}},
                    ),
                ])])

            # Otherwise we have the final tool results; summarize for the user
            tool_outputs = []
            for m in reversed(messages):
                if str(getattr(m, "role", "")) == "tool":
                    for c in getattr(m, "contents", []) or []:
                        if getattr(c, "result", None) is not None:
                            tool_outputs.append(str(c.result))
                elif str(getattr(m, "role", "")) == "user":
                    break
            return ChatResponse(messages=[Message("assistant", [f"Completed using live MCP tool output: {' | '.join(reversed(tool_outputs))}"])])

        # Fresh user prompt
        lower = last_text.lower()
        if "calculate_per_diem" in lower:
            if self.use_lazyloader:
                return ChatResponse(messages=[Message("assistant", [
                    Content.from_function_call("s_pd", "search_tools", arguments={"query": "calculate_per_diem", "top_k": 1})
                ])])
            return ChatResponse(messages=[Message("assistant", [
                Content.from_function_call("c_pd", "calculate_per_diem", arguments={"city": "London", "country_code": "GB", "trip_days": 4})
            ])])

        if "search flights" in lower:
            if self.use_lazyloader:
                return ChatResponse(messages=[Message("assistant", [
                    Content.from_function_call("s_fl", "search_tools", arguments={"query": "search flights international travel policy", "top_k": 2})
                ])])
            return ChatResponse(messages=[Message("assistant", [
                Content.from_function_call("c_fl", "search_flights", arguments={"origin_airport": "BLR", "destination_airport": "SEA", "departure_date": "2026-12-22"}),
                Content.from_function_call("c_po", "check_travel_policy", arguments={"trip_type": "international", "advance_booking_days": 8, "flight_duration_hours": 16.5}),
            ])])

        if "summarize" in lower:
            return ChatResponse(messages=[Message("assistant", [
                "Summary: London 4-day per diem is $402.50; BLR->SEA preferred flights start at $1,240 (DL-104); manager sign-off applies if booked <14 days out."
            ])])

        return ChatResponse(messages=[Message("assistant", [
            "I can help with corporate flights, hotels, travel policy, per-diem allowances, and expense claims."
        ])])


def create_maf_chat_client(use_lazyloader: bool = False, use_live_llm: bool = False) -> Any:
    """Return a live OpenAI/Azure Foundry MAF client if credentials exist, else SimulatedTravelChatClient."""
    if use_live_llm:
        api_key = os.getenv("AZURE_OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("Set OPENAI_API_KEY or AZURE_OPENAI_API_KEY to use live LLM mode.")
        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT") or "gpt-4o"
        api_version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21")
        from agent_framework.openai import OpenAIChatClient
        if endpoint:
            return OpenAIChatClient(
                model=deployment,
                api_key=api_key,
                azure_endpoint=endpoint,
                api_version=api_version,
            )
        return OpenAIChatClient(model=deployment, api_key=api_key)
    return SimulatedTravelChatClient(use_lazyloader=use_lazyloader)
