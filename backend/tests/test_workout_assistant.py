import json

import anthropic
import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from ai import get_ai_client
from assistant import ToolError
from factories import add_exercise
from main import app
from models import AppUser, Workout, WorkoutExercise
from assistant import MAX_ROUNDS, NoAnswer, TooManyRounds
from fakes import FakeClaude, last_results, response, text, tool_use
from workout_assistant import (
    MAX_ASSISTANT_TEXT,
    MAX_NOTE_TEXT,
    TOOLS,
    ChatTurn,
    ProposeRoutineInput,
    RoutineIn,
    WorkoutChatReq,
    chat_workout,
    check_routine,
    run_tool,
    to_messages,
)


def line(exercise_id=1, sets=3, min_reps=8, max_reps=12):
    return {"exercise_id": exercise_id, "sets": sets, "min_reps": min_reps, "max_reps": max_reps}


def workout(name="A", workout_id=None, lines=None):
    # `is None`, not `or`: an empty list must stay empty for the "no exercises" test.
    return {"name": name, "workout_id": workout_id, "exercises": [line()] if lines is None else lines}


# ---------- the draft's schemas (no database needed) ----------


def test_a_routine_with_new_and_saved_workouts_is_valid():
    # Purpose: the normal draft: a new workout (no id) next to a change to a saved one.
    routine = RoutineIn.model_validate({"workouts": [workout("A"), workout("B", workout_id=3)]})

    assert [(w.name, w.workout_id) for w in routine.workouts] == [("A", None), ("B", 3)]


def test_several_new_workouts_are_allowed():
    # Purpose: None means "new", so two new workouts aren't counted as a repeated id.
    RoutineIn.model_validate({"workouts": [workout("A"), workout("B"), workout("C")]})


def test_names_are_trimmed_like_a_saved_workout():
    # Purpose: DraftWorkoutIn inherits WorkoutCreate, so " A " becomes "A" just as Save would store it.
    routine = RoutineIn.model_validate({"workouts": [workout(" A ")]})

    assert routine.workouts[0].name == "A"


def test_names_differing_only_in_case_are_allowed():
    # Purpose: same rule as the database's unique index, where "A" and "a" are different names.
    RoutineIn.model_validate({"workouts": [workout("A"), workout("a")]})


@pytest.mark.parametrize(
    ("workouts", "message"),
    [
        ([], "at least 1"),  # nothing to save
        ([workout(name) for name in "ABCDEF"], "at most 5"),  # more workouts than the routine allows
        ([workout("A"), workout("A")], "needs a different name"),  # would be a 409 halfway through Save
        ([workout("A"), workout(" A ")], "needs a different name"),  # the same name once trimmed
        ([workout("A", 3), workout("B", 3)], "only once"),  # two different changes to one saved workout
        ([workout("   ")], "at least 1 character"),  # blank name
        ([workout(lines=[])], "at least 1"),  # a workout with no exercises
        ([workout(lines=[line(i) for i in range(21)])], "at most 20"),
        ([workout(lines=[line(1), line(1)])], "only once in a workout"),  # repeated exercise
        ([workout(lines=[line(min_reps=12, max_reps=8)])], "max_reps can't be less than min_reps"),
        ([workout(lines=[line(sets=0)])], "greater than 0"),
    ],
)
def test_a_bad_draft_is_rejected(workouts, message):
    # Purpose: a draft Save couldn't store is rejected here, with a message the model can act on
    # (run_tool will pass it back as a ToolError).
    with pytest.raises(ValidationError, match=message):
        RoutineIn.model_validate({"workouts": workouts})


@pytest.mark.parametrize("text", ["", "   "])
def test_a_proposal_needs_text(text):
    # Purpose: every proposal comes with a note for the user, never an empty bubble.
    with pytest.raises(ValidationError, match="text"):
        ProposeRoutineInput.model_validate({"text": text, "workouts": [workout()]})


def test_a_proposals_note_has_a_length_limit():
    # Purpose: the note becomes an assistant turn the phone sends back; a capped note can never make that a 422.
    ProposeRoutineInput.model_validate({"text": "x" * MAX_NOTE_TEXT, "workouts": [workout()]})
    with pytest.raises(ValidationError, match=f"at most {MAX_NOTE_TEXT} characters"):
        ProposeRoutineInput.model_validate({"text": "x" * (MAX_NOTE_TEXT + 1), "workouts": [workout()]})


# ---------- check_routine: what only the database can tell ----------


@pytest.fixture
def squat(db):
    return add_exercise(db, "Squat", "Barbell Squat", "quadriceps")


@pytest.fixture
def other_user(db):
    other = AppUser(email="other@example.com", username="other", password_hash="x")
    db.add(other)
    db.flush()
    return other


def add_workout(db, user_id, name):
    saved = Workout(user_id=user_id, name=name)
    db.add(saved)
    db.flush()
    return saved


def check(db, user, *workouts):
    return check_routine(db, user.id, RoutineIn.model_validate({"workouts": list(workouts)}))


def status_of(db, user, *workouts):
    """The HTTP status check_routine raises for this draft."""
    with pytest.raises(HTTPException) as error:
        check(db, user, *workouts)
    return error.value.status_code


def test_the_draft_gets_its_names_and_details_from_the_database(db, user, squat):
    # Purpose: the card shows what Save will store: the exercise's real name and details from the
    # database (the model only sends an id), with the sets, reps and workout name from the draft.
    draft = check(db, user, workout("Legs", lines=[line(squat.id, sets=5, min_reps=5, max_reps=5)]))

    [legs] = draft.workouts
    [squat_line] = legs.exercises
    assert (legs.workout_id, legs.name) == (None, "Legs")
    assert (squat_line.exercise.name, squat_line.exercise.muscle, squat_line.exercise.equipment) == (
        "Barbell Squat",
        "quadriceps",
        "barbell",
    )
    assert (squat_line.sets, squat_line.min_reps, squat_line.max_reps) == (5, 5, 5)


def test_an_unknown_exercise_is_422(db, user, squat):
    # Purpose: an invented exercise id is caught (later: sent back to the model), not a 500.
    assert status_of(db, user, workout("A", lines=[line(squat.id), line(999999)])) == 422


def test_an_unknown_workout_is_404(db, user, squat):
    # Purpose: the model can only change workouts that exist.
    assert status_of(db, user, workout("A", workout_id=999999, lines=[line(squat.id)])) == 404


def test_another_users_workout_is_404(db, user, other_user, squat):
    # Purpose: nobody's draft can change someone else's workout, even with a real id.
    theirs = add_workout(db, other_user.id, "A")

    assert status_of(db, user, workout("A", workout_id=theirs.id, lines=[line(squat.id)])) == 404


def test_a_new_workout_cant_take_a_saved_name(db, user, squat):
    # Purpose: Save would get a 409 for it, so the draft is rejected first.
    add_workout(db, user.id, "A")

    assert status_of(db, user, workout("A", lines=[line(squat.id)])) == 409


def test_renaming_to_another_saved_workouts_name_is_409(db, user, squat):
    # Purpose: renaming 1 to "B" while a saved "B" stays is a clash.
    a = add_workout(db, user.id, "A")
    add_workout(db, user.id, "B")

    assert status_of(db, user, workout("B", workout_id=a.id, lines=[line(squat.id)])) == 409


def test_a_saved_workout_keeps_its_own_name(db, user, squat):
    # Purpose: changing only the exercises of "A" isn't a clash with itself.
    a = add_workout(db, user.id, "A")

    draft = check(db, user, workout("A", workout_id=a.id, lines=[line(squat.id)]))

    assert draft.workouts[0].workout_id == a.id


def test_a_swap_of_names_is_409(db, user, squat):
    # Purpose: Save renames one workout at a time, so "A" -> "B" would hit the still-saved "B" halfway;
    # rejected here so Save never fails in the middle (the model is asked to pick another name).
    a = add_workout(db, user.id, "A")
    b = add_workout(db, user.id, "B")

    a_to_b = workout("B", workout_id=a.id, lines=[line(squat.id)])
    b_to_c = workout("C", workout_id=b.id, lines=[line(squat.id)])

    assert status_of(db, user, a_to_b, b_to_c) == 409


def test_another_users_names_dont_count(db, user, other_user, squat):
    # Purpose: names are unique per user, so another user's "A" doesn't block yours.
    add_workout(db, other_user.id, "A")

    assert check(db, user, workout("A", lines=[line(squat.id)])).workouts[0].name == "A"


# ---------- the tools (run_tool) ----------


def run(db, user, name, tool_input=None):
    """Calls a tool like the loop will, and reads its JSON back."""
    return json.loads(run_tool(name, tool_input or {}, db, user.id))


@pytest.mark.parametrize("tool", TOOLS, ids=[tool["name"] for tool in TOOLS])
def test_every_tool_is_handled(db, user, squat, tool):
    # Purpose: a tool the model is shown must have a branch in run_tool; adding one without the other fails here.
    example_input = {
        "search_exercises": {"query": "squat"},
        "get_replacements": {"exercise_id": squat.id},
        "get_exercise": {"exercise_id": squat.id},
        "propose_routine": {"text": "Legs first.", "workouts": [workout("Legs", lines=[line(squat.id)])]},
    }.get(tool["name"], {})

    run(db, user, tool["name"], example_input)  # no ToolError, and the result is JSON


def test_get_workouts_shows_saved_workouts_in_the_drafts_shape(db, user, other_user, squat):
    # Purpose: the model sees a saved workout exactly as it would propose it (workout_id, name, lines),
    # so changing one means copying it; only your own workouts, and no instructions (tokens).
    legs = add_workout(db, user.id, "Legs")
    db.add(WorkoutExercise(workout_id=legs.id, exercise_id=squat.id, position=1, sets=5, min_reps=5, max_reps=5))
    add_workout(db, other_user.id, "Theirs")
    db.flush()
    db.expire(legs)  # reload its lines from the database

    assert run(db, user, "get_workouts") == [
        {
            "workout_id": legs.id,
            "name": "Legs",
            "exercises": [
                {
                    "exercise": {
                        "id": squat.id,
                        "name": "Barbell Squat",
                        "muscle": "quadriceps",
                        "equipment": "barbell",
                        "mechanic": "compound",
                        "category": "strength",
                    },
                    "sets": 5,
                    "min_reps": 5,
                    "max_reps": 5,
                }
            ],
        }
    ]


def test_search_and_replacements_leave_out_instructions(db, user, squat):
    # Purpose: lists use ExerciseBrief, so a page of results doesn't carry every exercise's instructions.
    add_exercise(db, "FrontSquat", "Front Squat", "quadriceps")

    [found] = run(db, user, "search_exercises", {"query": "front"})
    [replacement] = run(db, user, "get_replacements", {"exercise_id": squat.id})

    assert found["name"] == replacement["name"] == "Front Squat"
    assert "instructions" not in found and "instructions" not in replacement


def test_get_exercise_has_the_instructions(db, user):
    # Purpose: the one tool for "how do I do it?" returns the full exercise.
    plank = add_exercise(db, "Plank", "Plank", "abdominals")
    plank.instructions = "Hold a straight line."
    db.flush()

    assert run(db, user, "get_exercise", {"exercise_id": plank.id})["instructions"] == "Hold a straight line."


def test_propose_routine_returns_the_text_and_the_checked_draft(db, user, squat):
    # Purpose: the final answer: the note for the user plus the draft from check_routine (names from the database).
    proposal = {"text": "Legs first.", "workouts": [workout("Legs", lines=[line(squat.id)])]}

    out = run(db, user, "propose_routine", proposal)

    assert out["text"] == "Legs first."
    assert out["draft"]["workouts"][0]["exercises"][0]["exercise"]["name"] == "Barbell Squat"


def test_a_service_error_goes_to_the_model_with_its_message(db, user, squat):
    # Purpose: check_routine's 409 isn't a failed request; the model gets the message and can pick another name.
    add_workout(db, user.id, "Legs")

    with pytest.raises(ToolError, match='You already have a workout named "Legs"'):
        run(db, user, "propose_routine", {"text": "Hi.", "workouts": [workout("Legs", lines=[line(squat.id)])]})


@pytest.mark.parametrize(
    ("name", "tool_input"),
    [
        ("search_exercises", {"query": "   "}),  # no words
        ("search_exercises", {"muscle": "wings"}),  # not one of the muscles
        ("search_exercises", {"query": "squat", "limit": 100}),
        ("get_exercise", {}),  # exercise_id missing
        ("get_replacements", {"exercise_id": "squat"}),
        ("propose_routine", {"workouts": [workout()]}),  # text missing
        ("propose_routine", {"text": "Hi.", "workouts": [workout("A"), workout("A")]}),  # same name twice
    ],
)
def test_bad_input_is_a_tool_error(db, user, name, tool_input):
    # Purpose: input that breaks the schema is caught before any service runs, with a message for the model.
    with pytest.raises(ToolError, match=f"Invalid input for {name}"):
        run(db, user, name, tool_input)


@pytest.mark.parametrize(
    ("name", "tool_input"),
    [
        ("search_exercises", {}),  # neither query nor muscle: the service's own 422
        ("get_exercise", {"exercise_id": 999999}),
        ("get_replacements", {"exercise_id": 999999}),
    ],
)
def test_a_services_http_error_is_a_tool_error(db, user, name, tool_input):
    # Purpose: a 404 or 422 from a service reaches the model as a message, not a failed request.
    with pytest.raises(ToolError):
        run(db, user, name, tool_input)


def test_unknown_tool_is_a_tool_error(db, user):
    # Purpose: a tool name we don't have is reported, not an UnboundLocalError.
    with pytest.raises(ToolError, match="Unknown tool: check_routine"):
        run(db, user, "check_routine")


# ---------- the chat request (no database needed) ----------


def turns(*roles):
    return [{"role": role, "text": f"{role} {i}"} for i, role in enumerate(roles)]


def test_a_conversation_with_a_draft_is_valid():
    # Purpose: the normal request: alternating turns ending with the user, plus the routine on screen.
    body = WorkoutChatReq.model_validate(
        {"turns": turns("user", "assistant", "user"), "draft": {"workouts": [workout()]}}
    )

    assert [turn.role for turn in body.turns] == ["user", "assistant", "user"]
    assert body.draft.workouts[0].name == "A"


@pytest.mark.parametrize(
    ("roles", "message"),
    [
        ((), "at least 1"),  # nothing to answer
        (("assistant", "user"), "start with the user"),
        (("user", "user"), "alternate"),
        (("user", "assistant"), "last turn must be the user's"),  # Claude would continue its own reply
        (("user", "assistant") * 15 + ("user",), "at most 30"),  # caps the cost of one conversation
    ],
)
def test_turns_in_the_wrong_order_are_rejected(roles, message):
    # Purpose: Claude needs user and assistant to take turns, ending with the user's new message.
    with pytest.raises(ValidationError, match=message):
        WorkoutChatReq.model_validate({"turns": turns(*roles)})


@pytest.mark.parametrize(
    ("turn", "message"),
    [
        ({"role": "system", "text": "hi"}, "'user' or 'assistant'"),  # would be a 400 from Claude, so a 502
        ({"role": "user", "text": "   "}, "String should match pattern"),  # an empty bubble
        ({"role": "user", "text": "x" * 501}, "at most 500 characters"),
        ({"role": "assistant", "text": "x" * 4001}, "at most 4000 characters"),
    ],
)
def test_a_bad_turn_is_rejected(turn, message):
    # Purpose: the per-message limits that keep each request small.
    with pytest.raises(ValidationError, match=message):
        ChatTurn.model_validate(turn)


def test_the_assistants_replies_can_be_longer_than_the_users():
    # Purpose: the model's answers are sent back as the phone got them, so they get their own, larger limit.
    ChatTurn.model_validate({"role": "assistant", "text": "x" * 501})


# ---------- to_messages ----------


def test_turns_become_claude_messages_in_order():
    # Purpose: each turn becomes one message with the same role and text. Without a draft, the last
    # one only gets the reply language.
    body = WorkoutChatReq.model_validate({"turns": turns("user", "assistant", "user")})

    assert to_messages(body.turns, None) == [
        {"role": "user", "content": "user 0"},
        {"role": "assistant", "content": "assistant 1"},
        {"role": "user", "content": "user 2\n\nReply in English."},
    ]


def test_the_last_message_decides_the_reply_language():
    # Purpose: the bug from the manual test. A Hebrew question got an English reply after English
    # turns. The language comes from the user's last message, not the earlier ones.
    body = WorkoutChatReq.model_validate(
        {
            "turns": [
                {"role": "user", "text": "3 days, gym, build muscle"},
                {"role": "assistant", "text": "Here's a routine."},
                {"role": "user", "text": "תוסיף סופרסטים"},
            ]
        }
    )

    messages = to_messages(body.turns, None)

    assert messages[-1]["content"].endswith("Reply in Hebrew.")
    assert "Reply in" not in messages[0]["content"]  # only on the last message


def test_a_number_answer_keeps_the_language_of_the_chat():
    # Purpose: the review's finding. The assistant asks how many days, the user answers '3', and the
    # reply switched to English. A message with no words leaves the language to the user's earlier one.
    body = WorkoutChatReq.model_validate(
        {
            "turns": [
                {"role": "user", "text": "אני רוצה תוכנית לבניית שריר"},
                {"role": "assistant", "text": "How many days a week?"},
                {"role": "user", "text": "3"},
            ]
        }
    )

    messages = to_messages(body.turns, None)

    assert messages[-1]["content"].endswith("Reply in Hebrew.")


def test_the_draft_goes_on_the_last_user_message_with_ids(db, user, squat):
    # Purpose: the model sees the latest routine, with the ids it needs to change it, and only once.
    saved = add_workout(db, user.id, "Legs")
    routine = RoutineIn.model_validate(
        {"workouts": [workout("Legs", saved.id, [line(squat.id, 3, 6, 8)]), workout("Arms", lines=[line(squat.id)])]}
    )
    body = WorkoutChatReq.model_validate({"turns": turns("user", "assistant", "user")})

    messages = to_messages(body.turns, check_routine(db, user.id, routine))

    assert messages[0]["content"] == "user 0"
    assert messages[2]["content"].startswith("user 2\n\n")
    assert f"- Legs (workout_id {saved.id}): [{squat.id}] Barbell Squat 3x6-8" in messages[2]["content"]
    assert f"- Arms (new): [{squat.id}] Barbell Squat 3x8-12" in messages[2]["content"]
    assert messages[2]["content"].endswith("\n\nReply in English.")  # after the draft


# ---------- the loop (chat_workout) with a fake client ----------


def chat(fake, db, user):
    return chat_workout(fake, db, user.id, [{"role": "user", "content": "3 days, gym, build muscle"}])


def test_a_text_answer_leaves_the_draft_unchanged(db, user):
    # Purpose: in a chat, a question back to the user is a normal ending; draft None means "keep what's on screen".
    fake = FakeClaude([response("end_turn", text("How many days a week "), text("can you train?"))])

    reply = chat(fake, db, user)

    assert reply.text == "How many days a week can you train?"
    assert reply.draft is None


def test_the_request_has_the_system_prompt_and_the_tools(db, user):
    # Purpose: every call carries the instructions and the tool list.
    fake = FakeClaude([response("end_turn", text("Hi!"))])

    chat(fake, db, user)

    assert "get_workouts" in fake.calls[0]["system"]
    assert fake.calls[0]["tools"] == TOOLS


def test_search_then_propose_returns_the_draft(db, user, squat):
    # Purpose: the normal path: a tool's result goes back to the model, and propose_routine ends the reply.
    proposal = {"text": "A leg day to start.", "workouts": [workout("Legs", lines=[line(squat.id)])]}
    fake = FakeClaude(
        [
            response("tool_use", tool_use("search_exercises", {"query": "squat"}, id="toolu_search")),
            response("tool_use", tool_use("propose_routine", proposal)),
        ]
    )

    reply = chat(fake, db, user)

    assert reply.text == "A leg day to start."
    assert reply.draft.workouts[0].exercises[0].exercise.name == "Barbell Squat"
    [result] = last_results(fake.calls[1])
    assert result["tool_use_id"] == "toolu_search"
    assert json.loads(result["content"])[0]["name"] == "Barbell Squat"


def test_all_results_of_one_round_go_back_in_one_message(db, user, squat):
    # Purpose: the API expects every tool_result of a response in a single user message.
    fake = FakeClaude(
        [
            response(
                "tool_use",
                tool_use("get_workouts", {}, id="toolu_a"),
                tool_use("search_exercises", {"query": "squat"}, id="toolu_b"),
            ),
            response("end_turn", text("Done.")),
        ]
    )

    chat(fake, db, user)

    assert [r["tool_use_id"] for r in last_results(fake.calls[1])] == ["toolu_a", "toolu_b"]


def test_a_bad_proposal_goes_back_to_the_model_to_fix(db, user, squat):
    # Purpose: a name clash doesn't fail the request; the model sees the error (is_error) and tries again.
    add_workout(db, user.id, "Legs")
    clash = {"text": "Here.", "workouts": [workout("Legs", lines=[line(squat.id)])]}
    fixed = {"text": "Here.", "workouts": [workout("Legs 2", lines=[line(squat.id)])]}
    fake = FakeClaude(
        [
            response("tool_use", tool_use("propose_routine", clash)),
            response("tool_use", tool_use("propose_routine", fixed)),
        ]
    )

    reply = chat(fake, db, user)

    [error] = last_results(fake.calls[1])
    assert error["is_error"] is True
    assert "Legs" in error["content"]
    assert reply.draft.workouts[0].name == "Legs 2"


@pytest.mark.parametrize("blocks", [(), (text("  \n "),)])
def test_an_empty_reply_is_no_answer(db, user, blocks):
    # Purpose: a blank reply would be sent back as a blank turn, and every later message would be a 422.
    fake = FakeClaude([response("end_turn", *blocks)])

    with pytest.raises(NoAnswer):
        chat(fake, db, user)


@pytest.mark.parametrize("length", [MAX_ASSISTANT_TEXT + 1, MAX_ASSISTANT_TEXT + 1000])
def test_a_too_long_reply_is_cut_to_fit_a_turn(db, user, length):
    # Purpose: the reply is sent back as an assistant turn, so it must fit ChatTurn's limit, or the chat is stuck.
    fake = FakeClaude([response("end_turn", text("x" * length))])

    reply = chat(fake, db, user)

    assert len(reply.text) == MAX_ASSISTANT_TEXT
    assert reply.text.endswith("…")
    ChatTurn.model_validate({"role": "assistant", "text": reply.text})  # the phone can send it back


def test_a_reply_at_the_limit_is_not_cut(db, user):
    # Purpose: only replies over the limit are cut; one that fits comes back exactly as written.
    fake = FakeClaude([response("end_turn", text("x" * MAX_ASSISTANT_TEXT))])

    assert chat(fake, db, user).text == "x" * MAX_ASSISTANT_TEXT


def test_a_too_long_note_goes_back_to_the_model_to_shorten(db, user, squat):
    # Purpose: a proposal's note over the limit isn't cut; the model gets a tool error and writes a shorter one.
    workouts = [workout(lines=[line(squat.id)])]
    fake = FakeClaude([
        response("tool_use", tool_use("propose_routine", {"text": "x" * (MAX_NOTE_TEXT + 1), "workouts": workouts})),
        response("tool_use", tool_use("propose_routine", {"text": "Short.", "workouts": workouts})),
    ])

    reply = chat(fake, db, user)

    [error] = last_results(fake.calls[1])
    assert error["is_error"] is True
    assert f"at most {MAX_NOTE_TEXT} characters" in error["content"]
    assert reply.text == "Short."


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_stopping_early_is_no_answer(db, user, stop_reason):
    # Purpose: a refusal or a cut-off reply isn't shown as if it were an answer.
    fake = FakeClaude([response(stop_reason, text("..."))])

    with pytest.raises(NoAnswer):
        chat(fake, db, user)


def test_endless_tool_calls_stop_after_max_rounds(db, user):
    # Purpose: a model that never finishes costs at most MAX_ROUNDS calls.
    fake = FakeClaude([response("tool_use", tool_use("get_workouts", {}))] * MAX_ROUNDS)

    with pytest.raises(TooManyRounds):
        chat(fake, db, user)

    assert len(fake.calls) == MAX_ROUNDS


# ---------- the endpoint: POST /api/assistant/workout ----------


def use_fake_claude(*responses):
    """Makes the route get a FakeClaude instead of the real client (the client fixture clears overrides)."""
    fake = FakeClaude(responses)
    app.dependency_overrides[get_ai_client] = lambda: fake
    return fake


def send(client, body=None):
    return client.post("/api/assistant/workout", json=body or {"turns": turns("user")})


def test_endpoint_returns_the_reply_and_the_draft(client, squat):
    # Purpose: the phone gets the text and the draft with names from the database, as JSON.
    proposal = {"text": "A leg day.", "workouts": [workout("Legs", lines=[line(squat.id, 3, 6, 8)])]}
    use_fake_claude(response("tool_use", tool_use("propose_routine", proposal)))

    res = send(client)

    assert res.status_code == 200
    assert res.json() == {
        "text": "A leg day.",
        "draft": {
            "workouts": [
                {
                    "workout_id": None,
                    "name": "Legs",
                    "exercises": [
                        {
                            "exercise": {
                                "id": squat.id,
                                "name": "Barbell Squat",
                                "muscle": "quadriceps",
                                "equipment": "barbell",
                                "mechanic": "compound",
                                "category": "strength",
                            },
                            "sets": 3,
                            "min_reps": 6,
                            "max_reps": 8,
                        }
                    ],
                }
            ]
        },
    }


def test_a_text_reply_has_no_draft(client):
    # Purpose: null tells the phone to keep the routine it shows.
    use_fake_claude(response("end_turn", text("How many days a week?")))

    assert send(client).json() == {"text": "How many days a week?", "draft": None}


def test_bold_marks_are_removed_from_the_reply(client):
    # Purpose: ** marks are removed from the reply, since the app shows plain text.
    use_fake_claude(response("end_turn", text("- **Quads:** covered twice a week")))

    assert send(client).json()["text"] == "- Quads: covered twice a week"


def test_the_whole_conversation_and_the_draft_reach_claude(client, squat):
    # Purpose: the server remembers nothing, so every turn and the routine on screen must reach the model.
    fake = use_fake_claude(response("end_turn", text("Done.")))
    draft = {"workouts": [workout("Legs", lines=[line(squat.id)])]}
    body = {"turns": turns("user", "assistant", "user"), "draft": draft}

    assert send(client, body).status_code == 200

    messages = fake.calls[0]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert messages[1]["content"] == "assistant 1"
    assert f"- Legs (new): [{squat.id}] Barbell Squat 3x8-12" in messages[2]["content"]


@pytest.mark.parametrize(
    ("make_draft", "status"),
    [
        (lambda squat, other: workout(lines=[line(999999)]), 422),  # an exercise that no longer exists
        (lambda squat, other: workout(workout_id=other.id, lines=[line(squat.id)]), 404),  # someone else's workout
    ],
)
def test_a_stale_or_tampered_draft_never_calls_claude(client, db, squat, other_user, make_draft, status):
    # Purpose: the phone's draft is checked before any paid call, with check_routine's own status.
    others = add_workout(db, other_user.id, "Theirs")
    fake = use_fake_claude()

    res = send(client, {"turns": turns("user"), "draft": {"workouts": [make_draft(squat, others)]}})

    assert res.status_code == status
    assert fake.calls == []


def test_a_draft_whose_new_name_is_now_taken_is_409_and_never_calls_claude(client, db, user, squat):
    # Purpose: e.g. the user saved "Legs" but the draft still has it as new. The phone must write the new
    # workout_id into the draft after saving; with that id, the same name is the workout's own and passes.
    saved = add_workout(db, user.id, "Legs")
    fake = use_fake_claude(response("end_turn", text("Ok.")))

    stale = send(client, {"turns": turns("user"), "draft": {"workouts": [workout("Legs", lines=[line(squat.id)])]}})
    assert stale.status_code == 409
    assert fake.calls == []

    updated = {"workouts": [workout("Legs", saved.id, [line(squat.id)])]}
    assert send(client, {"turns": turns("user"), "draft": updated}).status_code == 200


def test_an_empty_reply_is_422(client):
    # Purpose: the phone shows "try rephrasing" instead of storing a blank bubble that would block the chat.
    use_fake_claude(response("end_turn"))

    assert send(client).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"turns": []},  # nothing to answer
        {"turns": turns("user", "assistant")},  # doesn't end with the user's new message
        {"turns": [{"role": "user", "text": "x" * 501}]},  # too long: every character costs tokens
        {"turns": turns("user"), "draft": {"workouts": []}},  # a draft with no workouts
    ],
)
def test_bad_body_is_422_and_never_calls_claude(client, body):
    # Purpose: FastAPI rejects a bad body before the route runs, so no money is spent on it.
    fake = use_fake_claude()

    res = client.post("/api/assistant/workout", json=body)

    assert res.status_code == 422
    assert fake.calls == []


def test_anthropic_down_is_502(client):
    # Purpose: an outside failure says so instead of crashing (500).
    down = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    use_fake_claude(down)

    res = send(client)

    assert res.status_code == 502
    assert res.json()["detail"] == "The workout assistant is unavailable, try again later"


def test_no_answer_is_422(client):
    # Purpose: a refusal or cut-off answer reaches the phone as a message, not a 500.
    use_fake_claude(response("refusal"))

    assert send(client).status_code == 422


def test_too_many_rounds_is_422(client):
    # Purpose: an endless tool loop ends with a message, not a 500.
    use_fake_claude(*[response("tool_use", tool_use("get_workouts", {}))] * MAX_ROUNDS)

    assert send(client).status_code == 422


def test_endpoint_needs_login(anon_client):
    # Purpose: only logged-in users can use the AI, so strangers can't spend it.
    fake = use_fake_claude()

    assert send(anon_client).status_code == 401
    assert fake.calls == []
