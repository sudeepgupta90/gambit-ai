<img src="docs/images/chess_clt45.svg" alt="White chess piece: a knight's head on a rook's base" width="120">

# gambit-ai

A personal chess coach that finds the recurring weaknesses in your own games and helps you fix them.

> **Status:** early. It reports on your recent games, shows what decided a single game, writes a study plan for the
> week, and tells you whether a weakness is shrinking or it is too early to say.

## The idea

1. Pull your recent games from Chess.com or Lichess.
2. Analyse them on your own computer with Stockfish.
3. Find the patterns that repeat across games, such as missed pawn breaks, recurring tactical oversights or
   opening lines that keep going wrong.
4. Turn each pattern into something to study: a line, an opening, puzzles or model games.

Stockfish and plain code work out the facts. A later version will let Claude explain them, but never judge positions
itself.

See [ROADMAP.md](ROADMAP.md) for what comes next.

## What it does today

`gambit report` downloads your recent games from Chess.com or Lichess, analyses them with Stockfish on your computer, and tells you
what to work on:

- **What to learn**: up to five points, each with the numbers behind it, an example and one thing to do. A point
  appears only if enough of your games support it.
- **The three kinds of mistake that cost you most**, each with examples and one thing to do about it. It counts how
  often your opponents make the same mistakes, so you can see what is really a weakness. A table below them counts the
  other kinds, and the single pawns you lost or could have won.
- **Themes to study**: up to three ideas behind your mistakes, such as loose pieces, forks or quiet moves, with positions
  from your games. The names are the usual ones, so you can look them up and find puzzles or lessons for them.
- **Positions to try**: wins you missed in your own games, with a hint and a link to the board.
- **Tactics**: how many chances you found, from hanging pieces and forks to forced mates.
- **Openings**: how each one scores, how often you were ahead, level or behind after 10 moves, the kind of
  mistake that costs you most after that, the longest line you repeated in five or more games, and opening moves to
  change: the same move costing you 5 or more points of win chance in at least two games, with the move to play instead.
- **Your games in numbers**: results by colour, and accuracy in the opening, middlegame and endgame.

`gambit plan` turns the report into a plan for one week, about 20 minutes a day, with one thing to work on: puzzles on
Lichess, up to five positions from your own games with the answers at the end, one task for the week, and one habit for
every game. With too few games to pick one thing, it gives a light general plan.

`gambit progress` compares your games since each focus of your plans began with those before it, and the newer half of
your recent games with the older half. It calls a change real only if luck would hardly ever explain it. Often the honest
answer is that it is too early to tell, and then it says about how many games are still needed.

The report cannot explain every mistake. It says how many stay unexplained.

## Install

You need Python 3.11 or newer. In your clone of this repository:

```sh
python3 -m venv .venv
.venv/bin/pip install .
```

## Set up

Create a `data` folder in the project folder (`mkdir -p data`), and in it the file `config.toml`:

```toml
username = "your-name"   # your username on Chess.com or Lichess

# Optional, shown with their defaults:
# site = "chess.com"     # or "lichess"
# days = 180
# time_class = "all"     # rapid, blitz, bullet, daily or all
# workers = 4            # games analysed at once
```

### Lichess

Set `site = "lichess"` in the config file, or add `--site lichess` to a command. You need no Lichess account or token for
this, only your username. If your name differs between the two sites, add `--username` as well.

Each run looks at one site. Games, reports and plans of the two sites are kept apart, even if you have the same name on
both. The time classes have the names used on Chess.com: on Lichess, `rapid` also covers classical games, `bullet` covers
UltraBullet, and `daily` means correspondence. Where Lichess draws the line between blitz and rapid stays as it is there.

Variants, games from a set-up position and games against the computer are left out, and so are the rare games against
someone without a rating. The period goes by when a game started, so a correspondence game that began before it can be
missing. Lichess sends about 25 games a second, so the first download can take a few minutes.

## Run

Run it from the project folder:

```sh
.venv/bin/gambit report
```

The options `--days`, `--username`, `--site`, `--time-class` and `--workers` override the config file, for example
`.venv/bin/gambit report --days 7 --time-class rapid`.

For your study plan:

```sh
.venv/bin/gambit plan
```

It takes the same options as the report. The focus, the task and the positions stay the same for seven days, even if you
play more games. After that, the same command makes a new plan. It may choose the same focus again, but it brings positions
you have not seen yet, until all are used. Add `--new` to choose again sooner. Each username, site and time class has
its own plan.

To see whether your weaknesses are shrinking:

```sh
.venv/bin/gambit progress
```

It takes the same options as the report. It follows the current focus of your plan and up to two earlier ones. To compare
them, it also looks at the 180 days before each focus began, even if `--days` is shorter. It never claims that the plan
caused a change.

To look at one game, give its link from Chess.com or Lichess, or nothing for your latest game:

```sh
.venv/bin/gambit game https://www.chess.com/game/live/123456789
```

It shows what decided the game (your opponent's costliest mistakes if you won, yours if you did not, and whether you lost
a position you could still play), a label for each move worth a look (inaccuracy, mistake or blunder: a win chance lower
by 5, 10 or 15 points, as on Lichess), and how both players did in each phase. Add `--all-moves` for every move.

The first run of the report or the plan analyses about 15 games a minute on a four-core laptop, so 180 days can take
half an hour if you play a lot. It starts with your newest games, and after 40 of them, a few minutes in, the report
saves a first look that you can already read. Later runs only analyse new games. You can stop with Ctrl-C and run the
command again to carry on.

## Stockfish

If you have no Stockfish, the first run downloads the official Stockfish 19 build (81 MB) to `engines/stockfish`.
The automatic download covers Linux x86-64 only. On other systems, install it yourself (macOS:
`brew install stockfish`).

To use your own copy, put it on your `PATH`, or name it in `data/config.toml`:

```toml
stockfish = "/path/to/stockfish"   # a relative path starts at the project folder
```

A path in the config file comes first, then `engines/stockfish`, then `PATH`.

## Your data

Everything stays in the project's `data/` folder, which git ignores: your settings, the downloaded games and their
analysis (`gambit.db`), the reports (`reports/`), the plans with your current week and earlier focuses (`plans/`), and
the progress pages (`progress/`). The only detail about you that is sent out is your username, to Chess.com or
Lichess, to download your games.

## Inspiration

This project borrows ideas from:

- [m-allakov/chess-coach](https://github.com/m-allakov/chess-coach): two-pass Stockfish analysis, and separating
  computed facts from the coach's wording
- [parkseokjune/chess-coach-mcp](https://github.com/parkseokjune/chess-coach-mcp): drills built from your own mistakes
- [Lichess](https://lichess.org/page/accuracy): grading moves by lost win chance, and the accuracy formula

Opening names come from [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings), which is in the
public domain (CC0).

It relies on [Stockfish](https://stockfishchess.org/) and [python-chess](https://github.com/niklasf/python-chess).

## License

[GPL-3.0](LICENSE).

The logo is ["Chess clt45"](https://commons.wikimedia.org/wiki/File:Chess_clt45.svg) by
[NikNaks93](https://commons.wikimedia.org/wiki/User:NikNaks93), after work by Cburnett and OmegaChessFan, under
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). The GPL does not cover it; see the
[full credit](docs/images/ATTRIBUTION.md).

This project is not affiliated with or endorsed by Chess.com or Lichess.
