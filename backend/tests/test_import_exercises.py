import pytest
from sqlalchemy import select

from import_exercises import import_exercises, to_exercise_values
from models import Exercise


def library_exercise(
    id="Barbell_Bench_Press_-_Medium_Grip",
    name="Barbell Bench Press - Medium Grip",
    category="strength",
    primary=("chest",),
    secondary=("shoulders", "triceps"),
    mechanic="compound",
    equipment="barbell",
):
    # A row shaped like free-exercise-db's exercises.json: muscles and steps are lists.
    return {
        "id": id,
        "name": name,
        "force": "push",
        "level": "beginner",
        "mechanic": mechanic,
        "equipment": equipment,
        "primaryMuscles": list(primary),
        "secondaryMuscles": list(secondary),
        "instructions": ["Lie back on a flat bench.", "Lower the bar to your chest."],
        "category": category,
        "images": [f"{id}/0.jpg", f"{id}/1.jpg"],
    }


# to_exercise_values


def test_exercise_values_map_to_our_columns():
    # Purpose: each library field lands in the right column; the first primary muscle becomes
    # `muscle`, and the steps are joined into one text with a line per step.
    values = to_exercise_values(library_exercise(name="  Barbell Bench Press - Medium Grip  "))

    assert values == {
        "source_id": "Barbell_Bench_Press_-_Medium_Grip",
        "name": "Barbell Bench Press - Medium Grip",
        "muscle": "chest",
        "secondary_muscles": ["shoulders", "triceps"],
        "mechanic": "compound",
        "equipment": "barbell",
        "instructions": "Lie back on a flat bench.\nLower the bar to your chest.",
        "images": ["Barbell_Bench_Press_-_Medium_Grip/0.jpg", "Barbell_Bench_Press_-_Medium_Grip/1.jpg"],
        "category": "strength",
    }


def test_main_muscle_is_removed_from_secondary_muscles():
    # Purpose: 3 library exercises list their main muscle as secondary too; the CHECK would
    # reject them and fail the whole import, so it's dropped from the list.
    values = to_exercise_values(library_exercise(primary=("lats",), secondary=("biceps", "lats")))

    assert values["secondary_muscles"] == ["biceps"]


def test_missing_mechanic_and_equipment_stay_none():
    # Purpose: a few exercises have no mechanic or equipment; both columns allow NULL.
    values = to_exercise_values(library_exercise(mechanic=None, equipment=None))

    assert (values["mechanic"], values["equipment"]) == (None, None)


@pytest.mark.parametrize(
    "exercise",
    [library_exercise(name="   "), library_exercise(primary=())],
    ids=["blank name", "no primary muscle"],
)
def test_exercise_without_name_or_muscle_is_skipped(exercise):
    # Purpose: name can't be blank and muscle is NOT NULL, so such rows are skipped up front.
    assert to_exercise_values(exercise) is None


# import_exercises


def library_rows(db):
    return db.scalars(select(Exercise).order_by(Exercise.source_id)).all()


def test_import_adds_exercises(db):
    # Purpose: the whole path; rows become exercises that the database accepts (CHECKs included).
    exercises = [
        library_exercise(),
        library_exercise(id="Barbell_Curl", name="Barbell Curl", primary=("biceps",), secondary=("forearms",)),
    ]

    assert import_exercises(db, exercises) == (2, 0, 0)

    bench, curl = library_rows(db)
    assert (bench.name, bench.muscle, bench.secondary_muscles) == (
        "Barbell Bench Press - Medium Grip",
        "chest",
        ["shoulders", "triceps"],
    )
    assert (curl.source_id, curl.muscle) == ("Barbell_Curl", "biceps")


@pytest.mark.parametrize(
    "category",
    ["strength", "powerlifting", "olympic weightlifting", "strongman", "plyometrics", "stretching", "cardio"],
)
def test_import_keeps_every_category(db, category):
    # Purpose: all 7 library categories are imported and pass the category CHECK, so stretches
    # can go in a warm-up; the stored category is what keeps them out of strength replacements.
    assert import_exercises(db, [library_exercise(category=category)]) == (1, 0, 0)
    assert library_rows(db)[0].category == category


def test_import_counts_skipped_exercises(db):
    # Purpose: unusable rows (here, no primary muscle) are counted, so the printout is honest, and not saved.
    exercises = [library_exercise(), library_exercise(id="No_Muscle", primary=())]

    assert import_exercises(db, exercises) == (1, 0, 1)
    assert [row.source_id for row in library_rows(db)] == ["Barbell_Bench_Press_-_Medium_Grip"]


def test_running_import_again_updates_instead_of_duplicating(db):
    # Purpose: the reason source_id exists. A second run finds each exercise by it and updates
    # it in place, so the id that workouts point at stays the same.
    import_exercises(db, [library_exercise()])
    first_id = library_rows(db)[0].id

    assert import_exercises(db, [library_exercise(equipment="dumbbell")]) == (0, 1, 0)

    (bench,) = library_rows(db)
    assert (bench.id, bench.equipment) == (first_id, "dumbbell")
