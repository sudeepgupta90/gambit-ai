"""Write the study plan for one week as Markdown."""

from datetime import date, timedelta

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.focus import Change, Focus, Learn, Replay, Task, Week
from gambit_ai.learning import EarlyResignations, Point, WeakSpot, WinsGivenAway
from gambit_ai.lines import Leak
from gambit_ai.paths import PATHS
from gambit_ai.patterns import MIN_OCCURRENCES, TITLES
from gambit_ai.scoring import LAST_OPENING_MOVE
from gambit_ai.week import Findings, same_squares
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
# Why to solve puzzles in which the player does what the opponent did in the games.
OTHER_SIDE = {
    "hanging": "There you do the taking, which helps you see what your opponent can take from you. ",
    "allowed_mate": "There you give checkmate, which helps you see one coming. ",
}
CARE = "Before each move, ask what your opponent can take."


def render_plan(
    found: Findings, week: Week, days: int, notices: list[str], username: str, time_class: str
) -> str:
    """Return the plan for this week, or a general one if there is no focus."""
    kind = "" if time_class == "all" else f"{time_class} "
    focus = week.focus
    loaded = {(move.game.id, move.ply): move for game in found.games for move in game.moves}
    positions = [loaded[place] for place in week.positions if place in loaded]
    return "\n\n".join([
        f"# Study plan for {username}",
        _basis(found.games, week, kind, days),
        *[f"**Note:** {notice}" for notice in notices],
        *_focus(focus, found),
        *_daily(focus, len(positions)),
        *_questions(focus, positions),
        *_task(week, found),
        "## In every game",
        _habit(focus, found.points),
        *_ending(week),
        *_answers(positions),
    ]) + "\n"


def _basis(games: list[GameFacts], week: Week, kind: str, days: int) -> str:
    dates = f"{_day(week.started)} to {_day(week.last_day)}" if week.focus else ""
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
    why = {"mistake": _mistake, "wins": _wins, "opening": _opening}[focus.kind](focus, found)
    if not why:
        why = (
            "The games looked at today do not give clear numbers for this. "
            "Practice needs time, so keep to it until the week ends."
        )
    elif len(found.games) < SMALL_SAMPLE and focus.kind != "opening":
        why += f" There are only {count_games(len(found.games))} to go by, so take this as a hint."
    return ["## Your focus this week", f"**{lesson(focus)}** {why}"]


def lesson(focus: Focus) -> str:
    """Say in one sentence what to work on."""
    if focus.kind == "opening":
        return f"Play {focus.change.better} instead of {focus.change.played} in {_position(focus.change)}."
    return LESSONS[focus.cause] if focus.kind == "mistake" else "Turn winning positions into wins."


def _mistake(focus: Focus, found: Findings) -> str:
    pattern = next((p for p in found.ranked if p.key == focus.cause), None)
    if pattern is None:
        return ""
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
        why += (
            f" Of the {len(TITLES)} kinds of mistake that a plan can work on, this one cost you the most winning chances."
        )
    return why


def _wins(focus: Focus, found: Findings) -> str:
    point = next((p for p in found.points if isinstance(p, WinsGivenAway)), None)
    if point is None:
        return ""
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
    return why


def _opening(focus: Focus, found: Findings) -> str:
    leak = _current(focus.change, found)
    return _costly_move(leak) if leak else ""


def _costly_move(leak: Leak) -> str:
    text = (
        f"You reached this position in {count_games(leak.reached)}. In {leak.costly} of them you played {leak.played} "
        "and it made your position worse."
    )
    return text + (few_games_hint(leak.costly) if leak.costly < MIN_OCCURRENCES else "")


def _current(change: Change, found: Findings) -> Leak | None:
    """Return the same move to change with its numbers of today, if the games still show it."""
    for leak in found.leaks:
        if same_squares(leak.fen, change.fen) and (leak.played, leak.better) == (change.played, change.better):
            return leak
    return None


def _position(change: Change) -> str:
    name = f"the position after {change.moves}" if change.moves else "the starting position"
    return f"[{name}]({board_link(change.fen, ' w ' in change.fen)})"  # the player is the one to move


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
    if theme is None:
        return MIXED, "Lichess has no puzzles for exactly this, so take a bit of everything. "
    return theme, OTHER_SIDE.get(focus.cause, "")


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
    return ["## Your own positions", f"{question} The answers, at the end, are the computer's moves.", "\n".join(lines)]


def _answers(positions: list[MoveFact]) -> list[str]:
    if not positions:
        return []
    lines = [
        f"{count}. {move.best} (you played {move.played}). [Game]({move.game.id})"
        for count, move in enumerate(positions, start=1)
    ]
    return ["## Answers", "Sometimes another move is good too.", "\n".join(lines)]


def _task(week: Week, found: Findings) -> list[str]:
    if week.task is None:
        return []
    is_focus = week.focus is not None and week.focus.kind == "opening"
    return ["## Once this week", _practise(week.task) if is_focus else _describe(week.task, found)]


def _practise(change: Change) -> str:
    return (
        f"Open {_position(change)} and play {change.better} on the board. Look at how your opponent could "
        "answer and what you would play next. Repeat it until you know it without thinking."
    )


def _describe(task: Task, found: Findings) -> str:
    if isinstance(task, Replay):
        return (
            f"Replay {'a game you lost' if task.lost else 'one of your games'} and decide for yourself which move "
            f"mattered most. Then compare: `gambit game {task.game}`"
        )
    if isinstance(task, Learn):
        [path] = [p for p in PATHS if Learn(p.colour, p.family, p.variation) == task]
        return (
            f"Learn one opening you play: the {path.family}, {path.variation}, with {path.colour}. Play the line on a "
            f"board, twice.\n\n- **The idea:** {path.idea}\n- **The line:** {path.line}\n- **Watch out:** {path.watch_out}"
        )
    leak = _current(task, found)
    return (
        f"Change one opening move. In {_position(task)}, play {task.better} instead of {task.played}. "
        f"{_costly_move(leak) + ' ' if leak else ''}Open the position, play {task.better} on the board, and remember it "
        "for your next game."
    )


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


def _ending(week: Week) -> list[str]:
    if week.focus is None:
        return []
    return [
        "## When the week ends",
        f"From {_day(week.last_day + timedelta(days=1))} on, run the same command again to get your next focus. It can be "
        "the same one, if your games still point to it. To choose again sooner, add `--new`.",
    ]
