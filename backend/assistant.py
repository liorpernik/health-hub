import json
import re
from datetime import date
from typing import Annotated

from anthropic import Anthropic
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from schemas import Macros, Slot
from services import calc_macros, check_food, get_frequent_foods, get_recipes, get_remaining_macros, search_foods

HEBREW_LETTER = re.compile(r"[\u05d0-\u05ea]")  # א to ת
ENGLISH_WORD = re.compile(r"\b[A-Za-z]{2,}\b")  # 2+ letters, so a unit stuck to a number ('200g') isn't one


def reply_language(messages: list[str]) -> str:
    """Hebrew or English, from the user's messages, newest first; anything else gets English.
    A message with no words ('3', '200g') leaves it to the one before."""
    for text in messages:
        if HEBREW_LETTER.search(text):
            return "Hebrew"
        if ENGLISH_WORD.search(text):
            return "English"
    return "English"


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
    per_100g: Macros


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
    slot: Slot | None = None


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
        "Food names are in Hebrew (most come from the Israeli Ministry of Health database), so always "
        "search in Hebrew, e.g. 'חזה עוף' for chicken breast, 'ביצה' for egg, 'יוגורט' for yogurt. "
        "Use two specific words when you can; names often include the cut, the cooking method and a "
        "brand, so read them before picking one. If nothing matches, try other or fewer words before "
        "deciding a food isn't available. "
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
            items = []
            for item in args.items:
                food = check_food(db, user_id, item.food_id, None)
                items.append(
                    SuggestedItem(
                        food_id=item.food_id,
                        name=food.name,
                        grams=item.grams,
                        per_100g=Macros(
                            kcal=food.kcal_100g, protein=food.protein_100g, carbs=food.carbs_100g, fat=food.fat_100g
                        ),
                    )
                )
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

# One round is one request to Claude; tools called together in one turn share a round. A typical meal
# takes about 4 (remaining + frequent foods, searches, calc_macros, propose_meal), so this leaves room for retries.
MAX_ROUNDS = 10


class NoAnswer(Exception):
    """The model stopped without a usable answer: it refused, or ran out of tokens."""


class TooManyRounds(Exception):
    """The model was still calling tools after MAX_ROUNDS requests."""


def system_prompt(day: date) -> str:
    # Built per request, because the day comes from the request (the user's own "today").
    # Three parts: what a good meal is, how to work, and how to answer. Without the first, the model
    # optimizes the numbers alone (e.g. chicken with cottage cheese, ~1000 kcal in one meal).
    return (
        f"Today is {day}. You suggest one meal for the user, from foods in their food database.\n\n"
        "A good meal:\n"
        "- Is something people in Israel actually eat together: usually a protein, a carb or bread, and "
        "vegetables, with foods that go together (e.g. chicken, rice and salad; eggs, bread and cottage "
        "cheese; tuna in a pita; yogurt with granola and fruit). Never combine foods just to hit the numbers.\n"
        "- Uses normal portion sizes.\n"
        "- Covers only its share of what's left today: about a third of the remaining kcal for a main meal, "
        "less for a snack. Don't try to reach the whole day's targets in one meal.\n"
        "- Prefers foods and recipes the user already eats.\n"
        "- Is named only by what's actually in it. A salad is its vegetables, listed separately (e.g. "
        "cucumber, tomato and a teaspoon of olive oil); never call a single vegetable a salad.\n\n"
        "How to work, dish first:\n"
        "1. Check what's left today and what the user usually eats, both in one turn.\n"
        "2. Pick a real dish for this meal from your own knowledge, then list its ingredients, "
        "including the small ones that add calories, like oil.\n"
        "3. Search the database for every ingredient, all in one turn. The database has thousands of foods, "
        "not only ones the user has logged. If an ingredient isn't there, swap it for a similar one or "
        "pick another dish; don't drop it silently.\n"
        "4. Scale the portions to this meal's share of the day, then verify the meal with calc_macros. "
        "Never invent food IDs.\n\n"
        "Give your final suggestion by calling propose_meal. If no meal fits, say why in plain text instead."
    )


def first_message(body: MealRequest) -> str:
    """The whole chat as one message. The latest feedback is set apart, so done changes aren't redone."""
    lines = [body.request]
    if body.slot is not None:
        lines.insert(0, f"This is for {body.slot}.")
    if body.previous is not None:
        lines.append("You suggested:")
        for item in body.previous.items:
            lines.append(f"{item.grams:g} g {item.name}")
    if body.feedback:
        *earlier, latest = body.feedback
        if earlier:
            # Without a meal on screen (the last answer was words only), they're just earlier wishes.
            lines.append("Already in the meal above:" if body.previous is not None else "Earlier messages:")
            lines.extend(" - " + item for item in earlier)
        lines.append(f"Latest message: {latest}")
    # Newest first: the latest message decides, unless it's only a number.
    lines.append(f"Reply in {reply_language([*reversed(body.feedback), body.request])}.")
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
