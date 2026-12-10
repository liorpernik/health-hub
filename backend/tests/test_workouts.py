import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from factories import add_exercise
from models import AppUser, Exercise, Workout, WorkoutExercise


@pytest.fixture
def bench(db):
    return add_exercise(db, "Bench", "Bench Press", "chest")


@pytest.fixture
def row(db):
    return add_exercise(db, "Row", "Barbell Row", "middle back")


@pytest.fixture
def squat(db):
    return add_exercise(db, "Squat", "Squat", "quadriceps")


def line(exercise, sets=3, min_reps=8, max_reps=12):
    return {"exercise_id": exercise.id, "sets": sets, "min_reps": min_reps, "max_reps": max_reps}


def make_workout(client, name, lines):
    response = client.post("/api/workouts", json={"name": name, "exercises": lines})
    assert response.status_code == 201, response.text
    return response.json()


def names(workout):
    return [entry["exercise"]["name"] for entry in workout["exercises"]]


@pytest.fixture
def other_user(db):
    other = AppUser(email="other@example.com", username="other", password_hash="x")
    db.add(other)
    db.flush()
    return other


# GET /api/exercises/{exercise_id}


def test_get_exercise(client, bench):
    # Purpose: the details the exercise sheet shows, including the nullable fields.
    response = client.get(f"/api/exercises/{bench.id}")

    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["muscle"], body["category"]) == ("Bench Press", "chest", "strength")


def test_exercise_with_no_mechanic_or_equipment_is_returned(client, db):
    # Purpose: 4 library exercises have no mechanic and 6 no equipment; ExerciseOut must allow None
    # for them, or the response check turns them into a 500.
    plank = add_exercise(db, "Plank", "Plank", "abdominals", mechanic=None, equipment=None)

    response = client.get(f"/api/exercises/{plank.id}")

    assert response.status_code == 200
    assert (response.json()["mechanic"], response.json()["equipment"]) == (None, None)


def test_unknown_exercise_is_404(client):
    assert client.get("/api/exercises/999999").status_code == 404


def test_get_exercise_needs_login(anon_client):
    # Purpose: like every other endpoint, the exercise library is only for logged-in users.
    # (Id 1 instead of a fixture: the fixtures go through the logged-in client.)
    assert anon_client.get("/api/exercises/1").status_code == 401


# GET /api/exercises/{exercise_id}/replacements


def replacement_names(client, exercise):
    response = client.get(f"/api/exercises/{exercise.id}/replacements")
    assert response.status_code == 200, response.text
    return [entry["name"] for entry in response.json()]


def test_replacements_train_the_same_muscle_in_the_same_category(client, db):
    # Purpose: the filter. Only same-muscle, same-category exercises are offered, and never the
    # exercise itself (a stretch can't replace a bench press, and neither can a row).
    bench = add_exercise(db, "Bench", "Bench Press", "chest")
    add_exercise(db, "Dumbbell_Press", "Dumbbell Press", "chest")
    add_exercise(db, "Row", "Barbell Row", "middle back")
    add_exercise(db, "Chest_Stretch", "Chest Stretch", "chest", category="stretching")

    assert replacement_names(client, bench) == ["Dumbbell Press"]


def test_replacements_rank_mechanic_then_shared_muscles_then_name(client, db):
    # Purpose: the ranking. Same mechanic first; inside that, the ones sharing a helper muscle;
    # then by name. An exercise with no mechanic goes last (nulls_last), not first.
    bench = add_exercise(db, "Bench", "Bench Press", "chest", secondary=("shoulders", "triceps"))
    add_exercise(db, "Dip", "Dip", "chest")
    add_exercise(db, "Push_Up", "Push-Up", "chest", secondary=("triceps",))
    add_exercise(db, "Dumbbell_Press", "Dumbbell Press", "chest", secondary=("shoulders", "triceps"))
    add_exercise(db, "Fly", "Fly", "chest", mechanic="isolation", secondary=("shoulders",))
    add_exercise(db, "Cable_Crossover", "Cable Crossover", "chest", mechanic="isolation")
    add_exercise(db, "Pec_Deck", "Pec Deck", "chest", mechanic=None, secondary=("shoulders",))

    assert replacement_names(client, bench) == [
        "Dumbbell Press",  # compound, shares muscles
        "Push-Up",  # compound, shares muscles
        "Dip",  # compound, shares none
        "Fly",  # isolation, shares muscles
        "Cable Crossover",  # isolation, shares none
        "Pec Deck",  # no mechanic
    ]


def test_replacements_for_an_exercise_with_no_mechanic(client, db):
    # Purpose: when the original has no mechanic, `== None` becomes IS NULL, so other
    # no-mechanic exercises come first instead of the query failing.
    plank = add_exercise(db, "Plank", "Plank", "abdominals", mechanic=None)
    add_exercise(db, "Crunch", "Crunch", "abdominals", mechanic="isolation")
    add_exercise(db, "Side_Plank", "Side Plank", "abdominals", mechanic=None)

    assert replacement_names(client, plank) == ["Side Plank", "Crunch"]


def test_replacements_are_limited_to_15(client, db, bench):
    # Purpose: the list fits the sheet; with more candidates, the first 15 by the ranking come back.
    for number in range(20):
        add_exercise(db, f"Press_{number:02}", f"Press {number:02}", "chest")

    assert replacement_names(client, bench) == [f"Press {number:02}" for number in range(15)]


def test_no_replacements_is_an_empty_list(client, squat):
    # Purpose: an exercise with nothing like it returns [], not an error.
    assert replacement_names(client, squat) == []


def test_replacements_for_unknown_exercise_is_404(client):
    assert client.get("/api/exercises/999999/replacements").status_code == 404


def test_replacements_need_login(anon_client):
    assert anon_client.get("/api/exercises/1/replacements").status_code == 401


# GET /api/exercises/search


def search(client, **params):
    response = client.get("/api/exercises/search", params=params)
    assert response.status_code == 200, response.text
    return [entry["name"] for entry in response.json()]


def test_search_needs_every_word_in_any_order(client, db):
    # Purpose: the picker's search box. Every word must be in the name, in any order and any case;
    # also proves "search" isn't read as an exercise id (the route is declared first).
    add_exercise(db, "Bench", "Barbell Bench Press", "chest")
    add_exercise(db, "Incline", "Incline Dumbbell Press", "chest")
    add_exercise(db, "Curl", "Barbell Curl", "biceps")

    assert search(client, query="PRESS bench") == ["Barbell Bench Press"]
    assert search(client, query="barbell") == ["Barbell Curl", "Barbell Bench Press"]


def test_search_ranks_names_starting_with_the_first_word(client, db):
    # Purpose: the ranking. Names starting with the first word come first, then shorter names
    # (the plain exercise before its variants), then by name.
    add_exercise(db, "Close_Grip", "Close-Grip Dumbbell Bench Press", "triceps")
    add_exercise(db, "Barbell_Bench", "Barbell Bench Press", "chest")
    add_exercise(db, "Bench_Press_PL", "Bench Press - Powerlifting", "chest")
    add_exercise(db, "Bench_Dips", "Bench Dips", "triceps")
    add_exercise(db, "Bench_Jump", "Bench Jump", "quadriceps")

    assert search(client, query="bench") == [
        "Bench Dips",
        "Bench Jump",
        "Bench Press - Powerlifting",
        "Barbell Bench Press",
        "Close-Grip Dumbbell Bench Press",
    ]


def test_search_can_filter_by_muscle(client, db):
    # Purpose: ?muscle= keeps only exercises for that muscle; without it, every muscle matches.
    add_exercise(db, "Bench", "Bench Press", "chest")
    add_exercise(db, "Bench_Dips", "Bench Dips", "triceps")

    assert search(client, query="bench", muscle="triceps") == ["Bench Dips"]
    assert search(client, query="bench") == ["Bench Dips", "Bench Press"]


def test_search_by_muscle_alone_lists_strength_and_compounds_first(client, db):
    # Purpose: browsing a muscle without a name. Strength exercises come before other categories,
    # compound before isolation (no mechanic last), then by name; other muscles are left out.
    add_exercise(db, "Stretch", "Chest Stretch", "chest", mechanic=None, category="stretching")
    add_exercise(db, "Fly", "Fly", "chest", mechanic="isolation")
    add_exercise(db, "Pec_Deck", "Pec Deck", "chest", mechanic=None)
    add_exercise(db, "Push_Up", "Push-Up", "chest")
    add_exercise(db, "Bench", "Bench Press", "chest")
    add_exercise(db, "Squat", "Squat", "quadriceps")

    assert search(client, muscle="chest") == ["Bench Press", "Push-Up", "Fly", "Pec Deck", "Chest Stretch"]


def test_search_is_limited_to_50(client, db):
    for number in range(55):
        add_exercise(db, f"Press_{number:02}", f"Press {number:02}", "chest")

    assert search(client, query="press") == [f"Press {number:02}" for number in range(50)]


@pytest.mark.parametrize(
    "params",
    [{"query": "   "}, {}, {"query": "press", "muscle": "chset"}, {"muscle": "chset"}],
    ids=["blank query", "neither query nor muscle", "unknown muscle", "unknown muscle alone"],
)
def test_search_rejects_bad_input(client, params):
    # Purpose: a query needs some text; without a query or a muscle there's nothing to search by
    # (and no way to download the whole library); muscle must be one of the 17 (a typo is an
    # error, not an empty result).
    assert client.get("/api/exercises/search", params=params).status_code == 422


def test_search_needs_login(anon_client):
    assert anon_client.get("/api/exercises/search", params={"query": "press"}).status_code == 401


# POST /api/workouts


def test_create_workout_keeps_the_order_sent(client, bench, row, squat):
    # Purpose: position comes from the list order (1..n), not from the client, and the response
    # returns the lines in that order with the full exercise.
    workout = make_workout(client, "Full body", [line(squat), line(bench, 4, 6, 8), line(row)])

    assert workout["name"] == "Full body"
    assert names(workout) == ["Squat", "Bench Press", "Barbell Row"]
    assert [entry["position"] for entry in workout["exercises"]] == [1, 2, 3]
    assert workout["exercises"][1] | {"exercise": None} == {
        "position": 2,
        "sets": 4,
        "min_reps": 6,
        "max_reps": 8,
        "exercise": None,
    }


def test_created_workout_has_an_id(client, bench):
    # Purpose: the frontend needs the id to PATCH or DELETE a workout it got from the API.
    workout = make_workout(client, "A", [line(bench)])

    assert isinstance(workout.get("id"), int)


def test_client_cant_choose_the_workout_id(client, bench):
    # Purpose: the id is the database's; one sent in the body is ignored, so a client can't
    # pick (or collide with) another workout's id.
    response = client.post("/api/workouts", json={"id": 12345, "name": "A", "exercises": [line(bench)]})

    assert response.status_code == 201
    assert response.json()["id"] != 12345


def test_create_workout_belongs_to_the_caller(client, db, user, bench):
    # Purpose: user_id comes from the login, never from the request body.
    make_workout(client, "A", [line(bench)])

    (workout,) = db.scalars(select(Workout)).all()
    assert workout.user_id == user.id


def test_workout_name_is_trimmed_and_cant_be_blank(client, bench):
    assert make_workout(client, "  A  ", [line(bench)])["name"] == "A"
    assert client.post("/api/workouts", json={"name": "   ", "exercises": [line(bench)]}).status_code == 422


def test_workout_needs_at_least_one_exercise(client):
    assert client.post("/api/workouts", json={"name": "A", "exercises": []}).status_code == 422


@pytest.mark.parametrize(
    "bad",
    [
        {"sets": 0},
        {"min_reps": 0},
        {"min_reps": 12, "max_reps": 8},
        {"sets": 21},
        {"max_reps": 101},
    ],
    ids=["no sets", "zero reps", "min above max", "too many sets", "too many reps"],
)
def test_invalid_sets_or_reps_are_rejected(client, bench, bad):
    # Purpose: the schema rejects these with a 422 before the database CHECKs ever see them.
    response = client.post("/api/workouts", json={"name": "A", "exercises": [line(bench) | bad]})

    assert response.status_code == 422


def test_fixed_reps_are_allowed(client, bench):
    # Purpose: 3 × 10 is a range with min = max.
    workout = make_workout(client, "A", [line(bench, 3, 10, 10)])

    assert (workout["exercises"][0]["min_reps"], workout["exercises"][0]["max_reps"]) == (10, 10)


def test_unknown_exercise_in_workout_is_rejected(client, db, bench):
    # Purpose: check_exercises turns a missing exercise into a 422, instead of a foreign key error
    # (500), and nothing is saved.
    response = client.post(
        "/api/workouts", json={"name": "A", "exercises": [line(bench), {**line(bench), "exercise_id": 999999}]}
    )

    assert response.status_code == 422
    assert db.scalars(select(Workout)).all() == []


def test_workouts_need_login(anon_client):
    assert anon_client.get("/api/workouts").status_code == 401
    assert anon_client.post("/api/workouts", json={}).status_code == 401


# GET /api/workouts and /api/workouts/{workout_id}


def test_list_workouts_in_creation_order_without_deleted(client, bench, row):
    # Purpose: A before B (creation order), and deleted workouts disappear from the list.
    a = make_workout(client, "A", [line(bench)])
    make_workout(client, "B", [line(row)])
    c = make_workout(client, "C", [line(bench)])
    client.delete(f"/api/workouts/{c['id']}")

    workouts = client.get("/api/workouts").json()

    assert [workout["name"] for workout in workouts] == ["A", "B"]
    assert names(workouts[0]) == names(a)


def test_get_workout(client, bench, row):
    created = make_workout(client, "A", [line(row), line(bench)])

    response = client.get(f"/api/workouts/{created['id']}")

    assert response.status_code == 200
    assert names(response.json()) == ["Barbell Row", "Bench Press"]


def test_other_users_workouts_are_hidden(client, db, other_user, bench):
    # Purpose: someone else's workout looks the same as a missing one (404), and isn't listed.
    theirs = Workout(
        user_id=other_user.id,
        name="Theirs",
        exercises=[WorkoutExercise(exercise_id=bench.id, position=1, sets=3, min_reps=8, max_reps=12)],
    )
    db.add(theirs)
    db.flush()

    assert client.get("/api/workouts").json() == []
    assert client.get(f"/api/workouts/{theirs.id}").status_code == 404
    assert client.patch(f"/api/workouts/{theirs.id}", json={"name": "Mine"}).status_code == 404
    assert client.delete(f"/api/workouts/{theirs.id}").status_code == 404
    db.expire_all()
    assert db.get(Workout, theirs.id) is not None  # the 404'd delete really left it alone


# PATCH /api/workouts/{workout_id}


def test_patch_name_keeps_the_exercises(client, bench, row):
    # Purpose: leaving `exercises` out means "don't change them".
    workout = make_workout(client, "A", [line(bench), line(row)])

    response = client.patch(f"/api/workouts/{workout['id']}", json={"name": "Push"})

    assert response.status_code == 200
    assert response.json()["name"] == "Push"
    assert names(response.json()) == ["Bench Press", "Barbell Row"]


def test_patch_exercises_replaces_the_list_in_the_new_order(client, db, bench, row, squat):
    # Purpose: the whole list is replaced (one removed, the rest reordered), positions are renumbered
    # 1..n, and the old rows are deleted (delete-orphan), not left behind.
    workout = make_workout(client, "A", [line(bench), line(row), line(squat)])

    response = client.patch(f"/api/workouts/{workout['id']}", json={"exercises": [line(squat), line(bench, 5, 5, 5)]})

    assert response.status_code == 200
    assert names(response.json()) == ["Squat", "Bench Press"]
    assert [entry["position"] for entry in response.json()["exercises"]] == [1, 2]
    assert response.json()["exercises"][1]["sets"] == 5
    assert len(db.scalars(select(WorkoutExercise)).all()) == 2


@pytest.mark.parametrize("body", [{"name": None}, {"exercises": None}, {"exercises": []}])
def test_patch_rejects_null_or_empty(client, bench, body):
    # Purpose: null for a required field is an error, not "clear it"; an empty list is rejected too.
    workout = make_workout(client, "A", [line(bench)])

    assert client.patch(f"/api/workouts/{workout['id']}", json=body).status_code == 422


def test_patch_with_unknown_exercise_keeps_the_old_list(client, bench, row):
    # Purpose: the 422 comes before anything changes, so the workout keeps its exercises.
    workout = make_workout(client, "A", [line(bench), line(row)])

    response = client.patch(
        f"/api/workouts/{workout['id']}", json={"exercises": [{**line(bench), "exercise_id": 999999}]}
    )

    assert response.status_code == 422
    assert names(client.get(f"/api/workouts/{workout['id']}").json()) == ["Bench Press", "Barbell Row"]


# DELETE /api/workouts/{workout_id}


def test_delete_removes_the_workout_and_its_lines(client, db, bench, row):
    # Purpose: a real delete. The row is gone, its lines go with it (no orphans left behind),
    # the exercises themselves stay in the library, and the workout can't be read or edited.
    workout = make_workout(client, "A", [line(bench), line(row)])

    assert client.delete(f"/api/workouts/{workout['id']}").status_code == 204

    db.expire_all()  # read from the database, not from objects the session already holds
    assert db.get(Workout, workout["id"]) is None
    assert db.scalars(select(WorkoutExercise).where(WorkoutExercise.workout_id == workout["id"])).all() == []
    assert db.get(Exercise, bench.id) is not None
    assert client.get(f"/api/workouts/{workout['id']}").status_code == 404
    assert client.patch(f"/api/workouts/{workout['id']}", json={"name": "B"}).status_code == 404


def test_used_exercise_cant_be_deleted(client, db, bench):
    # Purpose: ON DELETE RESTRICT; an exercise in someone's workout can't disappear from under it.
    make_workout(client, "A", [line(bench)])

    db.delete(bench)
    with pytest.raises(IntegrityError):
        db.flush()


# Limits, repeats and names


def test_workout_can_have_20_exercises_but_not_21(client, db):
    # Purpose: max_length=20 on the list; enough for any real workout, and rejects nonsense.
    exercises = [add_exercise(db, f"Ex{i}", f"Exercise {i}", "chest") for i in range(21)]

    assert (
        client.post("/api/workouts", json={"name": "A", "exercises": [line(e) for e in exercises[:20]]}).status_code
        == 201
    )
    assert (
        client.post("/api/workouts", json={"name": "B", "exercises": [line(e) for e in exercises]}).status_code == 422
    )


def test_repeated_exercise_is_rejected(client, bench, row):
    # Purpose: an exercise appears at most once per workout, on create and on PATCH.
    response = client.post(
        "/api/workouts", json={"name": "A", "exercises": [line(bench), line(row), line(bench, 5, 5, 5)]}
    )
    assert response.status_code == 422

    workout = make_workout(client, "A", [line(bench)])
    patch = client.patch(f"/api/workouts/{workout['id']}", json={"exercises": [line(row), line(row)]})
    assert patch.status_code == 422


def test_duplicate_workout_name_is_conflict(client, bench):
    # Purpose: two of your workouts in use can't share a name (409, not a 500 from the unique index).
    make_workout(client, "A", [line(bench)])

    response = client.post("/api/workouts", json={"name": "A", "exercises": [line(bench)]})

    assert response.status_code == 409
    assert len(client.get("/api/workouts").json()) == 1


def test_names_differing_in_case_are_different(client, bench):
    # Purpose: "A" and "a" are two workouts (the name check is case-sensitive, by choice).
    make_workout(client, "A", [line(bench)])

    assert client.post("/api/workouts", json={"name": "a", "exercises": [line(bench)]}).status_code == 201


def test_renaming_to_a_taken_name_is_conflict_but_to_its_own_name_is_fine(client, bench):
    a = make_workout(client, "A", [line(bench)])
    b = make_workout(client, "B", [line(bench)])

    assert client.patch(f"/api/workouts/{b['id']}", json={"name": "A"}).status_code == 409
    assert client.patch(f"/api/workouts/{a['id']}", json={"name": "A"}).status_code == 200


def test_deleted_workouts_name_can_be_reused(client, bench):
    # Purpose: deleting "A" frees the name for a new workout.
    old = make_workout(client, "A", [line(bench)])
    client.delete(f"/api/workouts/{old['id']}")

    assert client.post("/api/workouts", json={"name": "A", "exercises": [line(bench)]}).status_code == 201


def test_other_users_can_use_the_same_name(client, db, other_user, bench):
    # Purpose: names are unique per user, not across everyone.
    db.add(Workout(user_id=other_user.id, name="A"))
    db.flush()

    assert client.post("/api/workouts", json={"name": "A", "exercises": [line(bench)]}).status_code == 201


def test_unique_index_backs_up_the_name_check(db, user):
    # Purpose: even code that skips check_name_free can't save a duplicate; the database refuses it.
    db.add_all([Workout(user_id=user.id, name="A"), Workout(user_id=user.id, name="A")])

    with pytest.raises(IntegrityError):
        db.flush()


def skip_name_check(monkeypatch):
    """Makes the endpoints skip check_name_free, as if another save of the same name ran between the
    check and the commit (a double tap). Only the unique index is left to catch the clash."""
    monkeypatch.setattr("main.check_name_free", lambda *args, **kwargs: None)


def test_create_racing_a_same_name_save_is_409_not_500(client, monkeypatch, bench):
    # Purpose: when two creates of "A" both pass the check, the second gets the usual 409, not a 500.
    make_workout(client, "A", [line(bench)])
    skip_name_check(monkeypatch)

    response = client.post("/api/workouts", json={"name": "A", "exercises": [line(bench)]})

    assert response.status_code == 409
    assert response.json()["detail"] == 'You already have a workout named "A"'


def test_rename_racing_a_same_name_save_is_409_and_changes_nothing(client, monkeypatch, bench, row):
    # Purpose: the same for a rename, and the rollback keeps the whole change out (the new exercises too).
    make_workout(client, "A", [line(bench)])
    b = make_workout(client, "B", [line(bench)])
    skip_name_check(monkeypatch)

    response = client.patch(f"/api/workouts/{b['id']}", json={"name": "A", "exercises": [line(row)]})

    assert response.status_code == 409
    after = client.get(f"/api/workouts/{b['id']}").json()
    assert (after["name"], names(after)) == ("B", ["Bench Press"])
