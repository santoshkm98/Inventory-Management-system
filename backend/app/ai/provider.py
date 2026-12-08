"""One interface to the language models, with an adapter for each provider.

The rest of the AI layer only sees `Provider.chat(system, messages, tools) -> Reply`.
Messages use one simple shape, converted per provider here:

  {"role": "user", "content": "text"}
  {"role": "assistant", "content": "text" or None, "tool_calls": [ToolCall, ...]}
  {"role": "tool", "tool_call_id": "...", "name": "...", "content": "json text"}

Errors never carry the response body or the key.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from . import settings

TIMEOUT_SECONDS = 30.0
MAX_TOKENS = 1024


MAX_WAIT_SECONDS = 8.0  # a rate limit that clears sooner than this is waited out, once


class ProviderError(Exception):
    """The model could not be reached or answered in a way we cannot read."""


class RateLimited(ProviderError):
    """The provider says too many requests or tokens were used. Carries the wait, if it said."""

    def __init__(self, name: str, retry_after: float | None):
        super().__init__(f"{name} returned status 429.")
        self.retry_after = retry_after


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers.get("retry-after"))
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class Reply:
    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)


class Provider(Protocol):
    name: str

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Reply: ...


def _parse_arguments(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {"_unreadable": str(raw)}
    return value if isinstance(value, dict) else {"_unreadable": str(raw)}


def _post(client: httpx.Client | None, name: str, url: str, headers: dict, body: dict) -> dict:
    owned = client is None
    client = client or httpx.Client(timeout=TIMEOUT_SECONDS)
    try:
        for attempt in (1, 2):
            try:
                response = client.post(url, headers=headers, json=body)
            except httpx.HTTPError:
                raise ProviderError(f"{name} could not be reached.") from None
            if response.status_code != 429:
                break
            wait = _retry_after(response)
            if attempt == 2 or wait is None or wait > MAX_WAIT_SECONDS:
                raise RateLimited(name, wait)
            time.sleep(wait)
    finally:
        if owned:
            client.close()
    if response.status_code >= 400:
        raise ProviderError(f"{name} returned status {response.status_code}.")
    try:
        data = response.json()
    except ValueError:
        raise ProviderError(f"{name} sent a reply that cannot be read.") from None
    if not isinstance(data, dict):
        raise ProviderError(f"{name} sent a reply that cannot be read.")
    return data


def _chat_messages(system: str, messages: list[dict]) -> list[dict]:
    """The OpenAI-style message list that Groq and Cohere both accept."""
    out: list[dict] = [{"role": "system", "content": system}]
    for message in messages:
        if message["role"] == "assistant" and message.get("tool_calls"):
            out.append({
                "role": "assistant", "content": message.get("content"),
                "tool_calls": [{"id": c.id, "type": "function",
                                "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                               for c in message["tool_calls"]]})
        elif message["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": message["tool_call_id"],
                        "content": message["content"]})
        else:
            out.append({"role": message["role"], "content": message["content"]})
    return out


def _function_tools(tools: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {
        "name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
        for t in tools]


def _function_calls(raw_calls) -> list[ToolCall]:
    calls = []
    for raw in raw_calls or []:
        function = raw.get("function", {})
        calls.append(ToolCall(id=str(raw.get("id", "")), name=str(function.get("name", "")),
                              arguments=_parse_arguments(function.get("arguments"))))
    return calls


class GroqProvider:
    name = "groq"
    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None):
        self._key, self._model, self._client = api_key, model, client

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        body = {"model": self._model, "messages": _chat_messages(system, messages),
                "tools": _function_tools(tools), "tool_choice": "auto", "temperature": 0,
                "max_tokens": MAX_TOKENS}
        data = _post(self._client, "Groq", self.URL,
                     {"Authorization": f"Bearer {self._key}"}, body)
        try:
            message = data["choices"][0]["message"]
            return Reply(text=message.get("content") or None,
                         tool_calls=_function_calls(message.get("tool_calls")))
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError("Groq sent a reply that cannot be read.") from None


class CohereProvider:
    name = "cohere"
    URL = "https://api.cohere.com/v2/chat"

    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None):
        self._key, self._model, self._client = api_key, model, client

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        body = {"model": self._model, "messages": _chat_messages(system, messages),
                "tools": _function_tools(tools), "temperature": 0, "max_tokens": MAX_TOKENS}
        data = _post(self._client, "Cohere", self.URL,
                     {"Authorization": f"Bearer {self._key}"}, body)
        try:
            message = data["message"]
            blocks = message.get("content") or []
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text") or None
            return Reply(text=text, tool_calls=_function_calls(message.get("tool_calls")))
        except (KeyError, TypeError, AttributeError):
            raise ProviderError("Cohere sent a reply that cannot be read.") from None


class AnthropicProvider:
    name = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"
    VERSION = "2023-06-01"

    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None):
        self._key, self._model, self._client = api_key, model, client

    @staticmethod
    def _messages(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for message in messages:
            if message["role"] == "assistant" and message.get("tool_calls"):
                blocks = []
                if message.get("content"):
                    blocks.append({"type": "text", "text": message["content"]})
                blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                           for c in message["tool_calls"]]
                out.append({"role": "assistant", "content": blocks})
            elif message["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": message["tool_call_id"],
                         "content": message["content"]}
                last = out[-1] if out else None
                if last and last["role"] == "user" and isinstance(last["content"], list):
                    last["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
            else:
                out.append({"role": message["role"], "content": message["content"]})
        return out

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        body = {"model": self._model, "max_tokens": MAX_TOKENS, "temperature": 0,
                "system": system, "messages": self._messages(messages),
                "tools": [{"name": t["name"], "description": t["description"],
                           "input_schema": t["parameters"]} for t in tools]}
        data = _post(self._client, "Anthropic", self.URL,
                     {"x-api-key": self._key, "anthropic-version": self.VERSION}, body)
        try:
            blocks = data["content"]
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text") or None
            calls = [ToolCall(id=b["id"], name=b["name"], arguments=b.get("input") or {})
                     for b in blocks if b.get("type") == "tool_use"]
            return Reply(text=text, tool_calls=calls)
        except (KeyError, TypeError, AttributeError):
            raise ProviderError("Anthropic sent a reply that cannot be read.") from None


def build_provider() -> Provider | None:
    """The provider the settings choose, or None when its key is missing."""
    name = settings.provider_name()
    key = settings.api_key(name)
    if key is None:
        return None
    adapters = {"groq": GroqProvider, "cohere": CohereProvider, "anthropic": AnthropicProvider}
    return adapters[name](key, settings.model(name))
