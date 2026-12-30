"""Write the study plan for one week as Markdown."""

from dataclasses import dataclass
from datetime import date, timedelta

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.focus import Focus, Week
from gambit_ai.learning import EarlyResignations, Point, WeakSpot, WinsGivenAway, find_points, turning_points
from gambit_ai.lines import Leak, find_leaks
from gambit_ai.paths import Lesson
from gambit_ai.patterns import (
    MIN_OCCURRENCES,
    MISSED_WINS,
    PRACTICE,
    Pattern,
    find_chances,
    find_patterns,
    summarise,
    worst_per_game,
)
from gambit_ai.scoring import LAST_OPENING_MOVE, MISTAKE
from gambit_ai.wording import (
    ACTIONS,
    LESSONS,
    MIN_FOR_PERCENT,
    MISTAKES,
    SMALL_SAMPLE,
    TRAINING,
    board_link,
    count_games,
    count_times,
    few_games_hint,
)

MIXED = "mix"
# What the puzzles of each Lichess theme are, in the player's words.
PUZZLES = {
    "advantage": "10 puzzles where you can win something",
    "defensiveMove": "10 puzzles where only a careful move keeps you safe",
    "hangingPiece": "10 puzzles about pieces that can be taken",
    "mate": "10 checkmate puzzles",
    "opening": "10 puzzles from the first moves of a game",
    MIXED: "10 mixed puzzles",
}
# What to look for in the player's own positions.
QUESTIONS = {
    "allowed_mate": "Your move here let your opponent force checkmate. Find a better one.",
    "missed_mate": "You could force checkmate here. Find the first move.",
    "hanging": "Your move here left something your opponent could take. Find a better one.",
    "allowed_tactic": "Your move here let your opponent win pieces or pawns. Find a better one.",
    "missed_material": "You could take something at once here. Find the move.",
    "missed_tactic": "You could win pieces or pawns within a few moves here. Find the first move.",
    "missed_recapture": "Your opponent has just taken something here. Find the best way to take back.",
    "missed_break": "The best move here is a pawn move that attacks an enemy pawn. Find it.",
}
CARE = "Before each move, ask what your opponent can take."


@dataclass(frozen=True)
class Findings:
    """What the player's games show, as far as a plan needs it."""

    games: list[GameFacts]
    ranked: list[Pattern]
    points: list[Point]
    leaks: list[Leak]
    lessons: list[Lesson]


def find(games: list[GameFacts]) -> Findings:
    context, leaks = summarise(games), find_leaks(games)
    ranked, _ = find_patterns(games)
    points = find_points(games, context, ranked, find_chances(games), leaks)
    lessons = [row.lesson for opening in context.openings for row in opening.variations if row.lesson]
    return Findings(games, ranked, points, leaks, lessons)


def render_plan(
    found: Findings, week: Week | None, days: int, notices: list[str], username: str, time_class: str
) -> str:
    """Return the plan for this week, or a general one if there is no focus."""
    kind = "" if time_class == "all" else f"{time_class} "
    focus, number = (week.focus, week.number) if week else (None, 1)
    task, shown = _task(focus, found, number)
    positions = _own_positions(focus, found, shown, number)
    return "\n\n".join([
        f"# Study plan for {username}",
        _basis(found.games, week, kind, days),
        *[f"**Note:** {notice}" for notice in notices],
        *_focus(focus, found),
        *_daily(focus, len(positions)),
        *_questions(focus, positions),
        *task,
        "## In every game",
        _habit(focus, found.points),
        *_ending(week),
        *_answers(positions),
    ]) + "\n"


def _basis(games: list[GameFacts], week: Week | None, kind: str, days: int) -> str:
    dates = f"{_day(week.started)} to {_day(week.last_day)}" if week else ""
    if not games:
        return (f"{dates}. " if dates else "") + f"There are no {kind}games from the last {days} days."
    basis = f"{len(games)} {kind}game" + ("" if len(games) == 1 else "s")
    return (f"{dates}, from" if dates else "From") + f" your {basis} of the last {days} days."


def _day(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def _focus(focus: Focus | None, found: Findings) -> list[str]:
    """Say what to work on, and why."""
    if focus is None:
        return [
            "Nothing stands out clearly enough yet to give you one thing to work on. "
            "Here is a light general plan. When you have played more games, run the same command again: "
            "once something stands out, you get one focus for a week."
        ]
    lead, why = {"mistake": _mistake, "wins": _wins, "opening": _opening}[focus.kind](focus, found)
    if not why:
        why = (
            "The games looked at today do not give clear numbers for this. "
            "Practice needs time, so keep to it until the week ends."
        )
    elif len(found.games) < SMALL_SAMPLE and focus.kind != "opening":
        why += f" There are only {count_games(len(found.games))} to go by, so take this as a hint."
    return ["## Your focus this week", f"**{lead}** {why}"]


def _mistake(focus: Focus, found: Findings) -> tuple[str, str]:
    lead = LESSONS[focus.cause]
    pattern = next((p for p in found.ranked if p.key == focus.cause), None)
    if pattern is None:
        return lead, ""
    theirs = f"did it {count_times(pattern.opponents)} in the same games" if pattern.opponents else "did not do it at all"
    why = (
        f"Your mistake: {MISTAKES[focus.cause]}. You did this {count_times(pattern.occurrences)} in "
        f"{count_games(len(found.games))}. Your opponents {theirs}."
    )
    spot = next((p for p in found.points if isinstance(p, WeakSpot) and p.pattern.key == focus.cause), None)
    if spot and spot.chances:
        chances = spot.chances
        mine, others = chances.found / chances.total, chances.opponents_found / chances.opponents_total
        if chances.total > chances.opponents_total:
            why += (
                f" Part of the reason is that you had more chances. But you also missed more of them: "
                f"you found {mine:.0%} of your clear chances and they found {others:.0%} of theirs."
            )
        else:
            why += f" You found {mine:.0%} of your clear chances. They found {others:.0%} of theirs."
    elif pattern is found.ranked[0]:
        why += " Of all the kinds of mistake this tool can name, it is the one that costs you most."
    return lead, why


def _wins(focus: Focus, found: Findings) -> tuple[str, str]:
    lead = "Turn winning positions into wins."
    point = next((p for p in found.points if isinstance(p, WinsGivenAway)), None)
    if point is None:
        return lead, ""
    why = (
        f"You had a clearly winning position, by the computer's estimate, in {count_games(point.reached)}. "
        f"You did not win {point.games} of them."
    )
    if point.opponents_reached >= MIN_FOR_PERCENT:
        why += (
            f" Your opponents had one in {count_games(point.opponents_reached)} and did not win "
            f"{point.opponents_not_won}."
        )
    if point.cause and point.cause == focus.cause:
        why += (
            f" The mistake that gave the win away most often: {MISTAKES[point.cause]}, "
            f"in {point.cause_games} of the {point.games}."
        )
    return lead, why


def _opening(focus: Focus, found: Findings) -> tuple[str, str]:
    leak = next((k for k in found.leaks if _same_move(k, focus)), None)
    lead = f"Play {focus.better} instead of {focus.played} in {_position(focus.fen, leak)}."
    return lead, _costly_move(leak) if leak else ""


def _costly_move(leak: Leak) -> str:
    text = (
        f"You reached this position in {count_games(leak.reached)}. In {leak.costly} of them you played {leak.played} "
        "and it made your position worse."
    )
    return text + (few_games_hint(leak.costly) if leak.costly < MIN_OCCURRENCES else "")


def _same_move(leak: Leak, focus: Focus) -> bool:
    wanted = (_squares(focus.fen), focus.played, focus.better)
    return (_squares(leak.fen), leak.played, leak.better) == wanted


def _squares(fen: str) -> list[str]:
    """Return the position without the move counters, which differ between games."""
    return fen.split()[:4]


def _position(fen: str, leak: Leak | None) -> str:
    name = "this position"
    if leak:
        name = f"the position after {leak.moves}" if leak.moves else "the starting position"
    return f"[{name}]({board_link(fen, ' w ' in fen)})"  # the player is the one to move


def _daily(focus: Focus | None, own_positions: int) -> list[str]:
    theme, note = _theme(focus)
    steps = [
        f"- Solve [{PUZZLES[theme]}]({TRAINING}{theme}). {note}"
        "Lichess is free and needs no account. Do not guess: work out the whole answer before you move."
    ]
    if own_positions == 1:
        steps.append("- On one of the days, try your own position below.")
    elif own_positions:
        steps.append("- Try one of your own positions below. When you have done them all, start again.")
    return [f"## Every day, about {20 if own_positions else 15} minutes", "\n".join(steps)]


def _theme(focus: Focus | None) -> tuple[str, str]:
    """Return the Lichess theme to practise, and what to say if it is only the next best."""
    if focus is None:
        return MIXED, ""
    if focus.kind == "opening":
        return "opening", ""
    if focus.cause is None:  # wins given away for no known reason: keep what you have
        return "defensiveMove", ""
    theme = ACTIONS[focus.cause][1]
    return (theme, "") if theme else (MIXED, "Lichess has no puzzles for exactly this, so take a bit of everything. ")


def _own_positions(focus: Focus | None, found: Findings, shown: str, number: int) -> list[MoveFact]:
    """Return positions from the player's games that fit the focus, others each week, without the one at `shown`."""
    if focus is None:
        moves = worst_per_game(found.games, MISSED_WINS)
    elif focus.kind == "mistake":
        moves = worst_per_game(found.games, [focus.cause])
    elif focus.kind == "wins":
        # Those lost for the reason in the focus come first.
        moves = sorted(turning_points(found.games), key=lambda m: m.cause.key != focus.cause)
    else:
        early = [m for g in found.games for m in g.moves if m.move_number <= LAST_OPENING_MOVE and m.loss >= MISTAKE]
        moves = sorted(early, key=lambda m: m.loss, reverse=True)
    different = {}
    for move in moves:
        if _squares(move.fen) != _squares(shown):
            different.setdefault(" ".join(_squares(move.fen)), move)
    return _turn(list(different.values()), PRACTICE * (number - 1))[:PRACTICE]


def _turn(items: list, steps: int) -> list:
    """Move the first items to the end, so that each week starts at another one."""
    start = steps % len(items) if items else 0
    return items[start:] + items[:start]


def _questions(focus: Focus | None, positions: list[MoveFact]) -> list[str]:
    if not positions:
        return []
    if focus is None:
        question = "You could win something or force checkmate here. Find the first move."
    elif focus.kind == "wins":
        question = "Here you gave away a game that you had been winning. Find a better move than the one you played."
    elif focus.kind == "opening":
        question = f"You made a mistake here, in your first {LAST_OPENING_MOVE} moves. Find a better move."
    else:
        question = QUESTIONS[focus.cause]
    lines = [
        f"{count}. [Board]({board_link(move.fen, move.game.player_is_white)}), move {move.move_number}, "
        f"you have {'White' if move.game.player_is_white else 'Black'}"
        for count, move in enumerate(positions, start=1)
    ]
    return ["## Your own positions", f"{question} The answers are at the end.", "\n".join(lines)]


def _answers(positions: list[MoveFact]) -> list[str]:
    if not positions:
        return []
    lines = [
        f"{count}. {move.best} (you played {move.played}). [Game]({move.game.id})"
        for count, move in enumerate(positions, start=1)
    ]
    return ["## Answers", "These are the computer's moves. Sometimes another move is good too.", "\n".join(lines)]


def _task(focus: Focus | None, found: Findings, number: int) -> tuple[list[str], str]:
    """Return the task for the week, and the position whose answer it gives away."""
    if focus and focus.kind == "opening":
        text = (
            f"Open {_position(focus.fen, None)} and play {focus.better} on the board. Look at how your opponent could "
            "answer and what you would play next. Repeat it until you know it without thinking."
        )
        return ["## Once this week", text], focus.fen
    # The costliest move to change comes first, and then the lessons, so that they do not wait for weeks.
    options = _turn([*found.leaks[:1], *found.lessons, *found.leaks[1:]], number - 1)
    if not options:
        return _replay(found.games), ""
    if isinstance(options[0], Lesson):
        path = options[0].path
        text = (
            f"Learn one opening you play: the {path.family}, {path.variation}, with {path.colour}. Play the line on a "
            f"board, twice.\n\n- **The idea:** {path.idea}\n- **The line:** {path.line}\n- **Watch out:** {path.watch_out}"
        )
        return ["## Once this week", text], ""
    leak = options[0]
    text = (
        f"Change one opening move. In {_position(leak.fen, leak)}, play {leak.better} instead of {leak.played}. "
        f"{_costly_move(leak)} Open the position, play {leak.better} on the board, and remember it for your next game."
    )
    return ["## Once this week", text], leak.fen


def _replay(games: list[GameFacts]) -> list[str]:
    if not games:
        return []
    lost = [g for g in games if g.game.score == 0]
    latest = max(lost or games, key=lambda g: g.game.end_time)
    return [
        "## Once this week",
        f"Replay your latest {'lost ' if lost else ''}game and decide for yourself which move mattered most. "
        f"Then compare: `gambit game {latest.game.id}`",
    ]


def _habit(focus: Focus | None, points: list[Point]) -> str:
    if focus is None:
        if any(isinstance(point, EarlyResignations) for point in points):
            return (
                "Before you resign, count the pieces and pawns: if you are only a pawn or two behind and your king is "
                "safe, play on."
            )
        return CARE
    if focus.kind == "opening":
        return "Take your time at the first move that you do not know by heart."
    action = ACTIONS[focus.cause][0] if focus.cause else CARE
    if focus.kind == "wins":
        return f"Once you are winning, slow down: {action[0].lower()}{action[1:]}"
    return action


def _ending(week: Week | None) -> list[str]:
    if week is None:
        return []
    return [
        "## When the week ends",
        f"From {_day(week.last_day + timedelta(days=1))} on, run the same command again to get your next focus. It can be "
        "the same one, if your games still point to it. To choose again sooner, add `--new`.",
    ]
