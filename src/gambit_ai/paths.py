"""What to learn in an opening variation: its idea, one line, one trap, puzzles and a model game."""

from dataclasses import dataclass

from gambit_ai.facts import GameFacts
from gambit_ai.lines import Leak, find_leaks

PLAN_BY_MOVE = 12  # late enough to prepare the plan, early enough to belong to the opening


@dataclass(frozen=True)
class Path:
    colour: str
    family: str
    variation: str
    idea: str
    plan: str | None  # the move that carries out the idea, if there is just one
    line: str
    watch_out: str
    puzzles: str
    model_game: str


@dataclass(frozen=True)
class Lesson:
    path: Path
    fix: Leak | None  # the costliest move the player repeats in this variation
    plan_games: int  # in which the player carried out the plan in time


# The moves were checked with Stockfish 19 at depth 20. A strong player should read the advice before a public release.
PATHS = [
    Path(
        "Black",
        "Caro-Kann Defense",
        "Advance Variation",
        "White has taken space in the centre. Bring your light-squared bishop out to f5 first, then play ...e6, and "
        "then attack White's centre with ...c5.",
        "c5",
        "1. e4 c6 2. d4 d5 3. e5 Bf5 4. Nf3 e6 5. Be2 c5",
        "After 3... Bf5 4. h4, do not play 4... e6. White plays 5. g4 and your bishop gets trapped. Play 4... h5 instead.",
        "https://lichess.org/training/Caro-Kann_Defense_Advance_Variation",
        "Nimzowitsch against Capablanca, New York 1927",
    ),
    Path(
        "Black",
        "Caro-Kann Defense",
        "Exchange Variation",
        "The centre pawns have been traded, and the c-file is half open for your rooks. Bring your pieces out, then "
        "choose a plan: prepare ...e5, or push your b-pawn to weaken White's pawns on the queenside.",
        None,
        "1. e4 c6 2. d4 d5 3. exd5 cxd5 4. Bd3 Nc6 5. c3 Nf6 6. Bf4 Bg4 7. Qb3 Qd7",
        "4. c4 instead of 4. Bd3 is a different and sharper opening, the Panov Attack. A sound answer is 4... Nf6 5. Nc3 e6.",
        "https://lichess.org/training/Caro-Kann_Defense_Exchange_Variation",
        "[Carlsen against So, 2017](https://lichess.org/import/master/CuQmjkwk/white), where Black plays ...e5 on move 7",
    ),
]


def find_lesson(colour: str, family: str, variation: str, games: list[GameFacts]) -> Lesson | None:
    """Return the lesson for a variation, with what the player's games in it show, or None if there is none."""
    for path in PATHS:
        if (path.colour, path.family, path.variation) == (colour, family, variation):
            leaks = find_leaks(games)
            planned = sum(
                any(m.played.rstrip("+") == path.plan and m.move_number <= PLAN_BY_MOVE for m in g.moves) for g in games
            )
            return Lesson(path, leaks[0] if leaks else None, planned)
    return None
