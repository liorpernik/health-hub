"""Small helpers that add rows for tests, shared by more than one test file."""

from models import Exercise


def add_exercise(
    db, source_id, name, muscle, mechanic="compound", equipment="barbell", secondary=(), category="strength"
):
    exercise = Exercise(
        source_id=source_id,
        name=name,
        muscle=muscle,
        mechanic=mechanic,
        equipment=equipment,
        secondary_muscles=list(secondary),
        category=category,
    )
    db.add(exercise)
    db.flush()
    return exercise
