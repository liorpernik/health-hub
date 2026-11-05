import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import SessionLocal
from models import Exercise

URL = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/dist/exercises.json"


def fetch_exercises() -> list[dict]:
    response = requests.get(URL, timeout=30)
    response.raise_for_status()
    return response.json()


def to_exercise_values(exercise: dict) -> dict | None:
    """Turn a free-exercise-db row into our columns, or None to skip it."""
    name = exercise["name"].strip()
    if not name or not exercise["primaryMuscles"]:
        return None
    muscle = exercise["primaryMuscles"][0]
    return {
        "source_id": exercise["id"],
        "name": name,
        "muscle": muscle,
        # A few exercises list their main muscle as secondary too; the CHECK forbids that.
        "secondary_muscles": [m for m in exercise["secondaryMuscles"] if m != muscle],
        "mechanic": exercise["mechanic"],
        "equipment": exercise["equipment"],
        "instructions": "\n".join(exercise["instructions"]),
        "images": exercise["images"],
        "category": exercise["category"],
    }


def import_exercises(db: Session, exercises: list[dict]) -> tuple[int, int, int]:
    """Add or update rows, return counts of added, updated, and skipped."""
    added = updated = skipped = 0
    for exercise in exercises:
        values = to_exercise_values(exercise)
        if not values:
            skipped += 1
            continue
        existing = db.scalar(select(Exercise).where(Exercise.source_id == values["source_id"]))
        if existing:
            for key, value in values.items():
                setattr(existing, key, value)
            updated += 1
        else:
            db.add(Exercise(**values))
            added += 1
    db.commit()
    return added, updated, skipped


def main():
    exercises = fetch_exercises()
    with SessionLocal() as db:
        added, updated, skipped = import_exercises(db, exercises)
    print(f"Added {added}, updated {updated}, skipped {skipped} exercises.")


if __name__ == "__main__":
    main()
