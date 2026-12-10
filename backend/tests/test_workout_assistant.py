import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from assistant import ToolError
from factories import add_exercise
from models import AppUser, Workout, WorkoutExercise
from workout_assistant import TOOLS, ProposeRoutineInput, RoutineIn, check_routine, run_tool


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
