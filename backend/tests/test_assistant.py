import json
from datetime import date
from types import SimpleNamespace

import pytest

from assistant import MAX_ROUNDS, TOOLS, NoAnswer, TooManyRounds, ToolError, run_tool, suggest_meal
from models import FoodItem, FoodSource, LogEntry

DAY = date(2026, 11, 16)


@pytest.fixture
def chicken(db):
    food = FoodItem(
        name="chicken breast",
        kcal_100g=200,
        protein_100g=30,
        carbs_100g=0,
        fat_100g=8,
        source=FoodSource.OPENFOODFACTS,
        user_id=None,
    )
    db.add(food)
    db.flush()
    return food


# ---------- the tool definitions ----------


@pytest.mark.parametrize("tool", TOOLS, ids=[tool["name"] for tool in TOOLS])
def test_every_tool_is_handled(db, user, chicken, tool):
    # Purpose: a tool the model is shown must have a branch in run_tool; adding one without the other fails here.
    example_input = {
        "search_foods": {"query": "chicken"},
        "calc_macros": {"items": [{"food_id": chicken.id, "grams": 100}]},
        "propose_meal": {"text": "High in protein.", "items": [{"food_id": chicken.id, "grams": 100}]},
    }.get(tool["name"], {})

    json.loads(run_tool(tool["name"], example_input, db, user.id, DAY))  # no ToolError, and the result is JSON


# ---------- good calls return JSON text ----------


def test_calc_macros_returns_json(db, user, chicken):
    # Purpose: the result goes back to the model as a string, so it must be JSON with plain numbers.
    out = run_tool("calc_macros", {"items": [{"food_id": chicken.id, "grams": 150}]}, db, user.id, DAY)

    assert json.loads(out) == {"kcal": 300, "protein": 45, "carbs": 0, "fat": 12}


def test_list_results_are_a_json_array(db, user, chicken):
    # Purpose: search_foods returns a list, which needs its own conversion (a list has no model_dump_json).
    out = run_tool("search_foods", {"query": "chicken", "limit": 5}, db, user.id, DAY)

    assert [food["name"] for food in json.loads(out)] == ["chicken breast"]


def test_propose_meal_returns_names_and_the_total(db, user, chicken):
    # Purpose: the final answer carries each food's name from the database (not the model)
    # and the meal's total from calc_macros, so the card shows exactly what Log it will save.
    tool_input = {"text": "High in protein.", "items": [{"food_id": chicken.id, "grams": 150}]}

    out = json.loads(run_tool("propose_meal", tool_input, db, user.id, DAY))

    assert out == {
        "text": "High in protein.",
        "items": [{"food_id": chicken.id, "name": "chicken breast", "grams": 150}],
        "macros": {"kcal": 300, "protein": 45, "carbs": 0, "fat": 12},
    }


def test_propose_meal_rejects_an_unknown_food(db, user):
    # Purpose: a proposed meal is checked like calc_macros, so an invented id goes back to the model.
    with pytest.raises(ToolError, match="Food 999999 not found"):
        run_tool("propose_meal", {"text": "Try this.", "items": [{"food_id": 999999, "grams": 100}]}, db, user.id, DAY)


def test_remaining_uses_the_day_from_the_request(db, user, chicken):
    # Purpose: the day comes from run_tool's argument, not the model; an entry that day is subtracted.
    db.add(LogEntry(user_id=user.id, day=DAY, slot="lunch", food_item_id=chicken.id, amount_g=100))  # 200 kcal
    db.flush()

    out = run_tool("get_remaining_macros", {}, db, user.id, DAY)

    assert json.loads(out)["kcal"] == 2030 - 200


# ---------- problems the model can fix become ToolError ----------


def test_unknown_food_is_a_tool_error(db, user):
    # Purpose: an invented food id goes back to the model with the service's message.
    with pytest.raises(ToolError, match="Food 999999 not found"):
        run_tool("calc_macros", {"items": [{"food_id": 999999, "grams": 100}]}, db, user.id, DAY)


def test_unknown_tool_is_a_tool_error(db, user):
    # Purpose: a tool name we don't have is reported, not an UnboundLocalError.
    with pytest.raises(ToolError, match="Unknown tool: delete_everything"):
        run_tool("delete_everything", {}, db, user.id, DAY)


@pytest.mark.parametrize(
    ("name", "tool_input"),
    [
        ("search_foods", {}),  # query missing
        ("search_foods", {"query": "   "}),  # no words: search_foods would fail on words[0]
        ("search_foods", {"query": "rice", "limit": -1}),  # Postgres rejects a negative LIMIT
        ("get_frequent_foods", {"limit": 500}),
        ("calc_macros", {"items": []}),
        ("calc_macros", {"items": [{"food_id": 1, "grams": 0}]}),
        ("calc_macros", {"items": [{"food_id": 1, "grams": "a lot"}]}),
        ("calc_macros", {"items": [{"grams": 100}]}),  # food_id missing
        ("propose_meal", {"items": [{"food_id": 1, "grams": 100}]}),  # text missing
        ("propose_meal", {"text": "Try this.", "items": []}),
    ],
)
def test_bad_input_is_a_tool_error(db, user, name, tool_input):
    # Purpose: input that breaks the schema is caught before any service runs, with a message for the model.
    with pytest.raises(ToolError, match=f"Invalid input for {name}"):
        run_tool(name, tool_input, db, user.id, DAY)


# ---------- the loop (suggest_meal) with a fake client ----------


class FakeClaude:
    """Stands in for the Anthropic client: returns the scripted responses in order and records each request.

    No test ever calls the real API, so the tests need no key and cost nothing.
    """

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        # Copy the list: suggest_meal keeps appending to it after this call.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)  # IndexError if the loop asks for more than the script has


def tool_use(name, tool_input, id="toolu_1"):
    return SimpleNamespace(type="tool_use", id=id, name=name, input=tool_input)


def text(words):
    return SimpleNamespace(type="text", text=words)


def response(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks))


def last_results(call):
    """The tool_result blocks the loop sent in this request (always the last message)."""
    return call["messages"][-1]["content"]


def test_search_then_propose_returns_the_meal(db, user, chicken):
    # Purpose: the normal path. A tool's result goes back to the model, and propose_meal ends
    # the loop with names from the database and the total from calc_macros.
    fake = FakeClaude([
        response("tool_use", tool_use("search_foods", {"query": "chicken"}, id="toolu_search")),
        response("tool_use", tool_use("propose_meal", {
            "text": "High in protein.", "items": [{"food_id": chicken.id, "grams": 150}],
        })),
    ])

    meal = suggest_meal(fake, db, user.id, "dinner ideas?", DAY)

    assert [(item.name, item.grams) for item in meal.items] == [("chicken breast", 150)]
    assert (meal.macros.kcal, meal.macros.protein) == (300, 45)
    assert meal.text == "High in protein."
    [result] = last_results(fake.calls[1])
    assert result["tool_use_id"] == "toolu_search"
    assert json.loads(result["content"])[0]["name"] == "chicken breast"


def test_request_has_the_day_and_the_tools(db, user):
    # Purpose: the model needs today's date (from the request) and the tool list on every call.
    fake = FakeClaude([response("end_turn", text("Anything works."))])

    suggest_meal(fake, db, user.id, "hi", DAY)

    assert "Today is 2026-11-16." in fake.calls[0]["system"]
    assert fake.calls[0]["tools"] == TOOLS


def test_all_results_of_one_round_go_back_in_one_message(db, user, chicken):
    # Purpose: the API expects every tool_result for a response in a single user message.
    fake = FakeClaude([
        response(
            "tool_use",
            tool_use("get_remaining_macros", {}, id="toolu_a"),
            tool_use("get_frequent_foods", {}, id="toolu_b"),
        ),
        response("end_turn", text("Done.")),
    ])

    suggest_meal(fake, db, user.id, "lunch?", DAY)

    assert [r["tool_use_id"] for r in last_results(fake.calls[1])] == ["toolu_a", "toolu_b"]


def test_a_bad_proposal_goes_back_to_the_model_to_fix(db, user, chicken):
    # Purpose: an invented food id doesn't fail the request; the model sees the error
    # (is_error) and tries again with a real one.
    fake = FakeClaude([
        response("tool_use", tool_use("propose_meal", {"text": "Try this.", "items": [{"food_id": 999999, "grams": 100}]})),
        response("tool_use", tool_use("propose_meal", {"text": "Try this.", "items": [{"food_id": chicken.id, "grams": 100}]})),
    ])

    meal = suggest_meal(fake, db, user.id, "snack?", DAY)

    [error] = last_results(fake.calls[1])
    assert error["is_error"] is True
    assert error["content"] == "Food 999999 not found"
    assert meal.items[0].name == "chicken breast"


def test_words_only_answer_has_no_items(db, user):
    # Purpose: when no meal fits, the model can explain in text; there's nothing to log.
    fake = FakeClaude([response("end_turn", text("You're over your fat target, "), text("so skip the snack."))])

    meal = suggest_meal(fake, db, user.id, "snack?", DAY)

    assert (meal.text, meal.items, meal.macros) == ("You're over your fat target, so skip the snack.", [], None)


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal"])
def test_early_stop_is_no_answer(db, user, stop_reason):
    # Purpose: cut-off or refused text is never passed on as if it were a suggestion.
    fake = FakeClaude([response(stop_reason, text("Try a chicken and r"))])

    with pytest.raises(NoAnswer, match=stop_reason):
        suggest_meal(fake, db, user.id, "dinner?", DAY)


def test_endless_tool_calls_stop_after_max_rounds(db, user):
    # Purpose: a model that never stops calling tools can't loop (and spend) forever.
    fake = FakeClaude([response("tool_use", tool_use("get_remaining_macros", {}))] * MAX_ROUNDS)

    with pytest.raises(TooManyRounds):
        suggest_meal(fake, db, user.id, "dinner?", DAY)

    assert len(fake.calls) == MAX_ROUNDS
