from typing import Literal

from anthropic import Anthropic
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy.orm import Session

from assistant import (
    MAX_ROUNDS,
    NoAnswer,
    NoInput,
    ReplyText,
    TooManyRounds,
    ToolError,
    reply_language,
    to_json,
    tool,
)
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


MAX_NOTE_TEXT = 500  # the note with a proposal: "one or two sentences", with room to spare


class ProposeRoutineInput(RoutineIn):
    text: str = Field(
        pattern=r"\S",
        max_length=MAX_NOTE_TEXT,  # longer is a ToolError, so the model shortens it and tries again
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
    workouts: list[DraftWorkout]


class WorkoutChatReply(BaseModel):
    text: ReplyText  # without ** marks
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
        "search_exercises, get_replacements or get_workouts. Call it alone, as your last call, and put "
        "everything you want to tell the user in text: it ends your turn, and the app shows the workouts.",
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


# ---------- The conversation ----------

MAX_USER_TEXT = 500  # what the user types; the phone's input box has the same limit
MAX_ASSISTANT_TEXT = 4000  # the model's replies are longer, and the phone sends them back as it got them


class ChatTurn(BaseModel):
    """One bubble of the chat, as the phone keeps it. Tool calls aren't kept: the draft carries what they found."""

    role: Literal["user", "assistant"]
    text: str = Field(pattern=r"\S", max_length=MAX_ASSISTANT_TEXT)

    @model_validator(mode="after")
    def user_text_is_short(self) -> "ChatTurn":
        if self.role == "user" and len(self.text) > MAX_USER_TEXT:
            raise ValueError(f"a message can be at most {MAX_USER_TEXT} characters")
        return self


class WorkoutChatReq(BaseModel):
    """The whole conversation so far and the routine on screen: the server remembers nothing between messages."""

    turns: list[ChatTurn] = Field(min_length=1, max_length=30)  # caps the cost of one conversation
    draft: RoutineIn | None = None  # None until the assistant proposes a routine

    @field_validator("turns")
    @classmethod
    def user_and_assistant_take_turns(cls, turns: list[ChatTurn]) -> list[ChatTurn]:
        for i, turn in enumerate(turns):
            expected = "user" if i % 2 == 0 else "assistant"
            if turn.role != expected:
                raise ValueError("turns must start with the user and alternate between user and assistant")
        # Ending on the assistant would make Claude continue that reply instead of answering the user.
        if turns[-1].role != "user":
            raise ValueError("the last turn must be the user's new message")
        return turns


def draft_text(draft: RoutineDraft) -> str:
    """The routine draft as readable lines with ids, e.g. "- A (workout_id 3): [12] Barbell Squat 3x6-8, ..."."""
    lines = ["The routine on the user's screen now (not saved yet):"]
    for workout in draft.workouts:
        label = "new" if workout.workout_id is None else f"workout_id {workout.workout_id}"
        exercises = ", ".join(
            f"[{line.exercise.id}] {line.exercise.name} {line.sets}x{line.min_reps}-{line.max_reps}"
            for line in workout.exercises
        )
        lines.append(f"- {workout.name} ({label}): {exercises}")
    return "\n".join(lines)


def to_messages(turns: list[ChatTurn], draft: RoutineDraft | None) -> list[dict]:
    """The phone's turns as Claude messages. The draft and the reply language go on the last one only."""
    messages = [{"role": turn.role, "content": turn.text} for turn in turns]
    language = reply_language([turn.text for turn in reversed(turns) if turn.role == "user"])  # newest first
    if draft is not None:
        messages[-1]["content"] += "\n\n" + draft_text(draft)
    messages[-1]["content"] += f"\n\nReply in {language}."
    return messages


def system_prompt() -> str:
    return (
        "You are a friendly gym coach in a health app. You chat with the user to plan their workout routine, "
        "and keep helping with questions and changes until they save it.\n\n"
        "How to work:\n"
        "- If you don't know the user's goal, days per week, equipment or experience, ask. "
        "Ask one or two short questions at a time, not a long form.\n"
        "- Call get_workouts before changing or adding to the routine, so you know what the user already has.\n"
        "- When you describe the saved workouts, mention only exercises that get_workouts returned, by the "
        "names it gave. Don't guess what a workout contains.\n"
        "- Use only exercise ids that came from a tool. Never make up exercises or ids.\n"
        "- Whenever the routine changes, call propose_routine. Include every workout that is new or "
        "different from what's saved, including unsaved changes from your earlier proposals, because a new "
        "proposal replaces the previous one. Saved workouts you leave out stay as they are.\n"
        "- Change only what the user asked for. Keep workout names exactly as they are, in their language, "
        "unless the user asks to rename one. If a proposal replaces most of a saved workout, say which "
        "one, so they can ask for a new workout instead.\n"
        "- When nothing changes (a question, an explanation), answer in plain text.\n\n"
        "A good routine, unless the user asks for something else: every major muscle is trained during the "
        "week, compound lifts come first, each workout has 4 to 8 exercises, and the sets and reps match "
        "the goal (e.g. 3-5 x 4-6 for strength, 3-4 x 8-12 for muscle).\n\n"
        "Limits: a proposal holds at most 5 workouts, each with 1 to 20 exercises. A week has 7 days. If the "
        "user wants more training days than 5 workouts cover, say so, and suggest repeating workouts across "
        "the week (e.g. A, B, A, B, A) instead of more workouts.\n\n"
        "Safety:\n"
        "- For chest pain, fainting or trouble breathing, don't plan a workout. Tell them to stop "
        "exercising and see a doctor before training again, and to call emergency services (101 in "
        "Israel) if it's happening now or gets worse.\n"
        "- For joint or muscle pain, offer exercises that load the area less, and suggest a doctor or "
        "physiotherapist if it continues.\n\n"
        "What the app can't do:\n"
        "- It doesn't record sessions, so don't offer to track workouts, weights or progress, and don't "
        "estimate calories burned.\n"
        "- You can't delete workouts. Tell the user to open the workout, tap Edit, then Delete workout. "
        "Write the button names in English, as the app shows them, even in a Hebrew reply.\n"
        "- It saves only exercises, sets and reps. If you suggest supersets or rest times, say they "
        "won't be saved.\n"
        "- Nothing is saved until the user taps 'Save routine', so describe changes as suggestions.\n\n"
        "How to write:\n"
        "- Keep replies short: the user reads them on a phone. Don't list the exercises again; the app "
        "shows them on a card.\n"
        "- Describe the routine only by what's on the card. Don't claim how often a muscle is trained (e.g. "
        "'every muscle twice a week') unless it's true for every muscle on the card.\n"
        "- Write plain text, not Markdown: no ** or #. Simple '- ' lists are fine.\n"
        "- Write in the language the user's last message names at its end ('Reply in …'). In Hebrew:\n"
        "  - Address the user in the plural, which is gender-neutral (תרצו, עצרו, פנו לרופא), never in the "
        "masculine or feminine singular.\n"
        "  - Write exercise names in English, exactly as the card and the tools show them (e.g. 'Leg Press'), "
        "not translated or spelled in Hebrew letters.\n"
        "  - Don't mix Hebrew and English inside one word.\n"
    )


def chat_workout(client: Anthropic, db: Session, user_id: int, messages: list[dict]) -> WorkoutChatReply:
    """One assistant reply to the conversation in messages (from to_messages).
    Each round, the model may call tools; it ends with plain text (draft unchanged) or a valid propose_routine.
    """
    for _ in range(MAX_ROUNDS):
        resp = client.messages.create(
            model="claude-haiku-5-5",
            max_tokens=16000,
            system=system_prompt(),
            tools=TOOLS,
            messages=messages,
        )
        if resp.stop_reason == "end_turn":
            # A question or an explanation.
            text = "".join(b.text for b in resp.content if b.type == "text").strip()
            if not text:
                # A blank reply would break the next send.
                raise NoAnswer("The assistant ended without saying anything.")
            if len(text) > MAX_ASSISTANT_TEXT:
                # ChatTurn rejects text over MAX_ASSISTANT_TEXT. Cut the extra text.
                text = text[: MAX_ASSISTANT_TEXT - 1] + "…"
            return WorkoutChatReply(text=text, draft=None)  # the model didn't change the draft this turn
        if resp.stop_reason != "tool_use":
            # refusal or max_tokens
            raise NoAnswer(f"The assistant stopped early ({resp.stop_reason}).")

        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for b in resp.content:
            if b.type != "tool_use":
                continue
            try:
                out = run_tool(b.name, b.input, db, user_id)
                if b.name == "propose_routine":
                    # A valid final answer
                    return WorkoutChatReply.model_validate_json(out)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
            except ToolError as e:  # only what the model can fix
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": str(e), "is_error": True})
        messages.append({"role": "user", "content": results})

    raise TooManyRounds(f"No answer after {MAX_ROUNDS} rounds of tool calls.")
