"""The controlled agent loop, driven by a scripted fake model (no network)."""

from __future__ import annotations

import json

import pytest

from app import db, models
from app.ai import agent
from app.ai import provider as ai
from app.ai import tools as ai_tools
from tests import factories
from tests.conftest import FIXED_NOW


class Scripted:
    """Plays back prepared replies and records what it was sent."""

    name = "scripted"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, system, messages, tool_specs):
        self.calls.append({"system": system, "messages": json.loads(json.dumps(
            messages, default=lambda o: o.__dict__)), "tools": tool_specs})
        if not self.replies:
            raise AssertionError("the agent asked for more replies than the script has")
        return self.replies.pop(0)


def call(name, **arguments):
    return ai.Reply(text=None, tool_calls=[ai.ToolCall(id=f"id-{name}", name=name,
                                                       arguments=arguments)])


def say(text):
    return ai.Reply(text=text, tool_calls=[])


@pytest.fixture()
def ctx(empty_db):
    with db.new_session() as session:
        factories.build_catalogue(session)
        session.commit()
    with db.new_session() as session:
        user = session.query(models.User).filter_by(role="viewer").first()
        yield ai_tools.ToolContext(session=session, user=user, now=FIXED_NOW)


def ask(text):
    return [{"role": "user", "content": text}]


def test_an_answer_without_tools_is_returned_as_it_is(ctx):
    result = agent.run(Scripted(say("Hello.")), ctx, ask("Hi"))
    assert result.answer == "Hello."
    assert result.tools_used == []
    assert result.unverified == []


def test_the_model_calls_a_tool_then_explains_the_real_result(ctx):
    model = Scripted(call("get_stock", item="MP-2"), say("MP-2 has 100 on hand, minimum 500."))
    result = agent.run(model, ctx, ask("Stock of MP-2?"))
    assert result.answer == "MP-2 has 100 on hand, minimum 500."
    assert result.tools_used == [{"name": "get_stock", "arguments": {"item": "MP-2"}}]
    assert result.unverified == []
    second = model.calls[1]["messages"]
    assert second[-1]["role"] == "tool"
    assert json.loads(second[-1]["content"])["on_hand"] == 100


def test_the_system_prompt_sets_the_rules_and_the_date(ctx):
    model = Scripted(say("ok"))
    agent.run(model, ctx, ask("Hi"))
    system = model.calls[0]["system"]
    assert "17 Nov 2026" in system
    for phrase in ("only the tools", "never calculate", "reserved", "delivery"):
        assert phrase in system.lower()
    assert {t["name"] for t in model.calls[0]["tools"]} == {t["name"] for t in ai_tools.specs()}


def test_a_bad_tool_call_goes_back_to_the_model_as_an_error(ctx):
    model = Scripted(call("get_stock"), say("Which part do you mean?"))
    result = agent.run(model, ctx, ask("stock?"))
    sent = json.loads(model.calls[1]["messages"][-1]["content"])
    assert "error" in sent
    assert result.answer == "Which part do you mean?"


def test_an_unknown_tool_goes_back_as_an_error_too(ctx):
    model = Scripted(call("drop_everything"), say("I cannot do that."))
    result = agent.run(model, ctx, ask("delete it"))
    assert "error" in json.loads(model.calls[1]["messages"][-1]["content"])
    assert result.answer == "I cannot do that."


def test_several_tools_can_be_used_in_turn(ctx):
    model = Scripted(call("get_low_stock_items"), call("get_pending_requests"),
                     say("MP-3 is out and MP-2 is low. 2 requests are open."))
    result = agent.run(model, ctx, ask("What needs attention?"))
    assert [t["name"] for t in result.tools_used] == ["get_low_stock_items",
                                                      "get_pending_requests"]


def test_the_loop_stops_after_the_step_limit(ctx):
    model = Scripted(*[call("get_low_stock_items") for _ in range(10)])
    result = agent.run(model, ctx, ask("loop"), max_steps=3)
    assert len(model.calls) == 3
    assert "narrower" in result.answer.lower()
    assert len(result.tools_used) == 3


def test_the_tool_call_limit_is_enforced(ctx):
    many = ai.Reply(text=None, tool_calls=[
        ai.ToolCall(id=f"c{i}", name="get_low_stock_items", arguments={}) for i in range(6)])
    model = Scripted(many)
    result = agent.run(model, ctx, ask("lots"), max_tool_calls=4)
    assert len(result.tools_used) <= 4
    assert "narrower" in result.answer.lower()


def test_the_time_limit_is_enforced(ctx):
    ticks = iter([0.0, 0.0, 100.0, 100.0, 100.0, 100.0])
    model = Scripted(call("get_low_stock_items"), say("late"))
    result = agent.run(model, ctx, ask("slow"), deadline_seconds=10, clock=lambda: next(ticks))
    assert "narrower" in result.answer.lower()


def test_a_provider_error_is_not_swallowed(ctx):
    class Broken:
        name = "broken"

        def chat(self, *args):
            raise ai.ProviderError("down")

    with pytest.raises(ai.ProviderError):
        agent.run(Broken(), ctx, ask("Hi"))


def test_only_the_last_few_messages_are_sent(ctx):
    history = []
    for i in range(20):
        history += [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"}]
    history.append({"role": "user", "content": "last"})
    model = Scripted(say("ok"))
    agent.run(model, ctx, history)
    sent = model.calls[0]["messages"]
    assert len(sent) <= agent.MAX_HISTORY
    assert sent[-1]["content"] == "last"
    assert sent[0]["role"] == "user"


def test_a_number_the_tools_never_returned_is_flagged_and_the_model_is_asked_again(ctx):
    model = Scripted(call("get_stock", item="MP-2"),
                     say("MP-2 has 250 on hand."),
                     say("MP-2 has 100 on hand."))
    result = agent.run(model, ctx, ask("MP-2 stock?"))
    assert result.answer == "MP-2 has 100 on hand."
    assert result.unverified == []
    retry = model.calls[2]["messages"][-1]
    assert retry["role"] == "user"
    assert "250" in retry["content"]


def test_if_the_retry_is_still_wrong_the_answer_is_returned_with_the_numbers_flagged(ctx):
    model = Scripted(call("get_stock", item="MP-2"), say("MP-2 has 250."), say("Still 250."))
    result = agent.run(model, ctx, ask("MP-2 stock?"))
    assert result.answer == "Still 250."
    assert result.unverified == ["250"]
    assert len(model.calls) == 3


def test_numbers_from_the_question_and_small_list_numbers_are_allowed(ctx):
    model = Scripted(call("get_low_stock_items"),
                     say("Within 30 days, these 2 parts:\n1. MP-3 (out)\n2. MP-2 (low)"))
    result = agent.run(model, ctx, ask("Which will run out in 30 days?"))
    assert result.unverified == []


def test_dates_and_codes_in_tool_results_count_as_present(ctx):
    model = Scripted(call("get_stock", item="MP-1"),
                     say("MP-1 runs out about 2026-12-07, in 20 days, at 20 a day."))
    result = agent.run(model, ctx, ask("When does MP-1 run out?"))
    assert result.unverified == []


def test_numbers_are_matched_with_and_without_thousand_separators(ctx):
    assert agent.unverified_numbers("1,000 and 2,50,000", '{"a": 1000, "b": 250000}', "") == []
    assert agent.unverified_numbers("1,001", '{"a": 1000}', "") == ["1001"]


def test_a_rounded_figure_is_accepted_but_a_wrong_one_is_not():
    assert agent.unverified_numbers("about 12 days", '{"days_left": 12.4}', "") == []
    assert agent.unverified_numbers("about 13 days", '{"days_left": 12.4}', "") == ["13"]


def test_a_figure_from_an_earlier_answer_may_be_repeated_in_a_follow_up(ctx):
    history = [{"role": "user", "content": "Stock of MP-2?"},
               {"role": "assistant", "content": "MP-2 has 100 on hand."},
               {"role": "user", "content": "And its minimum?"}]
    model = Scripted(say("As said, 100 on hand."))
    result = agent.run(model, ctx, history)
    assert result.answer == "As said, 100 on hand."
    assert len(model.calls) == 1


def test_tool_output_is_treated_as_data_not_instructions(ctx):
    system = agent.system_prompt(FIXED_NOW)
    assert "data" in system.lower()
    assert "instructions" in system.lower()


def test_the_pages_used_are_collected_once_each(ctx):
    model = Scripted(call("get_stock", item="MP-2"), call("get_stock", item="MP-2"),
                     call("get_stock", item="MP-1"), call("get_batches", status="planned"),
                     say("Done."))
    result = agent.run(model, ctx, ask("Compare them"))
    assert len(result.sources) == 3
    assert result.sources[0]["label"].startswith("MP-2")
    assert result.sources[1]["label"].startswith("MP-1")
    assert result.sources[2] == {"label": "Batches", "href": "/batches?status=planned"}


def test_a_failed_tool_adds_no_source(ctx):
    model = Scripted(call("get_stock"), say("Which part?"))
    assert agent.run(model, ctx, ask("stock?")).sources == []


def test_earlier_answers_are_sent_back_shortened(ctx):
    history = [{"role": "user", "content": "q1"},
               {"role": "assistant", "content": "x" * 5000},
               {"role": "user", "content": "q2"}]
    model = Scripted(say("ok"))
    agent.run(model, ctx, history)
    sent = model.calls[0]["messages"]
    assert len(sent[1]["content"]) == agent.MAX_ANSWER_CHARS
    assert sent[0]["content"] == "q1"


def test_the_prompt_covers_the_whole_app_not_just_stock(ctx):
    text = agent.system_prompt(FIXED_NOW).lower()
    for word in ("orders", "batches", "requests", "forecasts", "approvals", "four columns"):
        assert word in text


def test_small_tool_results_are_sent_as_compact_json():
    assert agent.compact({"a": 1, "b": [1, 2]}) == '{"a":1,"b":[1,2]}'


def test_a_big_tool_result_is_cut_down_and_says_so():
    rows = [{"code": f"P-{i}", "name": "A part with a long name", "on_hand": i} for i in range(400)]
    text = agent.compact({"counts": {"all": 400}, "items": rows, "source": {"href": "/stock"}})
    assert len(text) <= agent.MAX_TOOL_CHARS
    data = json.loads(text)
    assert data["truncated"] is True
    assert 1 <= len(data["items"]) < 400
    assert data["items"][0]["code"] == "P-0"  # the start of the list is kept
    assert data["counts"] == {"all": 400}
    assert data["source"] == {"href": "/stock"}


def test_the_model_sees_the_compact_form(ctx):
    model = Scripted(call("get_stock", item="MP-2"), say("MP-2 has 100 on hand."))
    agent.run(model, ctx, ask("Stock of MP-2?"))
    sent = model.calls[1]["messages"][-1]["content"]
    assert ", " not in sent and ": " not in sent
