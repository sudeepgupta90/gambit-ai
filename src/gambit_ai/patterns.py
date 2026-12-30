"""Find the patterns that repeat across games."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby
from statistics import mean

from gambit_ai.facts import GameFacts, MoveFact

MISTAKE = 10
BREAK_LOSS = 5
MATERIAL = 2
MIN_OCCURRENCES = 5
EXAMPLES = 3
WINNING = 80
EARLY_RESIGNATION = 35
OPENING_GAMES = 10
TIME_BUCKETS = [
    ("under 5 s", 0, 5),
    ("5 to 15 s", 5, 15),
    ("15 to 30 s", 15, 30),
    ("30 s or more", 30, float("inf")),
]


@dataclass(frozen=True)
class Pattern:
    key: str
    title: str
    occurrences: int
    opportunities: int
    total_loss: float
    examples: list[MoveFact]


@dataclass(frozen=True)
class Rate:
    label: str
    mistakes: int
    moves: int


@dataclass(frozen=True)
class OpeningRow:
    colour: str
    family: str
    games: int
    score: float
    win_chance_move_11: float | None


@dataclass(frozen=True)
class Context:
    mistakes: int
    covered_mistakes: int  # those that fit a pattern
    reached_winning: int
    winning_not_won: int
    resignations: int
    early_resignations: list[GameFacts]
    phases: list[Rate]
    time_spent: list[Rate]
    openings: list[OpeningRow]


def find_patterns(games: list[GameFacts]) -> tuple[list[Pattern], list[Pattern]]:
    """Return the patterns worth ranking, costliest first, and the rare ones."""
    moves = [move for game in games for move in game.moves]
    best_wins_material = [m for m in moves if m.best_gain >= MATERIAL]
    breaks = [run for game in games for run in _break_runs(game.moves)]
    patterns = [
        _pattern(
            "hanging",
            "Left material hanging",
            [m for m in moves if m.loss >= MISTAKE and m.reply_gain >= MATERIAL],
            len(moves),
        ),
        _pattern(
            "missed_material",
            "Missed winning material",
            [m for m in best_wins_material if m.loss >= MISTAKE],
            len(best_wins_material),
        ),
        _pattern(
            "missed_break",
            "Missed pawn break",
            [worst for worst in breaks if worst.loss >= BREAK_LOSS],
            len(breaks),
        ),
    ]
    patterns.sort(key=lambda p: p.total_loss, reverse=True)
    ranked = [p for p in patterns if p.occurrences >= MIN_OCCURRENCES]
    rare = [p for p in patterns if p.occurrences < MIN_OCCURRENCES]
    return ranked, rare


def summarise(games: list[GameFacts]) -> Context:
    """Return the statistics that give the patterns their context."""
    moves = [move for game in games for move in game.moves]
    winning = [g for g in games if _reached_winning(g)]
    mistakes = [m for m in moves if m.loss >= MISTAKE]
    resigned = [g for g in games if g.game.player_result == "resigned"]
    return Context(
        mistakes=len(mistakes),
        covered_mistakes=sum(
            m.reply_gain >= MATERIAL or m.best_gain >= MATERIAL or m.best_is_break for m in mistakes
        ),
        reached_winning=len(winning),
        winning_not_won=sum(g.game.score < 1 for g in winning),
        resignations=len(resigned),
        early_resignations=[g for g in resigned if g.final_win_chance >= EARLY_RESIGNATION],
        phases=[
            _rate(phase, [m for m in moves if m.phase == phase])
            for phase in ("opening", "middlegame", "endgame")
        ],
        time_spent=[
            _rate(label, [m for m in moves if m.seconds_spent is not None and low <= m.seconds_spent < high])
            for label, low, high in TIME_BUCKETS
        ],
        openings=_openings(games),
    )


def _pattern(key: str, title: str, found: list[MoveFact], opportunities: int) -> Pattern:
    total_loss = sum(m.loss for m in found)
    return Pattern(key, title, len(found), opportunities, total_loss, _examples(found))


def _examples(found: list[MoveFact]) -> list[MoveFact]:
    """Pick the costliest moves, taking one per game before repeating a game."""
    by_loss = sorted(found, key=lambda m: m.loss, reverse=True)
    worst_per_game = {}
    for move in by_loss:
        worst_per_game.setdefault(move.game.id, move)
    chosen = list(worst_per_game.values())[:EXAMPLES]
    spare = [m for m in by_loss if m not in chosen]
    chosen += spare[: EXAMPLES - len(chosen)]
    return sorted(chosen, key=lambda m: m.loss, reverse=True)


def _reached_winning(facts: GameFacts) -> bool:
    on_last_turn = facts.players_turn and facts.final_win_chance >= WINNING
    return on_last_turn or any(m.win_before >= WINNING for m in facts.moves)


def _break_runs(moves: list[MoveFact]) -> list[MoveFact]:
    """Treat the same break, best on consecutive turns, as one chance.

    Returns the costliest move of each run.
    """
    breaks = (m.best_uci if m.best_is_break else None for m in moves)
    runs = groupby(zip(breaks, moves), key=lambda pair: pair[0])
    return [
        max((move for _, move in run), key=lambda m: m.loss)
        for best_uci, run in runs
        if best_uci is not None
    ]


def _rate(label: str, moves: list[MoveFact]) -> Rate:
    return Rate(label, sum(m.loss >= MISTAKE for m in moves), len(moves))


def _openings(games: list[GameFacts]) -> list[OpeningRow]:
    families = defaultdict(list)
    for facts in games:
        colour = "White" if facts.game.player_is_white else "Black"
        families[colour, facts.game.opening].append(facts)
    rows = []
    for (colour, family), played in sorted(families.items()):
        if len(played) < OPENING_GAMES:
            continue
        at_move_11 = [m.win_before for g in played for m in g.moves if m.move_number == 11]
        rows.append(
            OpeningRow(
                colour,
                family,
                len(played),
                mean(g.game.score for g in played),
                mean(at_move_11) if at_move_11 else None,
            )
        )
    return rows
