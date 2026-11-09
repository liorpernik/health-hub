import base64
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from sqlalchemy import func, select

from ai import get_ai_client
from main import MAX_LABEL_PHOTO_BYTES, app
from models import FoodItem
from schemas import LabelReading

PHOTO = b"pretend these are the bytes of a JPEG"

# A typical Israeli label: per 100 g, no name printed.
PER_100G = LabelReading(readable=True, per="100g", kcal=60, protein=3.2, carbs=4.7, fat=3)


class FakeAi:
    """Stands in for the Anthropic client: returns `reading` (or raises it) and records each call.

    No test ever calls the real API, so the tests need no key and cost nothing.
    """

    def __init__(self):
        self.reading = PER_100G
        self.calls = []
        self.messages = SimpleNamespace(parse=self.parse)

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.reading, Exception):
            raise self.reading
        return SimpleNamespace(parsed_output=self.reading)


@pytest.fixture
def ai():
    fake = FakeAi()
    app.dependency_overrides[get_ai_client] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_ai_client, None)


def scan(client, photo=PHOTO, content_type="image/jpeg"):
    return client.post("/api/foods/label-scan", files={"photo": ("label.jpg", photo, content_type)})


def test_per_100g_label_is_returned_as_is_and_not_saved(client, db, ai):
    # Purpose: per-100 g numbers go straight into the draft, and scanning never creates a food.
    response = scan(client)

    assert response.status_code == 200
    assert response.json() == {
        "name": "", "brand": None, "barcode": None, "serving_g": None,
        "kcal_100g": 60, "protein_100g": 3.2, "carbs_100g": 4.7, "fat_100g": 3,
    }
    assert db.scalar(select(func.count()).select_from(FoodItem)) == 0


def test_photo_is_sent_to_the_ai_as_a_base64_image(client, ai):
    # Purpose: the model gets the actual picture (base64 in an image block), with its type, and our schema.
    scan(client, content_type="image/png")

    [call] = ai.calls
    image = call["messages"][0]["content"][0]
    assert image["source"] == {"type": "base64", "media_type": "image/png", "data": base64.b64encode(PHOTO).decode()}
    assert call["output_format"] is LabelReading


def test_per_serving_label_is_converted_to_per_100g(client, ai):
    # Purpose: per-serving values become per 100 g (value × 100 / serving_g), rounded to 0.1,
    # and the serving size is kept for the form.
    ai.reading = LabelReading(
        readable=True, name="Greek yogurt", brand="Danone", per="serving", serving_g=150,
        kcal=120, protein=9, carbs=13.5, fat=2.5,
    )

    body = scan(client).json()

    assert (body["name"], body["brand"], body["serving_g"]) == ("Greek yogurt", "Danone", 150)
    assert (body["kcal_100g"], body["protein_100g"], body["carbs_100g"], body["fat_100g"]) == (80, 6, 9, 1.7)


@pytest.mark.parametrize(
    "reading",
    [
        pytest.param(None, id="refused"),
        pytest.param(LabelReading(readable=False), id="unreadable"),
        pytest.param(LabelReading(readable=True, per="100g", kcal=60, protein=3, carbs=None, fat=3), id="missing-number"),
        pytest.param(LabelReading(readable=True, per="serving", kcal=60, protein=3, carbs=5, fat=3), id="no-serving-size"),
        pytest.param(
            LabelReading(readable=True, per="serving", serving_g=0, kcal=60, protein=3, carbs=5, fat=3), id="zero-serving"
        ),
        pytest.param(LabelReading(readable=True, per="100g", kcal=1500, protein=3, carbs=5, fat=3), id="impossible-kcal"),
    ],
)
def test_unusable_reading_is_422(client, db, ai, reading):
    # Purpose: anything that isn't a clear, sensible label gives a message to retry, never guessed numbers.
    ai.reading = reading

    response = scan(client)

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_ai_unavailable_is_502(client, ai):
    # Purpose: when Anthropic is down or rejects the call, the app says so instead of crashing (500).
    ai.reading = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))

    assert scan(client).status_code == 502


def test_non_image_is_415_without_calling_the_ai(client, ai):
    # Purpose: only photos are sent to the AI (which is paid per call).
    response = scan(client, photo=b"%PDF-1.7", content_type="application/pdf")

    assert response.status_code == 415
    assert ai.calls == []


def test_photo_over_5mb_is_413_without_calling_the_ai(client, ai):
    # Purpose: a huge photo is refused before it is read or sent.
    response = scan(client, photo=b"x" * (MAX_LABEL_PHOTO_BYTES + 1))

    assert response.status_code == 413
    assert ai.calls == []


def test_label_scan_needs_login(anon_client, ai):
    # Purpose: only logged-in users can use the AI, so strangers can't spend the key.
    assert scan(anon_client).status_code == 401
    assert ai.calls == []
