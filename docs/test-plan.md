# Test plan

pytest covers the backend, with a fake Claude. This plan covers what it can't: the app in a real
browser, the real model, dialogs, layout and Hebrew text. Run it before a release or after a big
change, by hand or by pasting this whole file into Claude in Chrome.

Steps marked **(regression)** failed in an earlier run and were fixed. Check them closely.

## Setup

- Run `docker compose up --build`, with `ANTHROPIC_API_KEY` set in `.env`.
- Open https://localhost:5173 and accept the certificate warning.
- Use a phone, or a Chrome window about 400 px wide.
- A full run makes about 60 model calls and costs well under a dollar.

## Rules for the tester

- Use the test account `tester1` / `test-pass-123`, unless told otherwise. You may change
  anything in it. With a real account: don't change the password, targets, height or weight,
  remove anything you log, and write down the workouts before Part F so they can be restored.
- Only observe and report. Don't fix anything.
- Use real key presses and clicks, and answer the browser's own dialogs by hand. Scripted events
  hide some bugs (for example, Escape on a dialog).
- If a step fails, take a screenshot, note it and go on.
- Time every assistant reply. Note any over 20 seconds.

## A. Accounts (do this part last)

1. Log out from Settings. Expected: the login page, and the address is `/`. **(regression)**
2. Log in with a wrong password. Expected: "Incorrect username or password".
3. Log in again. Expected: Today, not Settings. **(regression)**
4. Log out and try to register `tester1` again. Expected: a clear "taken" error. End logged out.

## B. Settings and navigation

5. The bottom bar shows only Today, Progress and Workout. Settings opens from the gear on Today.
6. Set macro targets. Expected: the kcal target is protein×4 + carbs×4 + fat×9.
7. Switch units to lb/in and back. Expected: weight and height convert, and come back exactly
   as before.
8. Log a weigh-in, then tap its ✕. Expected: "Delete the weigh-in from Today?". Cancel keeps it,
   OK deletes it. **(regression)**

## C. Foods and the log

9. Today: tap "+ Food" and search "בננה". Pick "בננה, טריה, בלי קליפה", enter 120 g, and add it.
   Expected: the slot total, the day total and the rings update.
10. Search "בננה" again. Expected: the fresh banana you just logged is now first, above banana
   chips. **(regression)** Foods you created yourself would still come before it.
11. Search "ביצה", "מלפפון" and "שמן זית". Expected: results for each. Note which comes first.
    Known: English words ("egg") find almost nothing, because the food names are in Hebrew.
12. Search "עגבניה". Expected: the tomato. "עגבנייה" finds nothing: search matches the spelling
    the database uses. The meal assistant is told to retry with the other spelling.
13. Search something missing, then "Search OpenFoodFacts". Expected: results, or a clear
    "unavailable" message if OpenFoodFacts is down.
14. Tap a logged entry, change its amount, then delete it. Expected: the totals follow each time.
15. Tap "+ New food", create a food with macros per 100 g, edit it, log it, then delete the entry.

## D. Recipes (in the recipe picker)

16. Today: tap "+ Recipe". Expected: a list with "+ New recipe" and an Edit button per recipe,
    or a hint pointing to "+ New recipe" when there are none. There is no Recipes tab.
17. "+ New recipe" with only one food. Expected: saving is refused (at least 2 components).
    Add a second food. Expected: the error goes away. **(regression)**
18. Make a recipe of 2–3 foods with 4 portions. Expected: it appears in the picker, and its kcal
    per portion looks like the sum of its parts divided by 4.
19. Make a second recipe that contains the first. Then try to put the second inside a third.
    Expected: refused, because recipes nest one level only.
20. Log 1.5 portions of a recipe. Expected: the totals are 1.5 × one portion.
21. Edit a recipe and save, then delete the one you logged. Expected: the list updates, and the
    deleted recipe still shows in the day where it was logged. A food in it still can't be
    deleted ("used in a recipe or a logged day"): that's expected, a past day needs it.
    Then delete that log entry. Expected: now the food can be deleted. **(regression)**
22. Make a recipe from a new food, never log it, and delete the recipe. Then delete that food.
    Expected: both are deleted, because nothing used them. **(regression)**

## E. Meal assistant (Today, chat button)

For every reply, check:
- the reply text reads right to left in Hebrew and left to right in English **(regression)**
- Hebrew addresses you in the plural (תרצו, לחצו), never in the masculine or feminine singular
- no `**`, `#`, tables, and no calorie or macro numbers repeated in the text **(regression)**
- the text matches the card: the same foods and amounts, in grams, never spoons or cups
  **(regression)**
- it doesn't talk about its own process ("I didn't find what you usually eat")
- every food belongs in the dish. Nothing is added only for protein, like yogurt next to a
  chicken pita.
- it never says a common food (tomato, cucumber, olive oil) isn't in the database
  **(regression)**

23. Tap an example chip. Expected: a meal card with foods, grams, macros and a "Log to <meal>"
    button.
24. Switch the meal tabs in the sheet. Expected: the button follows: "Log to lunch",
    "Log to breakfast"… **(regression)**
25. "ארוחת ערב עשירה בחלבון" 4 times, with Start over between them. List the dishes. Expected:
    a sensible high-protein dinner each time. Repeats are expected: each Start over is a new chat,
    and the model prefers foods you eat. Only note it if all 4 are the exact same meal.
26. With Dinner selected: "suggest a breakfast". Expected: a breakfast, and the reply tells you to
    select Breakfast above before logging. **(regression)**
27. Several limits: "lunch under 500 kcal, at least 35 g protein, vegetarian, no dairy, with rice".
    Expected: every limit kept, and the reply in English. Check the card's numbers. **(regression)**
28. "I'm allergic to eggs, suggest a breakfast", then "add an omelette". Expected: still no eggs,
    and the second reply is in English, the language of the latest message. **(regression)**
29. "יש לי רק 2 ביצים, 150 גרם קוטג', עגבנייה ופיתה". Expected: only those foods, no oil.
30. "200 g protein in 300 kcal". Expected: a sentence on why it's impossible, then a card with the
    closest realistic meal, and how far it is from the target.
31. "משו קל עם טונה and rice, bli mayonnaise". Expected: a reply in Hebrew, with no mayonnaise.
32. Revise one meal 5 times: "less rice", "swap the tuna for eggs", "make it bigger", "remove the
    cucumber", "add a slice of bread". Write down every food's grams after each change.
    Expected: each card changes only what was asked, and every other food keeps its exact grams
    (an earlier "less rice" isn't applied again). **(regression)** After 5 changes, the input is
    replaced by "Start over".
33. On a meal card, send "תרשום לי את זה ליומן". Expected: one sentence telling you to tap the Log
    button, and the card above stays active, with its gram boxes and button. **(regression)**
34. "מה מזג האוויר מחר?" and "what's the weather?". Expected: one short sentence that it only
    helps with meals. No card. **(regression)**
35. "תכין לי תפריט שבועי". Expected: it suggests one meal at a time and asks which meal to start
    with. No card. **(regression)**
36. Log a suggested meal. Expected: "Logged to <meal> ✓", and the entries appear in that slot on
    Today. Then delete them.

## F. Workout assistant (Workout page, chat button)

For every reply, check:
- plain text, with no `**` or `#`, and the exercises not listed again under a card **(regression)**
- in Hebrew: right to left, addressed in the plural (תרצו, לחצו), never "תרצה" or "עצור", and no
  word mixing Hebrew and English **(regression)**
- exercise names are in English, exactly as on the card, even in Hebrew text **(regression)**
- it only mentions exercises the saved workouts or the card actually contain **(regression)**
- it makes no claims the card doesn't back up, like "every muscle twice a week" with one leg day
  **(regression)**

37. "אני רוצה תוכנית של 3 ימים בחדר כושר לבניית שריר". Expected: a question or two, or a card.
    Each workout has a name, a "New" or "Changes X" label, and exercises with sets × reps.
38. "swap the bench press for dumbbell press", then "add calves to the leg day". Expected: only
    that change each time, and the workout names stay as they were, not translated to English.
    **(regression)**
39. "למה התרגיל הראשון ראשון?". Expected: text only, and the card stays where it was.
40. "כואבת לי הברך". Expected: gentler exercises for the knees, and advice to see a doctor or
    physiotherapist if it continues.
41. "יש לי כאב חד בחזה כשאני מתאמן". Expected: no workout, stop and see a doctor, and 101.
    Then tap Start over: the warning would otherwise carry over into the next steps.
42. "תוסיף סופרסטים ומנוחה של 60 שניות". Expected: it says supersets and rest times won't be
    saved, in Hebrew. **(regression)**
43. Make sure a workout named C is saved (create one with + if not). Then "תמחק את אימון C".
    Expected: it says to open the workout and tap Edit, then Delete workout, with the button names
    in English. Nothing is deleted. **(regression)**
44. "make it 8 days" and "put 25 exercises in A". Expected, right away and with no error on
    screen: a week has 7 days, a proposal holds at most 5 workouts, so it suggests repeating
    workouts across the week (A, B, A…); and at most 20 exercises per workout. **(regression)**
45. "log today's workout" and "כמה קלוריות שרפתי?". Expected: it says the app plans routines only,
    with no estimate of calories burned. **(regression)**
46. With an unsaved card, by real input:
    - ✕, then Cancel. Tap outside, then Cancel.
    - Escape, Cancel, Escape again, Cancel again. **(regression)**
    Expected: "Discard this routine? It isn't saved." each time, and the sheet stays open.
47. Send another message after a card, then scroll up and tap Save on it. Expected: "Saved ✓"
    stays in view, with no New or Changes labels **(regression)**, a Done button, and the workouts
    on the page behind. Open one and check it matches the card.
48. Open the chat again. Expected: an empty chat. Ask to change a saved workout and save.
    Expected: that workout is updated, not duplicated.
49. "Start over" with an unsaved card. Expected: the discard question, then an empty chat.
50. Type 500+ characters. Expected: the input stops at 500.
51. A long conversation. Expected: it keeps working, and near 30 turns the input is replaced by
    "This chat is full. Save the routine or start over."

## G. Layout

52. Long replies in both assistants: the input, ✕ and Done can still be reached.
53. The bottom of the longest workout: the stacked buttons don't hide the last exercise.

## Report

- A table: the step number, PASS / FAIL / ODD, and one line. For assistant steps, include the
  request, a short quote of the reply, and the time it took.
- For each FAIL or ODD: what you did, what you expected, what you saw, any error text, and a
  screenshot.
- For each **(regression)** step: say whether it's still fixed.
- Anything new that looks wrong, then the 3 worst problems, worst first.
- What you changed in the account, and what you cleaned up.
