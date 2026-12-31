"""Find the patterns that repeat across games."""

import math
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import groupby
from statistics import mean

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.lines import common_line
from gambit_ai.paths import Lesson, find_lesson
from gambit_ai.scoring import LAST_OPENING_MOVE, MISTAKE, accuracy
from gambit_ai.tactics import Cause

FOUND = 5  # a chance counts as found when the move loses less than this
MIN_OCCURRENCES = 5  # keeps one or two bad games from looking like a habit
EXAMPLES = 3
WINNING = 80  # about 3.8 pawns ahead
EARLY_RESIGNATION = 35  # about 1.7 pawns behind, still playable
OPENING_GAMES = 10  # a compromise: luck alone can move a score over 10 games by about 31 points
AHEAD = 60  # win chance after the opening, about 1.1 pawns; behind is the same for the opponent
PRACTICE = 5
MISSED_WINS = ("missed_mate", "missed_material", "missed_tactic")
TITLES = {
    "allowed_mate": "Allowed a forced mate",
    "missed_mate": "Missed a forced mate",
    "hanging": "Left material hanging",
    "allowed_tactic": "Allowed a tactic",
    "missed_material": "Missed free material",
    "missed_tactic": "Missed a tactic",
    "missed_recapture": "Did not take back, or took back wrongly",
    "missed_break": "Missed pawn break",
}
# Never ranked or taught: a single pawn decides fewer games than the mistakes above.
PAWN_TITLES = {"lost_pawn": "Lost a pawn", "missed_pawn": "Missed winning a pawn"}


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
class Stage:
    """What an average move cost at one stage of the game."""

    moves: int  # of the player
    loss: float  # points of win chance per move
    opponents_loss: float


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
    ahead: Score  # in the games where the player was ahead after the opening
    level: int  # games
    behind: int
    ended: int  # before the player's first move after the opening
    variations: list["OpeningRow"]
    detail: "OpeningDetail | None"  # for whole openings only
    lesson: Lesson | None = None  # for the variations that have one


@dataclass(frozen=True)
class OpeningDetail:
    line: Score | None  # the longest one repeated; the label is its moves
    others_ahead: Score  # in the player's other games that were ahead after the opening
    habit: Pattern | None  # the costliest kind of mistake after the opening
    habit_in_all_games: int  # how often the player made it after the opening, in any game


@dataclass(frozen=True)
class Context:
    mistakes: int
    about_a_pawn: int  # mistakes with no named cause that are partly about a pawn or two
    no_material: int  # mistakes with no named cause and no material change
    reached_winning: int
    winning_not_won: int
    resignations: int
    early_resignations: list[GameFacts]
    colours: list[Score]
    phases: list[Phase]
    openings: list[OpeningRow]
    stages: list[Stage]  # known moves, the rest of the opening, the middlegame


def find_patterns(games: list[GameFacts]) -> tuple[list[Pattern], list[Pattern]]:
    """Return the causes worth ranking, costliest first, and the rare ones."""
    patterns = sorted(_count(games, TITLES), key=lambda p: p.total_loss, reverse=True)
    ranked = [p for p in patterns if p.occurrences >= MIN_OCCURRENCES]
    rare = [p for p in patterns if p.occurrences < MIN_OCCURRENCES]
    return ranked, rare


def find_pawns(games: list[GameFacts]) -> list[Pattern]:
    """Return the mistakes about a single pawn."""
    return _count(games, PAWN_TITLES)


def _count(games: list[GameFacts], titles: dict[str, str]) -> list[Pattern]:
    """Return one pattern for each title, whether or not it occurred."""
    mine, theirs = defaultdict(list), Counter()
    for game in games:
        for move in game.moves:
            if move.cause:
                mine[move.cause.key].append(move)
        theirs.update(move.cause.key for move in game.opponent_moves if move.cause)
    return [_pattern(key, title, mine[key], theirs[key]) for key, title in titles.items()]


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
    return worst_per_game(games, lambda m: m.cause.key in MISSED_WINS)[:PRACTICE]


def worst_per_game(games: list[GameFacts], fits: Callable[[MoveFact], bool]) -> list[MoveFact]:
    """Return the costliest of the player's mistakes that fit, one per game, costliest first."""
    worst = [
        max(moves, key=lambda m: m.loss)
        for game in games
        if (moves := [m for m in game.moves if m.cause and fits(m)])
    ]
    return sorted(worst, key=lambda m: m.loss, reverse=True)


def summarise(games: list[GameFacts]) -> Context:
    """Return the statistics that give the patterns their context."""
    moves = [move for game in games for move in game.moves]
    winning = [g for g in games if reached_winning(g)]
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
        stages=_stages(games),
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


def reached_winning(facts: GameFacts, opponent: bool = False) -> bool:
    """Whether the player, or the opponent, had a winning position on their own turn."""
    moves, final = facts.moves, facts.final_win_chance
    if opponent:
        moves, final = facts.opponent_moves, 100 - final
    on_last_turn = facts.players_turn != opponent and final >= WINNING
    return on_last_turn or any(m.win_before >= WINNING for m in moves)


def after_opening(facts: GameFacts) -> float | None:
    """Return the win chance at the player's first move after the opening, or None if there was none."""
    return next((m.win_before for m in facts.moves if m.move_number == LAST_OPENING_MOVE + 1), None)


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

    The same best move on consecutive turns is one chance. So is a whole mating attack, under its first length,
    and it is missed if any move gave the mate up, even if the opponent then allowed another.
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
            outcome = "found" if all(move.mate_kept for move in run) else "missed"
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


def _stages(games: list[GameFacts]) -> list[Stage]:
    mine, theirs = defaultdict(list), defaultdict(list)
    for facts in games:
        for losses, moves in ((mine, facts.moves), (theirs, facts.opponent_moves)):
            for move in moves:
                losses["known" if move.ply < facts.opening.plies else move.phase].append(move.loss)
    return [
        Stage(len(mine[key]), mean(mine[key] or [0.0]), mean(theirs[key] or [0.0]))
        for key in ("known", "opening", "middlegame")
    ]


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
    later = _later_mistakes(games)
    rows = []
    for (colour, family), played in families.items():
        if len(played) < OPENING_GAMES:
            continue
        variations = defaultdict(list)
        for facts in played:
            if facts.opening.variation:
                variations[facts.opening.variation].append(facts)
        shown = [
            replace(_opening_row(colour, name, chosen), lesson=find_lesson(colour, family, name, chosen))
            for name, chosen in variations.items()
            if len(chosen) >= OPENING_GAMES
        ]
        shown.sort(key=lambda row: (-row.score.games, row.name))
        others = [g for key, group in families.items() if key != (colour, family) for g in group]
        repeated = common_line(played)
        habit = max(_later_mistakes(played).values(), key=lambda p: p.total_loss)
        detail = OpeningDetail(
            _score(*repeated) if repeated else None,
            _score("ahead", ahead_after_opening(others)),
            habit if habit.occurrences else None,
            later[habit.key].occurrences,
        )
        rows.append(replace(_opening_row(colour, family, played), variations=shown, detail=detail))
    return sorted(rows, key=lambda row: (-row.score.games, row.colour, row.name))


def _opening_row(colour: str, name: str, played: list[GameFacts]) -> OpeningRow:
    after = [win for g in played if (win := after_opening(g)) is not None]
    ahead = ahead_after_opening(played)
    behind = sum(win < 100 - AHEAD for win in after)
    return OpeningRow(
        colour,
        name,
        _score(name, played),
        _score("ahead", ahead),
        len(after) - len(ahead) - behind,
        behind,
        len(played) - len(after),
        [],
        None,
    )


def ahead_after_opening(games: list[GameFacts]) -> list[GameFacts]:
    """Return the games in which the player was ahead after the opening."""
    return [g for g in games if (win := after_opening(g)) is not None and win >= AHEAD]


def _later_mistakes(games: list[GameFacts]) -> dict[str, Pattern]:
    """Return the player's patterns after the opening."""
    later = [replace(g, moves=[m for m in g.moves if m.move_number > LAST_OPENING_MOVE]) for g in games]
    ranked, rare = find_patterns(later)
    return {pattern.key: pattern for pattern in ranked + rare}
