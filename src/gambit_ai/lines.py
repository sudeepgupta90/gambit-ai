"""Find the opening lines a player follows and the mistakes repeated in them."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from statistics import mean

from gambit_ai.facts import GameFacts

LAST_MOVE = 12
COSTLY = 5  # points of win chance
MIN_REACHED = 3
MIN_COSTLY = 2
LEAKS = 5
LINE_GAMES = 5
LINE_PLIES = 16


@dataclass(frozen=True)
class Leak:
    moves: str  # one way to reach the position
    fen: str
    white: bool
    reached: int  # games
    costly: int
    played: str  # the costly move played most
    played_count: int
    better: str
    average_loss: float  # of the costly moves


@dataclass(frozen=True)
class Line:
    moves: str
    games: int
    score: float


def find_leaks(games: list[GameFacts]) -> list[Leak]:
    """Return the opening positions where the player went wrong more than once, costliest first."""
    visits = defaultdict(list)
    for facts in games:
        for move in facts.moves:
            if move.move_number <= LAST_MOVE:
                position = " ".join(move.fen.split()[:4])  # without the move counters
                visits[position, facts.game.player_is_white].append((facts, move))

    leaks = []
    for (_, white), visited in visits.items():
        costly = [move for _, move in visited if move.loss >= COSTLY]
        reached = len({facts.game.id for facts, _ in visited})
        # Count games, so that a position repeated within one game is not a habit.
        if reached < MIN_REACHED or len({move.game.id for move in costly}) < MIN_COSTLY:
            continue
        latest, last = max(visited, key=lambda visit: visit[0].game.end_time)
        [(played, played_count)] = Counter(move.played for move in costly).most_common(1)
        [(better, _)] = Counter(move.best for _, move in visited).most_common(1)
        leak = Leak(
            moves=_numbered(_sans(latest)[: last.ply]),
            fen=last.fen,
            white=white,
            reached=reached,
            costly=len(costly),
            played=played,
            played_count=played_count,
            better=better,
            average_loss=mean(move.loss for move in costly),
        )
        leaks.append((sum(move.loss for move in costly), leak))
    leaks.sort(key=lambda pair: pair[0], reverse=True)
    return [leak for _, leak in leaks[:LEAKS]]


def common_line(games: list[GameFacts]) -> Line | None:
    """Follow the most common next move for as long as enough games remain."""
    remaining = [(_sans(facts), facts.game.score) for facts in games]
    line = []
    while len(line) < LINE_PLIES:
        ply = len(line)
        following = Counter(sans[ply] for sans, _ in remaining if len(sans) > ply)
        if not following:
            break
        [(san, count)] = following.most_common(1)
        if count < LINE_GAMES:
            break
        line.append(san)
        remaining = [(sans, score) for sans, score in remaining if len(sans) > ply and sans[ply] == san]
    if not line:
        return None
    return Line(_numbered(line), len(remaining), mean(score for _, score in remaining))


def _sans(facts: GameFacts) -> list[str]:
    """Return the moves of both players in playing order."""
    return [move.played for move in sorted(facts.moves + facts.opponent_moves, key=lambda m: m.ply)]


def _numbered(sans: list[str]) -> str:
    return " ".join(san if ply % 2 else f"{ply // 2 + 1}. {san}" for ply, san in enumerate(sans))
