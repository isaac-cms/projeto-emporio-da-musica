"""Function-calling agent loop (OpenAI-compatible API).

Design: single LLM with tools. Routing between data vs. policy is done by the model via
tool descriptions + system prompt; all business rules are executed in deterministic code.
"""
import os

from openai import OpenAI

from . import config, memory, tools
from .prompts import SYSTEM_PROMPT

HISTORY_LIMIT = 30  # messages sent to the model (system prompt is always included)


def _system_message() -> dict:
    n = config.now()
    return {"role": "system",
            "content": SYSTEM_PROMPT + f"\n(Data/hora atual em Campo Grande: {n:%d/%m/%Y %H:%M}, {tools.WEEKDAYS[n.weekday()]}.)"}


def _trim(messages: list[dict]) -> list[dict]:
    """Keep the last HISTORY_LIMIT messages without orphaning tool results."""
    if len(messages) <= HISTORY_LIMIT:
        return messages
    cut = messages[-HISTORY_LIMIT:]
    while cut and cut[0]["role"] in ("tool",) or (cut and cut[0].get("role") == "assistant" and cut[0].get("tool_calls")):
        cut = cut[1:]
    return cut


class Agent:
    def __init__(self, session_id: str = "default", client=None, model: str | None = None, persist: bool = True):
        self.session_id = session_id
        self.persist = persist
        self.client = client or OpenAI(base_url=os.getenv("OPENAI_BASE_URL") or None)
        self.model = model or config.MODEL
        self.messages: list[dict] = memory.load(session_id) if persist else []
        self.trace: list[dict] = []  # tool calls of the last turn (shown with --verbose)

    def reply(self, user_text: str) -> str:
        self.messages.append({"role": "user", "content": user_text})
        self.trace = []
        for _ in range(config.MAX_TOOL_ROUNDS):
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[_system_message(), *_trim(self.messages)],
                tools=tools.SCHEMAS,
                temperature=0.3,
            )
            msg = resp.choices[0].message
            entry = {"role": "assistant", "content": msg.content or ""}
            if msg.tool_calls:
                entry["tool_calls"] = [
                    {"id": c.id, "type": "function",
                     "function": {"name": c.function.name, "arguments": c.function.arguments}}
                    for c in msg.tool_calls
                ]
            self.messages.append(entry)
            if not msg.tool_calls:
                self._save()
                return entry["content"]
            for c in msg.tool_calls:
                result = tools.dispatch(c.function.name, c.function.arguments)
                self.trace.append({"tool": c.function.name, "args": c.function.arguments, "result": result})
                self.messages.append({"role": "tool", "tool_call_id": c.id, "content": result})
        fallback = ("Desculpa, me enrolei aqui! Pode repetir a pergunta ou falar com a nossa equipe "
                    "no WhatsApp (67) 3341-4444?")
        self.messages.append({"role": "assistant", "content": fallback})
        self._save()
        return fallback

    def _save(self):
        if self.persist:
            memory.save(self.session_id, self.messages)
