# Architecture

How gambit-ai works, from your games to the report. This page is the overview. The
[details](architecture-details.md) cover the modules, one run step by step, the analysis and the database.

## Overview

![You run gambit on your computer. It reads your public games from Chess.com or Lichess, has Stockfish evaluate them, keeps the results in a database and writes Markdown files. A chatbot can get the facts about a move.](images/architecture-overview.png)

gambit is a command-line program. Everything runs on your computer, and no account or key is needed.

- **From the internet** it reads your public games. If you have no Stockfish, it also downloads that once. It sends the
  sites nothing but the requests for your games, which name you.
- **Stockfish and plain code work out the facts.** No language model takes part in a report.
- **A chatbot is optional.** `gambit game --move 23` prints the facts about one move, for you to paste. Or a chat program
  starts `gambit coach` and looks up your games itself. gambit never contacts a chatbot on its own.

## Data flow

![Records from the site become games, evaluations, facts about each move, findings across games and at last Markdown. Games and evaluations are stored in the database.](images/architecture-data-flow.png)

Each step turns one kind of data into the next:

| Step | Gets | Gives |
|---|---|---|
| Download | the site's records | a `Game`: moves with clocks, ratings and result, seen from the player's side |
| Analyse | a `Game` | a `PositionEval` for every position |
| Derive | a `Game` and its evaluations | `GameFacts`, with a `MoveFact` for each move of both players |
| Find | the facts of many games | patterns, themes, opening moves to change, and style |
| Write | the findings | Markdown |

Only games and evaluations are stored. Facts and findings are worked out again each time, so a better rule improves the
next report without another analysis.

The opponents' moves go through the same steps. That is how the report can tell a weakness from what everybody at that
level does.

## What each command reads and writes

![All commands use the settings and the database. Report, plan and progress each write a Markdown file, game only prints, and coach answers a chat program. Plan keeps the week in a JSON file, which progress reads.](images/architecture-commands.png)

The week in `data/plans/*.json` links the commands: `gambit plan` stores what you are working on, and `gambit progress`
checks whether that got better. Everything is in the `data` folder, which git ignores, because it is about you.

## Ideas behind it

- **Measure in win chance.** Losing a pawn matters in a level game and hardly at all in a won one. A mistake is a move
  that loses 10 or more points of win chance.
- **Say nothing rather than guess.** A finding needs enough cases, and a mistake without a clear cause is counted as
  unexplained.
- **Never lose work.** Each game is stored as soon as it is analysed, so you can stop with Ctrl-C and go on later.
- **Few parts.** The program needs `chess` for the rules, `typer` for the commands, SQLite, which comes with Python, and
  Stockfish.

The sources of all the pictures are in [images/mermaid.md](images/mermaid.md).
