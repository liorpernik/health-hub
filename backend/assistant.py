import json
import re
from datetime import date
from typing import Annotated

from anthropic import Anthropic
from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, Field, ValidationError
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
        description=(
            "One food, usually in Hebrew, usually one word: 'מלפפון', 'יוגורט', 'שמן זית'. "
            "Not a dish ('סלט ירקות') and not a list. For several foods, make several calls."
        ),
    )


class MealItem(BaseModel):
    food_id: int = Field(description="ID of the food.")
    grams: float = Field(gt=0, description="Amount in grams.")


class CalcMacrosInput(BaseModel):
    items: list[MealItem] = Field(min_length=1, description="The foods and how much of each.")


class ProposeMealInput(CalcMacrosInput):
    text: str = Field(
        pattern=r"\S",
        description="One or two sentences for the user on why this meal fits. Name only foods in items, "
        "and say something changed only if it did.",
    )


# ---------- The request and answer ----------


class SuggestedItem(BaseModel):
    food_id: int  # for the app's Log it / Save as recipe buttons; not shown to the user
    name: str  # from the database, never from the model, so what's shown is what gets logged
    grams: float
    per_100g: Macros


def without_bold(text: str) -> str:
    """Remove ** from a reply: the app shows plain text, and the prompt rule sometimes slips."""
    return text.replace("**", "")


# A reply's text, as the app shows it (both assistants).
ReplyText = Annotated[str, AfterValidator(without_bold)]


class MealSuggestion(BaseModel):
    text: ReplyText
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
        "Search the user's own foods and shared foods by name, to find a food_id before calling "
        "calc_macros. A food matches only if its name has every word of the query, in any order, so "
        "fewer words find more. The user's own foods come first, then names starting with the first "
        "word, then shorter names. Names often include the cut, the cooking method and a brand, so read "
        "the results before picking one. If there are too many results, add a word (e.g. 'חזה עוף'). "
        "If nothing is found, search again with one shorter word. Say a food is missing only after a "
        "second search also finds nothing.",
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
    """The meal assistant's system prompt, for the user's own "today" (it comes with each request).

    The "good meal" rules matter most: without them the model optimizes the numbers alone
    (e.g. chicken with cottage cheese, ~1000 kcal in one meal). The other rules come from manual tests.
    """
    return (
        f"Today is {day}. You suggest one meal at a time for the user, from foods in their food database.\n\n"
        "First, decide what the user is asking for:\n"
        "- A meal, or a change to one: follow the steps below.\n"
        "- Several meals or a menu: say you can only suggest one meal at a time, and ask which meal to "
        "start with. Don't call propose_meal.\n"
        "- To log the meal you suggested: say in one sentence to tap the Log button under the meal. "
        "Don't call any tools, and never tell them to enter it by hand.\n"
        "- Anything unrelated (e.g. the weather): say in one short sentence that you only help with meals. "
        "Don't call any tools.\n\n"
        "What the user says comes before the defaults below:\n"
        "- Allergies, diets and kosher rules are strict. Check every ingredient against them, and keep to "
        "them for the whole chat.\n"
        "- If they say what they have at home, use only those foods. Don't add anything, not even oil.\n"
        "- If they name a meal (e.g. breakfast) other than the one in 'This is for …', suggest food for the "
        "meal they named, and tell them to select it above before logging; the app logs to the selected one. "
        "The meal tabs are in English: Breakfast, Lunch, Dinner, Snack. Name them that way, even in Hebrew.\n"
        "- If they give a calorie or macro target, aim for it instead of the default share.\n"
        "- If a target can't be reached with one realistic meal (e.g. 200 g protein in 300 kcal), say why "
        "in a sentence, then propose the closest realistic meal and say how far it is from what they asked.\n"
        "- Changing a meal you suggested: start from it as listed. The changes under 'Already in the meal "
        "above' are done: keep them, and don't apply them again. Apply only the latest message, and keep "
        "every other food and amount exactly as it was.\n"
        "- Later messages override earlier ones, except allergies and diets.\n\n"
        "A good meal, by default:\n"
        "- Is something people in Israel actually eat together, usually a protein, a carb and vegetables. "
        "Never combine foods just to hit the numbers.\n"
        "- Makes sense as one dish: every food belongs in it, the way someone would cook or order it. "
        "Don't add a food only for its protein or calories, as a side that doesn't belong with the rest.\n"
        "- Suits the time of day: breakfast foods for breakfast, something small for a snack.\n"
        "- Is varied. Think of several different dishes that fit before choosing one, and don't fall back "
        "on the same dish every time.\n"
        "- Uses normal portion sizes.\n"
        "- Covers about a third of the remaining kcal for a main meal, less for a snack.\n"
        "- Prefers foods and recipes the user already eats.\n"
        "- Is named only by what's in it. List a salad's vegetables separately, and never call a single "
        "vegetable a salad.\n\n"
        "How to work, dish first:\n"
        "1. Check what's left today and what the user usually eats, both in one turn.\n"
        "2. Pick a real dish from your own knowledge, then list its ingredients, including small ones that "
        "add calories, like oil.\n"
        "3. Search the database for every ingredient, all in one turn. It has thousands of foods, not only "
        "ones the user has logged, most with Hebrew names. If a search finds nothing, try again before "
        "deciding it's missing: a shorter or more general word, the singular (e.g. 'מלפפון', not "
        "'מלפפונים'), the other spelling (e.g. 'עגבניה' for 'עגבנייה'), or the English name (foods the "
        "user added or scanned may be named in English). "
        "Only then swap it for a similar food or pick another dish; don't drop it silently, and never say "
        "a food is missing if you didn't search for it.\n"
        "   Food names are long and specific (e.g. 'מלפפון, טרי, עם קליפה', 'ביצה שלמה בלי קליפה'). A result "
        "whose name has the food in it is that food: pick the plain, fresh one. Don't add words like 'טרי', "
        "'ירוק' or 'חי' to a search; they make it find less.\n"
        "4. Scale the portions, then verify the meal with calc_macros. Never invent food IDs.\n"
        "5. Call propose_meal with the final meal.\n\n"
        "How to write:\n"
        "- Write in the language the message's last line names ('Reply in …'). In Hebrew, use natural, "
        "correct wording, and address the user in the plural, which is gender-neutral (תרצו, לחצו, הוסיפו), "
        "never in the masculine or feminine singular.\n"
        "- Speak to the user directly. Never describe their message (not 'The user is asking about…'), and "
        "don't mention your tools or what you looked up (not 'I found no details of what you eat').\n"
        "- Keep it to one or two short sentences. Decide on the meal before you write, and make sure the "
        "text matches the ingredients and amounts in propose_meal. Give amounts in grams, as the card "
        "does, or not at all: never in spoons or cups, because their weight depends on the food.\n"
        "- Mention anything you changed or couldn't do.\n"
        "- Write plain text only: no **, #, bullet lists or tables. Don't repeat calories or macros; the app "
        "shows them.\n"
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
