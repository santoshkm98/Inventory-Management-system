"""The provider adapters, checked against a fake HTTP server (no network, no keys)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.ai import provider as ai

TOOLS = [{"name": "get_stock", "description": "Stock for one part.",
          "parameters": {"type": "object", "properties": {"item": {"type": "string"}},
                         "required": ["item"]}}]

HISTORY = [
    {"role": "user", "content": "How many MP-1?"},
    {"role": "assistant", "content": None,
     "tool_calls": [ai.ToolCall(id="c1", name="get_stock", arguments={"item": "MP-1"})]},
    {"role": "tool", "tool_call_id": "c1", "name": "get_stock", "content": '{"on_hand": 400}'},
]


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_groq_sends_an_openai_style_request_and_reads_a_tool_call(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {
            "content": None,
            "tool_calls": [{"id": "x1", "type": "function",
                            "function": {"name": "get_stock",
                                         "arguments": "{\"item\": \"MP-2\"}"}}]}}]})

    adapter = ai.GroqProvider(api_key="k-groq", model="m-groq", client=client_for(handler))
    reply = adapter.chat("system text", HISTORY[:1], TOOLS)
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["auth"] == "Bearer k-groq"
    body = seen["body"]
    assert body["model"] == "m-groq"
    assert body["messages"][0] == {"role": "system", "content": "system text"}
    assert body["messages"][1] == {"role": "user", "content": "How many MP-1?"}
    assert body["tools"][0]["type"] == "function"
    assert body["tools"][0]["function"]["name"] == "get_stock"
    assert body["temperature"] == 0
    assert reply.text is None
    assert reply.tool_calls == [ai.ToolCall(id="x1", name="get_stock", arguments={"item": "MP-2"})]


def test_groq_replays_tool_calls_and_results(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "400 on hand."}}]})

    reply = ai.GroqProvider("k", "m", client_for(handler)).chat("s", HISTORY, TOOLS)
    messages = seen["body"]["messages"]
    assert messages[2]["role"] == "assistant"
    assert messages[2]["tool_calls"][0]["function"] == {
        "name": "get_stock", "arguments": json.dumps({"item": "MP-1"})}
    assert messages[3] == {"role": "tool", "tool_call_id": "c1", "content": '{"on_hand": 400}'}
    assert reply.text == "400 on hand."
    assert reply.tool_calls == []


def test_unreadable_tool_arguments_are_passed_on_as_an_error_marker():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "x", "type": "function",
             "function": {"name": "get_stock", "arguments": "{not json"}}]}}]})

    reply = ai.GroqProvider("k", "m", client_for(handler)).chat("s", HISTORY[:1], TOOLS)
    assert reply.tool_calls[0].arguments == {"_unreadable": "{not json"}


def test_cohere_uses_its_own_endpoint_and_reads_text_blocks():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"message": {
            "content": [{"type": "text", "text": "Hello "}, {"type": "text", "text": "there"}]}})

    reply = ai.CohereProvider("k-co", "m-co", client_for(handler)).chat("s", HISTORY[:1], TOOLS)
    assert seen["url"] == "https://api.cohere.com/v2/chat"
    assert seen["auth"] == "Bearer k-co"
    assert seen["body"]["model"] == "m-co"
    assert reply.text == "Hello there"


def test_cohere_reads_a_tool_call():
    def handler(request):
        return httpx.Response(200, json={"message": {"content": [], "tool_calls": [
            {"id": "t9", "type": "function",
             "function": {"name": "get_stock", "arguments": "{\"item\": \"SS-1\"}"}}]}})

    reply = ai.CohereProvider("k", "m", client_for(handler)).chat("s", HISTORY[:1], TOOLS)
    assert reply.text is None
    assert reply.tool_calls == [ai.ToolCall(id="t9", name="get_stock", arguments={"item": "SS-1"})]


def test_anthropic_sends_its_own_format_and_reads_blocks():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-api-key"]
        seen["version"] = request.headers["anthropic-version"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"content": [
            {"type": "text", "text": "Checking."},
            {"type": "tool_use", "id": "tu1", "name": "get_stock", "input": {"item": "MP-3"}}]})

    adapter = ai.AnthropicProvider("k-an", "m-an", client_for(handler))
    reply = adapter.chat("system text", HISTORY[:1], TOOLS)
    body = seen["body"]
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["key"] == "k-an"
    assert seen["version"]
    assert body["system"] == "system text"
    assert body["model"] == "m-an"
    assert body["max_tokens"] > 0
    assert body["tools"][0] == {"name": "get_stock", "description": "Stock for one part.",
                                "input_schema": TOOLS[0]["parameters"]}
    assert reply.text == "Checking."
    assert reply.tool_calls == [ai.ToolCall(id="tu1", name="get_stock",
                                            arguments={"item": "MP-3"})]


def test_anthropic_replays_tool_use_and_groups_results_in_one_user_message():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "ok"}]})

    history = HISTORY + [
        {"role": "assistant", "content": None,
         "tool_calls": [ai.ToolCall("c2", "get_stock", {"item": "A"}),
                        ai.ToolCall("c3", "get_stock", {"item": "B"})]},
        {"role": "tool", "tool_call_id": "c2", "name": "get_stock", "content": "{}"},
        {"role": "tool", "tool_call_id": "c3", "name": "get_stock", "content": "{}"},
    ]
    ai.AnthropicProvider("k", "m", client_for(handler)).chat("s", history, TOOLS)
    messages = seen["body"]["messages"]
    assert messages[1]["role"] == "assistant"
    assert messages[1]["content"] == [
        {"type": "tool_use", "id": "c1", "name": "get_stock", "input": {"item": "MP-1"}}]
    assert messages[2] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "c1", "content": '{"on_hand": 400}'}]}
    assert messages[4]["role"] == "user"
    assert [b["tool_use_id"] for b in messages[4]["content"]] == ["c2", "c3"]


@pytest.mark.parametrize("adapter_class", [ai.GroqProvider, ai.CohereProvider,
                                           ai.AnthropicProvider])
def test_a_failed_call_raises_one_error_that_never_contains_the_key(adapter_class):
    def handler(request):
        return httpx.Response(401, text="bad key secret-key-123")

    adapter = adapter_class("secret-key-123", "m", client_for(handler))
    with pytest.raises(ai.ProviderError) as error:
        adapter.chat("s", HISTORY[:1], TOOLS)
    assert "secret-key-123" not in str(error.value)
    assert "401" in str(error.value)


@pytest.mark.parametrize("adapter_class", [ai.GroqProvider, ai.CohereProvider,
                                           ai.AnthropicProvider])
def test_a_network_failure_raises_the_same_error(adapter_class):
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    with pytest.raises(ai.ProviderError):
        adapter_class("k", "m", client_for(handler)).chat("s", HISTORY[:1], TOOLS)


def test_a_reply_in_an_unexpected_shape_is_an_error():
    def handler(request):
        return httpx.Response(200, json={"surprise": True})

    with pytest.raises(ai.ProviderError):
        ai.GroqProvider("k", "m", client_for(handler)).chat("s", HISTORY[:1], TOOLS)


def test_build_provider_follows_the_settings(monkeypatch):
    monkeypatch.setenv("TEST_MODE", "true")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert ai.build_provider() is None
    monkeypatch.setenv("GROQ_API_KEY", "g")
    assert isinstance(ai.build_provider(), ai.GroqProvider)
    monkeypatch.setenv("TEST_PROVIDER", "cohere")
    monkeypatch.setenv("COHERE_API_KEY", "c")
    assert isinstance(ai.build_provider(), ai.CohereProvider)
    monkeypatch.setenv("TEST_MODE", "false")
    assert ai.build_provider() is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    assert isinstance(ai.build_provider(), ai.AnthropicProvider)


@pytest.mark.parametrize("adapter_class", [ai.GroqProvider, ai.CohereProvider,
                                           ai.AnthropicProvider])
def test_a_rate_limit_is_its_own_error_with_the_wait(adapter_class, monkeypatch):
    monkeypatch.setattr(ai.time, "sleep", lambda seconds: None)

    def handler(request):
        return httpx.Response(429, headers={"retry-after": "42"}, text="slow down secret-key")

    with pytest.raises(ai.RateLimited) as error:
        adapter_class("secret-key", "m", client_for(handler)).chat("s", HISTORY[:1], TOOLS)
    assert error.value.retry_after == 42
    assert "secret-key" not in str(error.value)
    assert isinstance(error.value, ai.ProviderError)


def test_a_short_rate_limit_is_waited_out_once(monkeypatch):
    waits = []
    monkeypatch.setattr(ai.time, "sleep", waits.append)
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "2"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Hello."}}]})

    reply = ai.GroqProvider("k", "m", client_for(handler)).chat("s", HISTORY[:1], TOOLS)
    assert reply.text == "Hello."
    assert waits == [2.0]
    assert len(calls) == 2


def test_a_rate_limit_that_comes_back_is_not_retried_again(monkeypatch):
    monkeypatch.setattr(ai.time, "sleep", lambda seconds: None)
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "1"})

    with pytest.raises(ai.RateLimited):
        ai.GroqProvider("k", "m", client_for(handler)).chat("s", HISTORY[:1], TOOLS)
    assert len(calls) == 2


def test_a_long_or_unstated_wait_is_not_waited_for(monkeypatch):
    waits = []
    monkeypatch.setattr(ai.time, "sleep", waits.append)
    for headers in ({"retry-after": "60"}, {}):
        calls = []

        def handler(request, calls=calls, headers=headers):
            calls.append(1)
            return httpx.Response(429, headers=headers)

        with pytest.raises(ai.RateLimited):
            ai.GroqProvider("k", "m", client_for(handler)).chat("s", HISTORY[:1], TOOLS)
        assert len(calls) == 1
    assert waits == []
