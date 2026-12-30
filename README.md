<img src="docs/images/chess_clt45.svg" alt="White chess piece: a knight's head on a rook's base" width="120">

# gambit-ai

A personal chess coach that finds the recurring weaknesses in your own games and helps you fix them.

> **Status:** version 0.1, early. One command reports on your recent games. Study suggestions are not built yet.

## The idea

1. Pull your recent games from Chess.com. Lichess support will follow.
2. Analyse them on your own computer with Stockfish.
3. Find the patterns that repeat across games, such as missed pawn breaks, recurring tactical oversights or
   opening lines that keep going wrong.
4. Turn each pattern into something to study: a line, an opening, puzzles or model games.

Stockfish and plain code work out the facts. A later version will let Claude explain them, but never judge positions
itself.

See [ROADMAP.md](ROADMAP.md) for what comes next, and [HANDOFF.md](HANDOFF.md) for the design and test results.

## What version 0.1 does

`gambit report` downloads your recent Chess.com games, analyses them with Stockfish on your computer, and tells you
which mistakes cost you the most: pieces left hanging, material you could have won and missed pawn breaks. It also shows winning positions you did not win, early resignations, mistakes by game phase and time taken,
and your most played openings.

## Install

You need Python 3.11 or newer. In your clone of this repository:

```sh
python3 -m venv .venv
.venv/bin/pip install .
```

## Set up

Create a `data` folder in the project folder (`mkdir -p data`), and in it the file `config.toml`:

```toml
username = "your-name"   # your Chess.com username

# Optional, shown with their defaults:
# days = 30
# time_class = "all"     # rapid, blitz, bullet, daily or all
# workers = 4            # games analysed at once
```

## Run

Run it from the project folder:

```sh
.venv/bin/gambit report
```

The options `--days`, `--username`, `--time-class` and `--workers` override the config file, for example
`.venv/bin/gambit report --days 7 --time-class rapid`.

A first run takes a few minutes, longer if you play a lot. Later runs only analyse new games. You can stop with
Ctrl-C and run the command again to carry on.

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
analysis (`gambit.db`), and the reports (`reports/`). The only detail about you that is sent out is your username, to
Chess.com, to download your games.

## Inspiration

This project borrows ideas from:

- [m-allakov/chess-coach](https://github.com/m-allakov/chess-coach): two-pass Stockfish analysis, and separating
  computed facts from the coach's wording
- [parkseokjune/chess-coach-mcp](https://github.com/parkseokjune/chess-coach-mcp): drills built from your own mistakes
- [Lichess](https://lichess.org/page/accuracy): grading moves by lost win chance

It relies on [Stockfish](https://stockfishchess.org/) and [python-chess](https://github.com/niklasf/python-chess).

## License

[GPL-3.0](LICENSE).

The logo is ["Chess clt45"](https://commons.wikimedia.org/wiki/File:Chess_clt45.svg) by
[NikNaks93](https://commons.wikimedia.org/wiki/User:NikNaks93), after work by Cburnett and OmegaChessFan, under
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). The GPL does not cover it; see the
[full credit](docs/images/ATTRIBUTION.md).

This project is not affiliated with or endorsed by Chess.com or Lichess.
