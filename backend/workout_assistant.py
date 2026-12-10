from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from assistant import NoInput, ToolError, to_json, tool
from models import Exercise
from schemas import ExerciseCategory, ExerciseOut, Muscle, WorkoutCreate, WorkoutOut
from services import (
    check_exercises,
    check_name_free,
    find_exercise,
    get_own_workout,
    get_replacements,
    list_workouts,
    search_exercises,
)

# ---------- Tool inputs ----------


class SearchExercisesInput(BaseModel):
    query: str | None = Field(
        default=None, pattern=r"\S", description="Words from the exercise's English name, e.g. 'bench press'."
    )
    muscle: Muscle | None = Field(default=None, description="The main muscle the exercise trains.")
    limit: int = Field(default=20, ge=1, le=30, description="Maximum number of results to return.")


class ExerciseIdInput(BaseModel):
    exercise_id: int = Field(description="The ID of the exercise.")


class DraftWorkoutIn(WorkoutCreate):
    """One workout of the draft: WorkoutCreate's rules (name, 1-20 exercises, no repeats), so Save won't reject it."""

    workout_id: int | None = Field(
        default=None, description="If present, the ID of the workout to update instead of creating a new one."
    )


class RoutineIn(BaseModel):
    workouts: list[DraftWorkoutIn] = Field(
        max_length=5,
        min_length=1,
        description="The workouts in the routine. Each one is a new workout or an update to an existing one.",
    )

    @field_validator("workouts")
    @classmethod
    def unique_names(cls, workouts: list[DraftWorkoutIn]) -> list[DraftWorkoutIn]:
        # Exact names, like the database's unique index ("A" and "a" are different).
        names = [workout.name for workout in workouts]
        if len(names) != len(set(names)):
            raise ValueError("each workout in the routine needs a different name")
        return workouts

    @field_validator("workouts")
    @classmethod
    def unique_workout_ids(cls, workouts: list[DraftWorkoutIn]) -> list[DraftWorkoutIn]:
        # New workouts (None) don't count: a routine can have several.
        ids = [workout.workout_id for workout in workouts if workout.workout_id is not None]
        if len(ids) != len(set(ids)):
            raise ValueError("a saved workout can appear only once in the routine")
        return workouts


class ProposeRoutineInput(RoutineIn):
    text: str = Field(
        pattern=r"\S",
        description="One or two sentences for the user on what you built or changed and why. "
        "The app shows the workouts, so don't list them.",
    )


# ---------- What the assistant returns ----------


class ExerciseBrief(BaseModel):
    """An exercise without its instructions and photos, so lists stay small for the model."""

    model_config = ConfigDict(from_attributes=True)  # built from Exercise rows

    id: int
    name: str
    muscle: Muscle
    equipment: str | None
    mechanic: str | None
    category: ExerciseCategory


class DraftLine(BaseModel):
    exercise: ExerciseBrief
    sets: int
    min_reps: int
    max_reps: int


class DraftWorkout(BaseModel):
    workout_id: int | None  # None: a new workout
    name: str
    exercises: list[DraftLine]


class RoutineDraft(BaseModel):
    workouts: list[DraftWorkout]  # same field name as RoutineIn, which the phone sends back


class WorkoutChatReply(BaseModel):
    text: str
    draft: RoutineDraft | None  # None: the draft didn't change this turn (e.g. the model asked a question)


# ---------- Checking a draft ----------


def check_routine(db: Session, user_id: int, routine: RoutineIn) -> RoutineDraft:
    """Check a draft against the database, so Save won't fail on it, and return it with names from the database.
    Raises 422 for an unknown exercise, 404 for a workout that isn't yours, 409 for a name you already use.
    """
    for workout in routine.workouts:
        # Every exercise exists; otherwise ExerciseBrief.model_validate(None) below would be a 500.
        check_exercises(db, workout.exercises)

        # A change to a saved workout must be to one of the user's own workouts
        if workout.workout_id is not None:
            get_own_workout(db, user_id, workout.workout_id)

        # The name isn't used by any of your other saved workouts
        check_name_free(db, user_id, workout.name, workout.workout_id)

    # Build the draft to return.
    draft_workouts = []
    for workout in routine.workouts:
        draft_lines = []
        for line in workout.exercises:
            exercise = db.get(Exercise, line.exercise_id)
            brief = ExerciseBrief.model_validate(exercise)
            draft_lines.append(
                DraftLine(exercise=brief, sets=line.sets, min_reps=line.min_reps, max_reps=line.max_reps)
            )
        draft_workouts.append(DraftWorkout(workout_id=workout.workout_id, name=workout.name, exercises=draft_lines))

    return RoutineDraft(workouts=draft_workouts)


# ---------- Tools ----------


def to_draft_workout(workout: WorkoutOut) -> DraftWorkout:
    """A saved workout in the draft's shape, so the model sees saved and proposed workouts the same way."""
    return DraftWorkout(
        workout_id=workout.id,
        name=workout.name,
        exercises=[
            DraftLine(
                exercise=ExerciseBrief.model_validate(line.exercise),
                sets=line.sets,
                min_reps=line.min_reps,
                max_reps=line.max_reps,
            )
            for line in workout.exercises
        ],
    )


def to_briefs(exercises: list[ExerciseOut]) -> list[ExerciseBrief]:
    """Without instructions and photos: a list of full exercises would cost many tokens."""
    return [ExerciseBrief.model_validate(exercise) for exercise in exercises]


TOOLS = [
    tool(
        "get_workouts",
        "Get the user's saved workouts, in creation order, with each one's workout_id. "
        "Call it before changing or adding to the routine, so you know what the user already has.",
        NoInput,
    ),
    tool(
        "search_exercises",
        "Search the exercise library by name, by main muscle, or both (at least one is needed). "
        "Names are in English. Searching by muscle alone lists strength and compound exercises first. "
        "Use it to find an exercise_id before proposing a routine.",
        SearchExercisesInput,
    ),
    tool(
        "get_replacements",
        "Get exercises that train the same main muscle in the same category as the given one, the most "
        "similar first. Use it when the user wants to swap an exercise, e.g. for other equipment.",
        ExerciseIdInput,
    ),
    tool(
        "get_exercise",
        "Get one exercise's full details: secondary muscles and step-by-step instructions. "
        "Use it when the user asks how to do an exercise or what it trains.",
        ExerciseIdInput,
    ),
    tool(
        "propose_routine",
        "Show the user a new or changed routine. Call it whenever the routine changes, with every workout "
        "the routine should have after the change (workouts you leave out stay as they are). Give workout_id "
        "for a saved workout you change, and leave it out for a new one. Each exercise_id must come from "
        "search_exercises, get_replacements or get_workouts. It ends your turn; the app shows the workouts.",
        ProposeRoutineInput,
    ),
]


def run_tool(name: str, tool_input: dict, db: Session, user_id: int) -> str:
    """Runs one tool call from the model and returns the result as JSON text.
    Raises ToolError for anything the model can fix; any other exception is a real bug and raises as usual.
    """
    try:
        if name == "get_workouts":
            result = [to_draft_workout(workout) for workout in list_workouts(db, user_id)]
        elif name == "search_exercises":
            args = SearchExercisesInput.model_validate(tool_input)
            result = to_briefs(search_exercises(db, args.query, args.muscle, args.limit))
        elif name == "get_replacements":
            args = ExerciseIdInput.model_validate(tool_input)
            result = to_briefs(get_replacements(db, args.exercise_id, limit=10))
        elif name == "get_exercise":
            args = ExerciseIdInput.model_validate(tool_input)
            result = ExerciseOut.model_validate(find_exercise(db, args.exercise_id))  # a row, so convert it
        elif name == "propose_routine":
            args = ProposeRoutineInput.model_validate(tool_input)
            result = WorkoutChatReply(text=args.text, draft=check_routine(db, user_id, args))
        else:
            raise ToolError(f"Unknown tool: {name}")
    except ValidationError as error:
        # Pydantic's message names the field and the problem, e.g. "workouts.0.exercises: List should have ...".
        raise ToolError(f"Invalid input for {name}: {error}") from error
    except HTTPException as error:
        # A service's own check, e.g. 'You already have a workout named "A"'.
        raise ToolError(str(error.detail)) from error
    return to_json(result)
