"""Find the opening lines a player repeats and the costly moves repeated in them."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from statistics import mean

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.scoring import LAST_OPENING_MOVE

COSTLY = 5  # points of win chance; the engine only takes a deeper look at moves that lose this much
MIN_REACHED = 3
MIN_COSTLY = 2  # games; a single one is no habit
LEAKS = 5
LINE_GAMES = 5
LINE_PLIES = 16


@dataclass(frozen=True)
class Leak:
    moves: str  # one way to reach the position
    fen: str
    white: bool
    reached: int  # games
    played: str  # the costly move
    costly: int  # games in which it cost COSTLY points or more
    average_loss: float  # in those games
    better: str


def find_leaks(games: list[GameFacts]) -> list[Leak]:
    """Return the opening positions where the same move was costly in several games, costliest first."""
    visits = defaultdict(list)
    for facts in games:
        for move in facts.moves:
            if move.move_number <= LAST_OPENING_MOVE:
                # Without the move counters, but with castling and en passant rights.
                position = " ".join(move.fen.split()[:4])
                visits[position, facts.game.player_is_white].append((facts, move))

    leaks = []
    for (_, white), visited in visits.items():
        # Everything is counted per game, so that a position repeated within one game is not a habit.
        best = {facts.game.id: move.best for facts, move in visited}
        [(better, steady)] = Counter(best.values()).most_common(1)
        if len(best) < MIN_REACHED or steady * 2 <= len(best):
            continue
        losses = defaultdict(dict)  # by move and game
        for facts, move in visited:
            if move.loss >= COSTLY and move.played != better:
                earlier = losses[move.played].get(facts.game.id, 0.0)
                losses[move.played][facts.game.id] = max(earlier, move.loss)
        repeated = {played: list(lost.values()) for played, lost in losses.items() if len(lost) >= MIN_COSTLY}
        if not repeated:
            continue
        played, lost = max(repeated.items(), key=lambda item: sum(item[1]))
        latest, last = max(visited, key=lambda visit: visit[0].game.end_time)
        leak = Leak(
            moves=_numbered(_in_order(latest)[: last.ply]),
            fen=last.fen,
            white=white,
            reached=len(best),
            played=played,
            costly=len(lost),
            average_loss=mean(lost),
            better=better,
        )
        leaks.append((sum(lost), leak))
    leaks.sort(key=lambda pair: pair[0], reverse=True)
    return [leak for _, leak in leaks[:LEAKS]]


def common_line(games: list[GameFacts]) -> tuple[str, list[GameFacts]] | None:
    """Return the longest line played in LINE_GAMES games or more, and those games.

    Of several that long, it is the one played most, and then the first in alphabetical order.
    """
    for length in range(LINE_PLIES, 0, -1):
        lines = defaultdict(list)
        for facts in games:
            moves = _in_order(facts)[:length]
            if len(moves) == length:
                lines[tuple(move.played for move in moves), moves[0].fen].append(facts)
        shared = [line for line, players in lines.items() if len(players) >= LINE_GAMES]
        if shared:
            chosen = lines[min(shared, key=lambda line: (-len(lines[line]), line))]
            return _numbered(_in_order(chosen[0])[:length]), chosen
    return None


def _in_order(facts: GameFacts) -> list[MoveFact]:
    """Return the moves of both players in playing order."""
    return sorted(facts.moves + facts.opponent_moves, key=lambda m: m.ply)


def _numbered(moves: list[MoveFact]) -> str:
    text = []
    for move in moves:
        if " w " in move.fen:
            text.append(f"{move.move_number}. {move.played}")
        else:  # only a line that starts with Black's move needs the number
            text.append(move.played if text else f"{move.move_number}... {move.played}")
    return " ".join(text)
