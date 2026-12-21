# Procrastinate (vertical slice)

A quiet survival game about the weight of unfinished things, from Perry's design document. This is
the vertical slice: one cabin room, written entirely in EXONOMS on the [game engine](../../docs/GAME_ENGINE.md).

## Play

    sh games/procrastinate/build.sh
    python3 -m http.server -d games/procrastinate/build 8000    # any static file server
    # open http://localhost:8000/play.html

| | Keyboard | Touch or mouse |
|---|---|---|
| walk | W / S or up / down, A / D to step aside | drag on the left third of the screen |
| look | left / right (Q) to turn, R / F up and down | drag anywhere else |
| act | E, space or enter | tap |

Click or press a key once so the browser allows sound.

## What is in the slice

- Waking to the day's note on the table (read it to see what is left; zero HUD otherwise).
- Time moves only when you act: picking up a book 5 minutes, shelving it 10, a log 3, loading the
  stove 5, lighting it 15, dinner 30. A day has 960 minutes; what does not fit is refused.
- Pockets for small things (books, the tin), hands for logs (at most three).
- White ghosts where the thing you carry goes, only when you are close and looking.
- Gray hatched world; shelved books, a lit stove and an eaten dinner bloom colour around them.
  Sound (wind, fire crackle, rain) exists only where it is coloured.
- Sleeping ends the day: no dinner, or no fire in winter, and the game ends. Unfinished books carry
  over and the note says for how long.
- 16-day years, four seasons of four days, seeded weather decks (day 1 is always mild and clear);
  a new game rearranges where the books lie.
- Self-talk: 10 categories, each with 10 full lines and 20 short ones in a seeded order, each heard
  once, then "uhm...".

- Saves: the game keeps itself as it goes (every action), and comes back where it was left when the
  page opens again. A save is the seed and the list of actions, replayed on loading
  ([docs](../../docs/GAME_ENGINE.md#saves)).

Not yet: the bridge, the town, the frozen river, co-op.

## Files

- `procrastinate.axc`: the game (state, input, rules, drawing).
- `../modules/procrastinate/cabin.axc`: the room, materials, items, blockers, spots to act on.
- `../modules/procrastinate/words.axc`: the note, self-talk and weather.
- `../modules/procrastinate/days.axc`: seasons, weather decks, starting places.
- `log_test.axc`: checks of the save format (`axiom.game.log`).
- `validate_test.axc`: the validation program (run with `tools/test/build/axiom-test --path=$PWD/games/modules games/procrastinate`).
