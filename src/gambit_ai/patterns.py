"""Find the patterns that repeat across games."""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from itertools import groupby
from statistics import mean

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.lines import common_line
from gambit_ai.scoring import MISTAKE, accuracy
from gambit_ai.tactics import Cause

FOUND = 5  # a chance counts as found when the move loses less than this
MIN_OCCURRENCES = 5  # keeps one or two bad games from looking like a habit
EXAMPLES = 3
WINNING = 80  # about 3.8 pawns ahead
EARLY_RESIGNATION = 35  # about 1.7 pawns behind, still playable
OPENING_GAMES = 10  # a compromise: luck alone can move a score over 10 games by about 31 points
OPENING_MOVES = 12  # moves that show how the opening itself went
PRACTICE = 5
MISSED_WINS = ("missed_mate", "missed_material", "missed_tactic")
TITLES = {
    "allowed_mate": "Allowed a forced mate",
    "missed_mate": "Missed a forced mate",
    "hanging": "Left material hanging",
    "allowed_tactic": "Allowed a tactic",
    "missed_material": "Missed free material",
    "missed_tactic": "Missed a tactic",
    "missed_recapture": "Did not take back",
    "missed_break": "Missed pawn break",
}


@dataclass(frozen=True)
class Pattern:
    key: str
    title: str
    occurrences: int
    opponents: int  # how often the opponents did the same
    total_loss: float
    tactics: list[tuple[str, int]]  # named ones only, most common first
    examples: list[MoveFact]


@dataclass(frozen=True)
class Chances:
    """Chances to win material or mate. Those neither found nor missed were partly found."""

    kind: str
    found: int
    missed: int
    total: int
    opponents_found: int
    opponents_total: int


@dataclass(frozen=True)
class Quality:
    accuracy: float | None
    mistakes: int
    moves: int


@dataclass(frozen=True)
class Phase:
    label: str
    mine: Quality
    opponents: Quality


@dataclass(frozen=True)
class Score:
    label: str
    games: int
    score: float
    margin: float  # half the width of the 95% range


@dataclass(frozen=True)
class OpeningRow:
    colour: str
    name: str
    score: Score
    win_chance_move_13: float | None
    mistakes: int  # up to move 12
    moves: int
    variations: list["OpeningRow"]
    line: Score | None  # the longest one repeated, for whole openings only; the label is its moves


@dataclass(frozen=True)
class Context:
    mistakes: int
    about_a_pawn: int  # mistakes with no named cause that cost about a pawn
    no_material: int  # mistakes with no named cause and no material change
    reached_winning: int
    winning_not_won: int
    resignations: int
    early_resignations: list[GameFacts]
    colours: list[Score]
    phases: list[Phase]
    openings: list[OpeningRow]


def find_patterns(games: list[GameFacts]) -> tuple[list[Pattern], list[Pattern]]:
    """Return the causes worth ranking, costliest first, and the rare ones."""
    mine, theirs = defaultdict(list), Counter()
    for game in games:
        for move in game.moves:
            if move.cause:
                mine[move.cause.key].append(move)
        theirs.update(move.cause.key for move in game.opponent_moves if move.cause)
    patterns = [_pattern(key, title, mine[key], theirs[key]) for key, title in TITLES.items()]
    patterns.sort(key=lambda p: p.total_loss, reverse=True)
    ranked = [p for p in patterns if p.occurrences >= MIN_OCCURRENCES]
    rare = [p for p in patterns if p.occurrences < MIN_OCCURRENCES]
    return ranked, rare


def find_chances(games: list[GameFacts]) -> list[Chances]:
    """Count the chances each side had: most common kind first, then mates from short to long."""
    mine = Counter(chance for game in games for chance in _chances(game.moves))
    theirs = Counter(chance for game in games for chance in _chances(game.opponent_moves))
    kinds = {kind for kind, _ in mine | theirs}

    def total(counts: Counter, kind: str) -> int:
        return sum(count for (name, _), count in counts.items() if name == kind)

    rows = [
        Chances(
            kind,
            mine[kind, "found"],
            mine[kind, "missed"],
            total(mine, kind),
            theirs[kind, "found"],
            total(theirs, kind),
        )
        for kind in kinds
    ]
    return sorted(rows, key=_chance_order)


def pick_practice(games: list[GameFacts]) -> list[MoveFact]:
    """Return the player's costliest missed wins, one per game."""
    missed = [
        max(moves, key=lambda m: m.loss)
        for game in games
        if (moves := [m for m in game.moves if m.cause and m.cause.key in MISSED_WINS])
    ]
    return sorted(missed, key=lambda m: m.loss, reverse=True)[:PRACTICE]


def summarise(games: list[GameFacts]) -> Context:
    """Return the statistics that give the patterns their context."""
    moves = [move for game in games for move in game.moves]
    winning = [g for g in games if _reached_winning(g)]
    mistakes = [m for m in moves if m.loss >= MISTAKE]
    resigned = [g for g in games if g.game.player_result == "resigned"]
    return Context(
        mistakes=len(mistakes),
        about_a_pawn=sum(m.cause == Cause("pawn") for m in mistakes),
        no_material=sum(m.cause == Cause("no_material") for m in mistakes),
        reached_winning=len(winning),
        winning_not_won=sum(g.game.score < 1 for g in winning),
        resignations=len(resigned),
        early_resignations=[g for g in resigned if g.final_win_chance >= EARLY_RESIGNATION],
        colours=[
            _score(label, [g for g in games if g.game.player_is_white == white])
            for label, white in (("White", True), ("Black", False))
        ],
        phases=[
            Phase(
                phase,
                quality([m for g in games for m in own_moves(g, g.moves) if m.phase == phase]),
                quality([m for g in games for m in own_moves(g, g.opponent_moves) if m.phase == phase]),
            )
            for phase in ("opening", "middlegame", "endgame")
        ],
        openings=_openings(games),
    )


def _pattern(key: str, title: str, found: list[MoveFact], opponents: int) -> Pattern:
    tactics = Counter(m.cause.tactic for m in found if m.cause.tactic)
    return Pattern(
        key, title, len(found), opponents, sum(m.loss for m in found), tactics.most_common(), _examples(found)
    )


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


def _same_chance(move: MoveFact) -> tuple | None:
    """Equal for consecutive moves that belong to one chance."""
    if move.chance is None:
        return None
    return ("mate",) if move.chance.startswith("mate") else (move.chance, move.best_uci)


def _chance_order(row: Chances) -> tuple[bool, int, str]:
    is_mate = row.kind.startswith("mate")
    return is_mate, 0 if is_mate else -row.total - row.opponents_total, row.kind


def _chances(moves: list[MoveFact]) -> list[tuple[str, str]]:
    """Kind and outcome of each chance.

    The same best move on consecutive turns is one chance. So is a whole mating attack, under its first length.
    """
    chances = []
    for same, run in groupby(moves, key=_same_chance):
        if same is None:
            continue
        run = list(run)
        kind = run[0].chance
        losses = [move.loss for move in run]
        if kind == "mate in 1":
            outcome = "found" if run[0].played.endswith("#") else "missed"
        elif kind.startswith("mate"):
            outcome = "found" if run[-1].mate_kept else "missed"
        elif losses[-1] < FOUND:
            outcome = "found"
        else:
            outcome = "missed" if max(losses) >= MISTAKE else "partly"
        chances.append((kind, outcome))
    return chances


def own_moves(facts: GameFacts, moves: list[MoveFact]) -> list[MoveFact]:
    """Leave out the moves of a named opening: they show memory, not skill."""
    return [move for move in moves if move.ply >= facts.opening.plies]


def quality(moves: list[MoveFact]) -> Quality:
    return Quality(
        mean(accuracy(m.loss) for m in moves) if moves else None,
        sum(m.loss >= MISTAKE for m in moves),
        len(moves),
    )


def _score(label: str, games: list[GameFacts]) -> Score:
    points = sum(g.game.score for g in games)
    count = len(games)
    # Agresti-Coull: two extra wins and losses keep a short winning streak from looking certain.
    middle = (points + 2) / (count + 4)
    margin = 1.96 * math.sqrt(middle * (1 - middle) / (count + 4))
    return Score(label, count, points / count if count else 0.0, margin)


def _openings(games: list[GameFacts]) -> list[OpeningRow]:
    families = defaultdict(list)
    for facts in games:
        colour = "White" if facts.game.player_is_white else "Black"
        families[colour, facts.opening.family].append(facts)
    rows = []
    for (colour, family), played in families.items():
        variations = defaultdict(list)
        for facts in played:
            if facts.opening.variation:
                variations[facts.opening.variation].append(facts)
        family_rows = _opening_rows(colour, {family: played}, _opening_rows(colour, variations, []))
        repeated = common_line(played) if family_rows else None
        rows += [replace(row, line=_score(*repeated) if repeated else None) for row in family_rows]
    return sorted(rows, key=lambda row: (-row.score.games, row.colour, row.name))


def _opening_rows(
    colour: str, groups: dict[str, list[GameFacts]], variations: list[OpeningRow]
) -> list[OpeningRow]:
    rows = []
    for name, played in groups.items():
        if len(played) < OPENING_GAMES:
            continue
        moves = [m for g in played for m in g.moves]
        early = [m for m in moves if m.move_number <= OPENING_MOVES]
        after = [m.win_before for m in moves if m.move_number == OPENING_MOVES + 1]
        rows.append(
            OpeningRow(
                colour,
                name,
                _score(name, played),
                mean(after) if after else None,
                sum(m.loss >= MISTAKE for m in early),
                len(early),
                variations,
                None,
            )
        )
    return sorted(rows, key=lambda row: (-row.score.games, row.name))
