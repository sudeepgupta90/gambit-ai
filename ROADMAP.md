# Roadmap

**Find what costs you most, study exactly that, then check whether it got better.**

gambit-ai is for players rated about 800 to 1800 who play regularly, don't know what to study, and are comfortable
with a command line.

## What should make it worth using

Other open-source tools already find tactical mistakes, thrown wins and clock trouble. This project aims to add:

1. **Weaknesses beyond tactics**, such as repeated opening mistakes and missed pawn breaks.
2. **A path from weakness to study:** the line, opening, puzzles and model games that address it.
3. **Evidence that it worked:** whether that weakness shrank after studying it.

## Releases

| Version | What you can do | Move on when |
|---|---|---|
| 0.1 Report (done) | See your costliest patterns, with links to your games | The player agrees the top three ring true |
| 0.2 Diagnosis | Get a named cause for most of your mistakes, not only the simplest ones | Most mistakes have a cause, and hand checks confirm the causes are right |
| 0.3 Openings and plans | See your most played lines, the opening mistakes you repeat, and the typical plan and pawn breaks for the positions your openings lead to | It shows something Chess.com's review does not |
| 0.4 Study plan | Get one weekly focus: puzzles, a line or opening, and model games | It has been used for two or three weeks |
| 0.5 Progress | See whether a weakness is shrinking or the change is just luck | It gives a clear answer on real games |
| 0.6 Coach | Ask Claude about your findings; specialist coaches come later | It explains better than the report alone |
| 0.7 Public launch | Install with one command on Linux, macOS or Windows, with Lichess support | A few other players find it useful |

Each release gets its own spec and plan, kept out of the repository. Versions 0.1 to 0.5 work without Claude.

Diagnosis comes before openings because the first real report named a cause for only about 15% of mistakes.

Because the audience spans 1,000 rating points, advice must fit the player's level: for example, stop hanging pieces
before studying pawn structure.

## Not planned

Playing against bots, a full game-review board, a mobile app, and a hosted service.
