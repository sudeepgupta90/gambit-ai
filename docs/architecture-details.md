# Architecture in detail

For people who want to change the code. Start with the [overview](architecture.md).

## Modules

![Five groups of modules: command, write, find, facts and collect. Each uses the groups below it.](images/architecture-modules.png)

All of them are in `src/gambit_ai`. An arrow means "uses". A group may also use any group further down, which the picture
leaves out.

| Group | Module | What it does |
|---|---|---|
| Command | `cli` | the commands and their options, and the order of the steps |
| | `coach` | the same facts for a chat program, as an MCP server |
| Write | `report`, `plan`, `progress`, `game` | one Markdown page each |
| | `sheet` | the facts about one move, for a chatbot |
| | `wording`, `markdown` | words and tables that several pages share |
| Find | `patterns` | the kinds of mistake that repeat, the chances found, results and openings |
| | `learning` | the few points worth learning most |
| | `themes` | the usual names of the ideas behind the mistakes |
| | `lines` | opening lines you repeat, and costly moves repeated in them |
| | `paths` | what to learn in some opening variations |
| | `style` | how you like to play, next to your opponents |
| | `focus`, `week` | the one thing to work on, and the week built on it |
| | `compare` | whether a change is more than luck |
| Facts | `facts` | everything known about each move |
| | `tactics` | why a mistake was one |
| | `openings` | the name of the opening, from the positions reached |
| | `scoring` | win chance, accuracy and the phase of the game |
| Collect | `chesscom`, `lichess` | download games |
| | `analysis` | run Stockfish on them |
| | `stockfish` | find Stockfish, or download the build for this computer |
| | `store` | the SQLite database |
| | `config` | `data/config.toml` and the options of the command |

One module uses a group above its own: `analysis` takes the win chance from `scoring`, to see which moves need a deeper
look.

## One run of `gambit report`

![The command asks the site for missing games, stores them, has Stockfish analyse the new ones, stores each result at once, shows a first look after 40 games, and writes the report.](images/architecture-report-run.png)

- **Only what is missing is downloaded.** For Chess.com that is by month: a month that is over is asked for once more
  after it ends, and then never again. For Lichess it is by time, starting where the last download stopped.
- **Only new games are analysed**, the newest first, four at once by default (`--workers`). Each game gets a fresh
  Stockfish process, so the result does not depend on the games before it.
- **A first look** is saved after 40 games, if at least 40 more are waiting.
- **Without internet** the report uses the stored games, and says that some may be missing.

`gambit plan` and `gambit progress` run the same way, without the first look. `gambit game` does it for one game, and `gambit coach` for each
game that the chat asks about. Its answers name nobody: no usernames, links to games or folders.

## Analysing a game

![A game of at least 10 half-moves gets a quick look at every position, a deeper look around costly moves, and a cause for each mistake.](images/architecture-analysis.png)

Looking deeply at every position would take far longer, so only the positions around costly moves get the deeper look.
"Costly" means 5 or more points of win chance, by either player.

The cause of a mistake is found by following Stockfish's lines and counting the material, in `tactics`. The first
explanation that fits is taken. This step comes after storing, so changing its rules needs no new analysis.

Evaluations are stored with the version of Stockfish and the two depths, such as `Stockfish 19 12/16`. If one of them
changes, the games are analysed again.

## Database

![Four tables: games, evals, final_months and lichess_spans. A game has many evaluations.](images/architecture-database.png)

`data/gambit.db` is a SQLite file.

- **`games`** has one row for each player and game, because two players see the same game from different sides. The
  evaluations do not depend on the side, so they belong to the game alone.
- **`evals`** has one row for each position, including the last one.
- **`final_months`** lists the Chess.com months that are complete.
- **`lichess_spans`** says for which time the Lichess games are complete, and which games were still being played.

The version of the tables is kept in SQLite's `user_version`. An older file is brought up to date when it is opened, and
one from a newer gambit is refused.

## Where to change what

| To | Start in |
|---|---|
| name another cause of mistakes | `tactics.diagnose`, then its title in `patterns` and its advice in `wording` |
| add a theme | `themes` |
| add a section to the report | a finder of its own, like `style`, then `report.render` |
| support another chess site | a module like `lichess` that returns `Game` objects, then `cli` and `config` |
| add an opening to learn | `paths` |

Run the tests with `pytest`. They need no internet, because `cli.main` takes stand-ins for the sites and for Stockfish.
The few that use a real Stockfish are skipped if there is none.
