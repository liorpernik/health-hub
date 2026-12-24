import json
from datetime import date

import anthropic
import httpx
import pytest

from ai import get_ai_client
from assistant import (
    MAX_ROUNDS,
    TOOLS,
    MealRequest,
    MealSuggestion,
    NoAnswer,
    SuggestedItem,
    TooManyRounds,
    ToolError,
    first_message,
    reply_language,
    run_tool,
    suggest_meal,
)
from fakes import FakeClaude, last_results, response, text, tool_use
from main import app
from models import FoodItem, FoodSource, LogEntry
from schemas import Macros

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
        "items": [
            {
                "food_id": chicken.id,
                "name": "chicken breast",
                "grams": 150,
                "per_100g": {"kcal": 200, "protein": 30, "carbs": 0, "fat": 8},  # for the card's live total
            }
        ],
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
    invented = {"text": "Try this.", "items": [{"food_id": 999999, "grams": 100}]}
    real = {"text": "Try this.", "items": [{"food_id": chicken.id, "grams": 100}]}
    fake = FakeClaude([
        response("tool_use", tool_use("propose_meal", invented)),
        response("tool_use", tool_use("propose_meal", real)),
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


def test_bold_marks_are_removed_from_the_reply(db, user):
    # Purpose: ** marks are removed from the reply, since the app shows plain text.
    fake = FakeClaude([response("end_turn", text("**Skip** the snack."))])

    meal = suggest_meal(fake, db, user.id, "snack?", DAY)

    assert meal.text == "Skip the snack."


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


# ---------- the endpoint: POST /api/assistant/meal ----------


def use_fake_claude(*responses):
    """Makes the route get a FakeClaude instead of the real client (the client fixture clears overrides)."""
    fake = FakeClaude(responses)
    app.dependency_overrides[get_ai_client] = lambda: fake
    return fake


def ask(client, request="dinner ideas?", day="2026-11-16"):
    return client.post("/api/assistant/meal", json={"request": request, "day": day})


def test_endpoint_returns_the_suggestion(client, db, chicken):
    # Purpose: the phone gets names, grams and the total as JSON, and the route uses the day from the body.
    fake = use_fake_claude(response("tool_use", tool_use("propose_meal", {
        "text": "High in protein.", "items": [{"food_id": chicken.id, "grams": 150}],
    })))

    res = ask(client)

    assert res.status_code == 200
    assert res.json() == {
        "text": "High in protein.",
        "items": [
            {
                "food_id": chicken.id,
                "name": "chicken breast",
                "grams": 150,
                "per_100g": {"kcal": 200, "protein": 30, "carbs": 0, "fat": 8},  # for the card's live total
            }
        ],
        "macros": {"kcal": 300, "protein": 45, "carbs": 0, "fat": 12},
    }
    assert "Today is 2026-11-16." in fake.calls[0]["system"]


@pytest.mark.parametrize(
    "body",
    [
        {"request": "dinner?"},  # day missing: the server must not guess the user's today
        {"request": "dinner?", "day": "tomorrow"},
        {"request": "   ", "day": "2026-11-16"},  # nothing to ask
        {"request": "x" * 201, "day": "2026-11-16"},  # too long: every character costs tokens
    ],
)
def test_bad_body_is_422_and_never_calls_claude(client, body):
    # Purpose: FastAPI rejects a bad body before the route runs, so no money is spent on it.
    fake = use_fake_claude()

    res = client.post("/api/assistant/meal", json=body)

    assert res.status_code == 422
    assert fake.calls == []


def test_anthropic_down_is_502(client):
    # Purpose: an outside failure says so instead of crashing (500).
    down = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    use_fake_claude(down)

    res = ask(client)

    assert res.status_code == 502
    assert res.json()["detail"] == "The meal assistant is unavailable, try again later"


def test_no_answer_is_422(client):
    # Purpose: a refusal or cut-off answer reaches the phone as a message, not a 500.
    use_fake_claude(response("refusal"))

    assert ask(client).status_code == 422


def test_too_many_rounds_is_422(client):
    # Purpose: an endless tool loop ends with a message, not a 500.
    use_fake_claude(*[response("tool_use", tool_use("get_remaining_macros", {}))] * MAX_ROUNDS)

    assert ask(client).status_code == 422


def test_endpoint_needs_login(anon_client):
    # Purpose: only logged-in users can use the AI, so strangers can't spend the key.
    fake = use_fake_claude()

    assert ask(anon_client).status_code == 401
    assert fake.calls == []


# ---------- feedback: "not chicken" ----------

CHICKEN_AND_RICE = MealSuggestion(
    text="High in protein.",
    items=[
        SuggestedItem(
            food_id=1, name="chicken breast", grams=150, per_100g=Macros(kcal=200, protein=30, carbs=0, fat=8)
        ),
        SuggestedItem(
            food_id=2, name="white rice", grams=200.5, per_100g=Macros(kcal=130, protein=2.5, carbs=28, fat=0.5)
        ),
    ],
    macros=None,
)


def test_first_message_without_previous_is_the_request_and_the_language():
    # Purpose: the first ask goes to the model exactly as typed, plus which language to answer in.
    assert first_message(MealRequest(request="dinner ideas?", day=DAY)) == "dinner ideas?\nReply in English."


def test_first_message_sets_the_latest_feedback_apart_from_the_done_ones():
    # Purpose: the bug from the manual test. With every change listed alike, the model applied
    # "less rice" again on each turn (200 g of rice became 45 g). Older changes are marked as already
    # in the meal on screen, and only the latest one is to be applied.
    body = MealRequest(
        request="dinner ideas?",
        day=DAY,
        previous=CHICKEN_AND_RICE,
        feedback=["not chicken", "less rice", "make it bigger"],
    )

    assert first_message(body).splitlines() == [
        "dinner ideas?",
        "You suggested:",
        "150 g chicken breast",  # names and grams, readable, never food ids
        "200.5 g white rice",
        "Already in the meal above:",
        " - not chicken",  # oldest first
        " - less rice",
        "Latest message: make it bigger",
        "Reply in English.",
    ]


def test_first_message_with_one_feedback_has_no_done_list():
    # Purpose: nothing is "already in the meal" yet, so the heading isn't printed empty.
    body = MealRequest(request="dinner ideas?", day=DAY, previous=CHICKEN_AND_RICE, feedback=["not chicken"])

    message = first_message(body)

    assert "Already in the meal above" not in message
    assert "Latest message: not chicken" in message


def test_first_message_keeps_feedback_without_previous():
    # Purpose: after a words-only answer there's no meal on screen, so older feedback is only earlier
    # wishes, not "already in the meal". "dinner, not chicken" still makes sense, so nothing is dropped.
    body = MealRequest(request="dinner ideas?", day=DAY, feedback=["not chicken", "with rice"])

    message = first_message(body)

    assert "Earlier messages:\n - not chicken" in message
    assert "Already in the meal above" not in message
    assert "Latest message: with rice" in message


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("ארוחת ערב עשירה בחלבון", "Hebrew"),
        ("a high protein dinner", "English"),
        ("משו קל עם טונה and rice", "Hebrew"),  # mixed: Hebrew, like the meal's food names
        ("500 kcal!", "English"),
        ("500", "English"),  # nothing to go by: English
        ("хочу завтрак с яйцами", "English"),  # only Hebrew and English are supported
    ],
)
def test_reply_language_is_hebrew_when_the_text_has_hebrew(text, language):
    # Purpose: the reply language is decided in code, because the prompt rule alone didn't hold.
    assert reply_language([text]) == language


@pytest.mark.parametrize("answer", ["500", "200g", "3!"])
def test_a_message_with_only_numbers_keeps_the_earlier_language(answer):
    # Purpose: the review's finding. A Hebrew chat answered with '500' switched to English, because
    # only the latest message counted. A message with no words now leaves it to the one before.
    assert reply_language([answer, "ארוחת ערב עשירה בחלבון"]) == "Hebrew"
    assert reply_language([answer, "a high protein dinner"]) == "English"


def test_first_message_keeps_hebrew_when_the_feedback_is_a_number():
    # Purpose: the same, through the meal assistant's message: the request decides when the
    # only feedback is a number.
    body = MealRequest(request="ארוחת ערב עשירה בחלבון", day=DAY, feedback=["500"])

    assert first_message(body).endswith("Reply in Hebrew.")


def test_first_message_answers_in_the_latest_messages_language():
    # Purpose: the bug from the manual test. An English "add an omelette" after a Hebrew request got
    # a Hebrew reply. The latest feedback decides, not the request.
    body = MealRequest(request="ארוחת בוקר בלי ביצים", day=DAY, previous=CHICKEN_AND_RICE, feedback=["add an omelette"])

    assert first_message(body).endswith("Reply in English.")


def test_endpoint_sends_the_feedback_to_the_model(client, db):
    # Purpose: the phone's previous suggestion and feedback reach Claude in the first message.
    fake = use_fake_claude(response("end_turn", text("How about salmon?")))
    body = {
        "request": "dinner ideas?",
        "day": "2026-11-16",
        "previous": CHICKEN_AND_RICE.model_dump(mode="json"),
        "feedback": ["not chicken"],
    }

    res = client.post("/api/assistant/meal", json=body)

    assert res.status_code == 200
    first = fake.calls[0]["messages"][0]["content"]
    assert "150 g chicken breast" in first and "not chicken" in first


@pytest.mark.parametrize(
    "feedback",
    [
        ["   "],  # blank
        ["x" * 201],  # too long
        ["a", "b", "c", "d", "e", "f"],  # more than 5: each one costs tokens on every try
    ],
)
def test_bad_feedback_is_422_and_never_calls_claude(client, feedback):
    # Purpose: each feedback item follows the same rules as the request, and the list has a limit.
    fake = use_fake_claude()

    res = client.post("/api/assistant/meal", json={"request": "dinner?", "day": "2026-11-16", "feedback": feedback})

    assert res.status_code == 422
    assert fake.calls == []


# ---------- slot: which meal is being planned ----------


def test_first_message_starts_with_the_slot():
    # Purpose: the model reads which meal it's planning before the request, so it can size it
    # (a main meal is about a third of what's left, a snack less) and pick fitting foods.
    message = first_message(MealRequest(request="something light", day=DAY, slot="dinner"))

    assert message.splitlines()[0] == "This is for dinner."
    assert "something light" in message


def test_first_message_without_slot_has_no_slot_line():
    # Purpose: slot is optional; without it the message starts with the request, as before.
    assert first_message(MealRequest(request="something light", day=DAY)).splitlines()[0] == "something light"


def test_endpoint_sends_the_slot_to_the_model(client):
    # Purpose: the slot from the phone reaches Claude's first message.
    fake = use_fake_claude(response("end_turn", text("Try oatmeal.")))

    res = client.post("/api/assistant/meal", json={"request": "ideas?", "day": "2026-11-16", "slot": "breakfast"})

    assert res.status_code == 200
    assert fake.calls[0]["messages"][0]["content"].startswith("This is for breakfast.")


def test_unknown_slot_is_422_and_never_calls_claude(client):
    # Purpose: only the four slots log_entry allows, so a meal can't be planned for a slot it can't be logged in.
    fake = use_fake_claude()

    res = client.post("/api/assistant/meal", json={"request": "ideas?", "day": "2026-11-16", "slot": "brunch"})

    assert res.status_code == 422
    assert fake.calls == []
