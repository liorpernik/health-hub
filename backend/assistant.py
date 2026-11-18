import json
from datetime import date
from typing import Annotated

from anthropic import Anthropic
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from schemas import Macros
from services import calc_macros, check_food, get_frequent_foods, get_recipes, get_remaining_macros, search_foods


class ToolError(Exception):
    """Something the model can fix: an unknown tool, bad input, or a food it may not use.
    The loop sends the message back to the model (is_error) instead of failing the request."""


# ---------- Tool's input ----------


class NoInput(BaseModel):
    pass


class LimitInput(BaseModel):
    limit: int = Field(10, ge=1, le=50, description="Maximum number of foods to return.")


class SearchFoodsInput(LimitInput):
    query: str = Field(
        pattern=r"\S",  # at least one non-space character, or there are no words to search
        description="One or more words from the food's name, e.g. 'greek yogurt'.",
    )


class MealItem(BaseModel):
    food_id: int = Field(description="ID of the food.")
    grams: float = Field(gt=0, description="Amount in grams.")


class CalcMacrosInput(BaseModel):
    items: list[MealItem] = Field(min_length=1, description="The foods and how much of each.")


class ProposeMealInput(CalcMacrosInput):
    text: str = Field(pattern=r"\S", description="One or two sentences for the user on why this meal fits.")


# ---------- The request and answer ----------


class SuggestedItem(BaseModel):
    food_id: int  # for the app's Log it / Save as recipe buttons; not shown to the user
    name: str  # from the database, never from the model, so what's shown is what gets logged
    grams: float


class MealSuggestion(BaseModel):
    text: str
    items: list[SuggestedItem]  # empty when the model answered in words only
    macros: Macros | None  # the whole meal's total, from calc_macros; None when there are no items


UserText = Annotated[str, Field(max_length=200, pattern=r"\S")]  # typed by the user: not blank, not huge


class MealRequest(BaseModel):
    request: UserText
    day: date
    feedback: list[UserText] = Field(default_factory=list, max_length=5)
    previous: MealSuggestion | None = None


def tool(name: str, description: str, input_model: type[BaseModel]) -> dict:
    """One tool definition in the shape the Claude API expects."""
    return {"name": name, "description": description, "input_schema": input_model.model_json_schema()}


TOOLS = [
    tool(
        "get_recipes",
        "List the user's saved recipes, sorted by name. Archived recipes are not included. "
        "Use it when the user mentions a recipe by name or asks what recipes they have.",
        NoInput,
    ),
    tool(
        "search_foods",
        "Search the user's own foods and shared foods by name. A food matches only if "
        "its name has every word of the query, in any order. The user's own foods come "
        "first, then names starting with the first word, then shorter names. "
        "Use this to find a food_id before calling calc_macros.",
        SearchFoodsInput,
    ),
    tool(
        "get_remaining_macros",
        "Get how much protein, carbs, fat and kcal the user can still eat today: "
        "their daily targets minus what they've logged. A negative value means "
        "they're over the target.",
        NoInput,
    ),
    tool(
        "calc_macros",
        "Add up the protein, carbs, fat and kcal for foods in given gram amounts, "
        "without logging anything. Always call this to verify a meal's totals before suggesting it; "
        "never add up macros yourself. "
        "Each food_id must come from search_foods or get_frequent_foods.",
        CalcMacrosInput,
    ),
    tool(
        "get_frequent_foods",
        "Get the foods the user logged most often in the last 30 days, most frequent first. "
        "Use it to suggest foods they usually eat.",
        LimitInput,
    ),
    tool(
        "propose_meal",
        "Give the user your final meal suggestion. Call it once, when you have a meal; "
        "it ends the conversation. The app shows each food's name and amount and the meal's "
        "total macros, so don't repeat them in the text. "
        "Each food_id must come from search_foods or get_frequent_foods.",
        ProposeMealInput,
    ),
]

# ---------- Running a tool call ----------


def to_json(result: BaseModel | list[BaseModel]) -> str:
    if isinstance(result, list):
        return json.dumps([item.model_dump(mode="json") for item in result])
    return result.model_dump_json()


def run_tool(name: str, tool_input: dict, db: Session, user_id: int, day: date) -> str:
    """Runs one tool call from the model and returns the result as JSON text.
    Raises ToolError for anything the model can fix; any other exception is a real bug and raises as usual.
    """
    try:
        if name == "get_remaining_macros":
            result = get_remaining_macros(db, user_id, day)
        elif name == "get_frequent_foods":
            args = LimitInput.model_validate(tool_input)
            result = get_frequent_foods(db, user_id, day, args.limit)
        elif name == "search_foods":
            args = SearchFoodsInput.model_validate(tool_input)
            result = search_foods(db, user_id, args.query, args.limit)
        elif name == "get_recipes":
            result = get_recipes(db, user_id)
        elif name == "calc_macros":
            args = CalcMacrosInput.model_validate(tool_input)
            result = calc_macros(db, user_id, [item.model_dump() for item in args.items])
        elif name == "propose_meal":
            args = ProposeMealInput.model_validate(tool_input)
            total = calc_macros(db, user_id, [item.model_dump() for item in args.items])  # checks every food
            items = [
                SuggestedItem(
                    food_id=item.food_id, name=check_food(db, user_id, item.food_id, None).name, grams=item.grams
                )
                for item in args.items
            ]
            result = MealSuggestion(text=args.text, items=items, macros=total)
        else:
            raise ToolError(f"Unknown tool: {name}")
    except ValidationError as error:
        # Pydantic's message names the field and the problem, e.g. "items.0.grams: Input should be greater than 0".
        raise ToolError(f"Invalid input for {name}: {error}") from error
    except HTTPException as error:
        # A service's own check
        raise ToolError(str(error.detail)) from error
    return to_json(result)


# ---------- The loop ----------

MAX_ROUNDS = 6


class NoAnswer(Exception):
    """The model stopped without a usable answer: it refused, or ran out of tokens."""


class TooManyRounds(Exception):
    """The model was still calling tools after MAX_ROUNDS requests."""


def system_prompt(day: date) -> str:
    # Built per request, because the day comes from the request (the user's own "today").
    return (
        f"Today is {day}. Suggest meals that fit the user's remaining calories and macros. "
        "Prefer foods and recipes they already eat. "
        "Always verify a meal with calc_macros before suggesting it. Never invent food IDs. "
        "Give your final suggestion by calling propose_meal. If no meal fits, say why in plain text instead."
    )


def first_message(body: MealRequest) -> str:
    lines = [body.request]
    if body.previous is not None:
        lines.append("You suggested:")
        for item in body.previous.items:
            lines.append(f"{item.grams:g} g {item.name}")
    if body.feedback:
        lines.append("The user's feedback, oldest first:")
        for item in body.feedback:
            lines.append(" - " + item)
    return "\n".join(lines)


def suggest_meal(client: Anthropic, db: Session, user_id: int, request: str, day: date) -> MealSuggestion:
    messages = [{"role": "user", "content": request}]
    for _ in range(MAX_ROUNDS):
        resp = client.messages.create(
            model="claude-haiku-5-5",
            max_tokens=16000,
            system=system_prompt(day),
            tools=TOOLS,
            messages=messages,
        )
        if resp.stop_reason == "end_turn":
            text = "".join(b.text for b in resp.content if b.type == "text")
            return MealSuggestion(text=text, items=[], macros=None)
        if resp.stop_reason != "tool_use":
            # refusal or max_tokens
            raise NoAnswer(f"The assistant stopped early ({resp.stop_reason}).")

        messages.append({"role": "assistant", "content": resp.content})  # all of it, thinking blocks too
        results = []
        for b in resp.content:
            if b.type != "tool_use":
                continue
            try:
                out = run_tool(b.name, b.input, db, user_id, day)
                if b.name == "propose_meal":
                    # A valid final answer
                    return MealSuggestion.model_validate_json(out)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
            except ToolError as e:  # only what the model can fix
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": str(e), "is_error": True})
        messages.append({"role": "user", "content": results})

    raise TooManyRounds(f"No answer after {MAX_ROUNDS} rounds of tool calls.")
