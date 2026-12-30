"""Write as Markdown whether the player's weaknesses are shrinking."""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from gambit_ai.compare import MOST_GAMES, Tally, games_needed, moved, rate
from gambit_ai.facts import GameFacts
from gambit_ai.focus import Change, Chosen, Focus
from gambit_ai.learning import MIN_CASES, chances_for
from gambit_ai.markdown import table
from gambit_ai.patterns import TITLES, find_chances, own_moves, reached_winning
from gambit_ai.plan import lesson
from gambit_ai.scoring import accuracy
from gambit_ai.week import same_squares
from gambit_ai.wording import SMALL_SAMPLE, count_games, share

BEFORE = 180  # days before a focus, to compare with
FOCUSES = 3
# How rarely luck may move a number as far in one direction before the change is called real.
LUCK = 0.005  # 1 in 100 for both directions; 12 weekly looks at one focus then raise a false alarm in under 5%
LUCK_OF_MANY = 0.00125  # ten numbers are compared at once; 12 weekly looks then raise a false alarm in about 4%

SHRINKING, GROWING = "shrinking", "growing"
BETTER, WORSE = "better", "worse"
NO_CHANGE, TOO_EARLY, TOO_RARE = "no clear change yet", "too early to tell", "cannot be judged"
NO_CLAIM = {NO_CHANGE, TOO_EARLY, TOO_RARE}
WINS = "wins"  # winning positions that were not won; the other keys are kinds of mistake

INTRO = (
    "Numbers like these go up and down by luck alone. A change is only called real here if luck would hardly ever "
    "explain it."
)


@dataclass(frozen=True)
class Verdict:
    answer: str
    needed: int | None = None  # games since, to see a drop by half; None if no number would do
    doubt: str = ""  # why a change in the number of missed chances proves nothing


def first_day(history: Sequence[Chosen], days: int, today: date) -> date:
    """Return the first day whose games are needed."""
    earliest = min((chosen.started for chosen in recent_focuses(history)), default=None)
    recent = today - timedelta(days=days)
    return min(recent, earliest - timedelta(days=BEFORE)) if earliest else recent


def recent_focuses(history: Sequence[Chosen]) -> list[Chosen]:
    """Return the last few different focuses, the latest first, each with the day it was first chosen."""
    recent = []
    for chosen in reversed(history):
        place = next((i for i, other in enumerate(recent) if _same_focus(chosen.focus, other.focus)), None)
        if place is None:
            recent.append(chosen)
        else:
            recent[place] = replace(recent[place], started=chosen.started)
    return recent[:FOCUSES]


def _same_focus(focus: Focus, other: Focus) -> bool:
    """Whether both measure the same thing."""
    if focus.kind != other.kind:
        return False
    if focus.kind == "opening":
        return focus.change.played == other.change.played and same_squares(focus.change.fen, other.change.fen)
    return focus.kind == WINS or focus.cause == other.cause


def render_progress(
    games: list[GameFacts],
    history: Sequence[Chosen],
    days: int,
    notices: list[str],
    username: str,
    time_class: str,
    now: datetime,
    site_option: str = "",  # what `gambit plan` needs for the site of these games
) -> str:
    """Return what changed since each focus began, and in the newer half of the last `days` days."""
    kind = "" if time_class == "all" else f"{time_class} "
    blocks = [f"# Progress for {username}", *[f"**Note:** {notice}" for notice in notices]]
    if not games:
        return "\n\n".join([*blocks, f"There are no {kind}games from the last {days} days."]) + "\n"
    return "\n\n".join([
        *blocks,
        INTRO,
        "## What you worked on",
        *_worked_on(games, history, time_class, now, site_option),
        *_halves(games, days, now),
    ]) + "\n"


def _worked_on(
    games: list[GameFacts], history: Sequence[Chosen], time_class: str, now: datetime, site_option: str
) -> list[str]:
    focuses = recent_focuses(history)
    if not focuses:
        option = site_option + ("" if time_class == "all" else f" --time-class {time_class}")
        games_of = "" if time_class == "all" else f" for {time_class} games"
        return [
            f"You have no focus{games_of} yet. `gambit plan{option}` gives you one thing to work on, and this page then "
            "follows it."
        ]
    pace = _games_a_week(games, now)
    blocks = []
    for number, chosen in enumerate(focuses):
        started = chosen.started
        before = [g for g in games if started - timedelta(days=BEFORE) <= _day(g) < started]
        since = [g for g in games if _day(g) >= started]
        blocks += [
            f"### {lesson(chosen.focus)}",
            f"{'An earlier' if number else 'Your latest'} focus, first chosen on {started.day} {started:%b %Y}.",
        ]
        if chosen.focus.kind == "opening":
            blocks.append(_opening(chosen.focus.change, before, since))
        else:
            key = chosen.focus.cause if chosen.focus.kind == "mistake" else WINS
            blocks += [_numbers(key, before, since), _explain(judge(key, before, since, LUCK), len(since), pace)]
    return blocks


def _day(facts: GameFacts) -> date:
    return datetime.fromtimestamp(facts.game.end_time).date()


def _games_a_week(games: list[GameFacts], now: datetime) -> float:
    times = [g.game.end_time for g in games if g.game.end_time >= (now - timedelta(days=BEFORE)).timestamp()]
    if not times:
        return 0.0
    return len(times) / max(1.0, (now.timestamp() - min(times)) / timedelta(weeks=1).total_seconds())


def judge(key: str, before: list[GameFacts], since: list[GameFacts], luck: float) -> Verdict:
    """Say whether this kind of mistake, or the wins given away, became rarer or more common."""
    old, new = _tallies(key, before), _tallies(key, since)
    needed = games_needed(old, luck)
    if needed is None:
        return Verdict(TOO_RARE)
    if len(since) < needed:
        return Verdict(TOO_EARLY, needed)
    direction = moved(old, new, luck)
    doubt = _doubt(key, before, since, direction) if direction else ""
    if not direction or doubt:
        return Verdict(NO_CHANGE, needed, doubt)
    return Verdict(GROWING if direction > 0 else SHRINKING, needed)


def _tallies(key: str, games: list[GameFacts], opponent: bool = False) -> list[Tally]:
    """Return for each game how often it happened, and how often it could have."""
    if key == WINS:
        reached = [reached_winning(g, opponent) for g in games]
        won = [g.game.score == (0 if opponent else 1) for g in games]
        return [(int(had and not win), int(had)) for had, win in zip(reached, won)]
    sides = [g.opponent_moves if opponent else g.moves for g in games]
    return [(sum(m.cause is not None and m.cause.key == key for m in moves), len(moves)) for moves in sides]


def _doubt(key: str, before: list[GameFacts], since: list[GameFacts], direction: int) -> str:
    """Return why more or fewer missed chances may only mean more or fewer chances, or nothing if they do not."""
    old, new = (chances_for(key, find_chances(games)) for games in (before, since))
    if old is None:
        return ""
    if min(old.total, new.total) < MIN_CASES:
        return "There are too few clear chances to check whether you find more of them."
    if direction * (new.found / new.total - old.found / old.total) < 0:
        return ""
    if direction < 0:
        return "You missed fewer, but you did not find a larger share, so you may just have had fewer chances."
    return "You missed more, but you did not find a smaller share, so you may just have had more chances."


def _numbers(key: str, before: list[GameFacts], since: list[GameFacts]) -> str:
    """Return a table with the player and the opponents in both periods."""
    if key == WINS:
        headings = ["", "Games", "Winning positions you did not win", "Opponents"]
    else:
        headings = ["", "Games", "You, per 100 moves", "Opponents, per 100 moves"]
    rows = []
    for label, games in ((f"The {BEFORE} days before", before), ("Since then", since)):
        sides = [_tallies(key, games), _tallies(key, games, opponent=True)]
        chances = chances_for(key, find_chances(games))
        if key == WINS:
            cells = [share(*(sum(column) for column in zip(*side))) if side else "–" for side in sides]
        else:
            cells = [_per_100(side) for side in sides]
        if chances:
            cells += [share(chances.found, chances.total), share(chances.opponents_found, chances.opponents_total)]
        rows.append(f"| {label} | {len(games)} | {' | '.join(cells)} |")
    if chances:
        headings += ["Clear chances you found", "Opponents found"]
    return table(headings, rows)


def _per_100(tallies: list[Tally]) -> str:
    average = rate(tallies)
    return "–" if average is None else f"{100 * average:.2f}"


def _explain(verdict: Verdict, played: int, pace: float) -> str:
    if verdict.answer == SHRINKING:
        return (
            "**Shrinking.** Luck alone would hardly ever explain a drop like this. Some drop was to be expected, "
            "because this was chosen when the number was high."
        )
    if verdict.answer == GROWING:
        return "**Growing.** Luck alone would hardly ever explain a rise like this."
    if verdict.answer == NO_CHANGE:
        return (
            f"**No clear change yet.** {verdict.doubt or 'Luck alone could explain the difference.'} This does not mean "
            "that your practice did not work: a small change needs many more games to show."
        )
    if verdict.answer == TOO_RARE:
        return (
            "**This cannot be judged.** It happened too rarely, or in too few games, before you started. Even "
            f"{MOST_GAMES} more games would probably not tell a drop by half from luck."
        )
    text = (
        f"**Too early to tell.** A drop by half needs about {verdict.needed} games to show, and you have played "
        f"{played} since then."
    )
    if not pace:
        return text
    weeks = math.ceil((verdict.needed - played) / pace)
    wait = "more than a year" if weeks > 52 else "about 1 more week" if weeks == 1 else f"about {weeks} more weeks"
    return f"{text} At your pace, that is {wait}."


def _opening(change: Change, before: list[GameFacts], since: list[GameFacts]) -> str:
    (reached, repeated), (reached_since, repeated_since) = (_visits(change, games) for games in (before, since))
    text = (
        f"In the {BEFORE} days before, you reached this position in {count_games(reached)} and played {change.played} "
        f"in {repeated} of them. "
    )
    if not reached_since:
        return f"{text}Since then you have not reached it."
    return (
        f"{text}Since then you reached it in {count_games(reached_since)} and played {change.played} in "
        f"{repeated_since}. These are plain counts, not proof of a change."
    )


def _visits(change: Change, games: list[GameFacts]) -> tuple[int, int]:
    """Return in how many games the position was reached, and in how many the move was played there."""
    visits = [[m.played for m in g.moves if same_squares(m.fen, change.fen)] for g in games]
    return sum(bool(played) for played in visits), sum(change.played in played for played in visits)


def _halves(games: list[GameFacts], days: int, now: datetime) -> list[str]:
    """Compare the newer half of the last `days` days with the older half."""
    half = f"{days / 2:g}"
    first, middle = ((now - timedelta(days=length)).timestamp() for length in (days, days / 2))
    before = [g for g in games if first <= g.game.end_time < middle]
    since = [g for g in games if g.game.end_time >= middle]
    heading = f"## The last {half} days against the {half} days before"
    if not before or not since:
        there = "is" if len(since) == 1 else "are"
        return [
            heading,
            f"There {there} {count_games(len(since))} in the last {half} days and there {'is' if len(before) == 1 else 'are'} "
            f"{len(before)} in the {half} days before, so there is nothing to compare.",
        ]
    changes = [_change("Score", _score, before, since, "{:.0%}"), _change("Accuracy", _accuracy, before, since, "{:.1f}")]
    for key, title in TITLES.items():
        numbers = [_per_100(_tallies(key, games, opponent)) for opponent in (False, True) for games in (before, since)]
        changes.append((title, numbers, judge(key, before, since, LUCK_OF_MANY).answer))
    real = [(title, answer) for title, _, answer in changes if answer not in NO_CLAIM]
    if real:
        named = ", ".join(f"{title[0].lower()}{title[1:]} ({answer})" for title, answer in real)
        summary = f"Changes that luck alone would hardly ever explain: {named}."
    elif all(answer in (TOO_EARLY, TOO_RARE) for _, _, answer in changes):
        summary = "With this few games, it is too early to tell."
    else:
        summary = "No change is clear enough to call real."
    headings = [
        "", f"Before ({count_games(len(before))})", f"Now ({count_games(len(since))})", "Opponents before",
        "Opponents now", "Change",
    ]
    rows = [
        f"| {title} | {' | '.join(numbers)} | {f'**{answer}**' if (title, answer) in real else answer} |"
        for title, numbers, answer in changes
    ]
    return [
        heading,
        "Score is the share of the points. The kinds of mistake are counted per 100 moves. “Too early to tell” means "
        "that there are too few newer games to notice even a drop by half. “Cannot be judged” means that it happened too "
        "rarely in the older games. A longer `--days` can help.",
        table(headings, rows),
        summary,
    ]


def _change(
    title: str, tally: Callable[[GameFacts, bool], Tally], before: list[GameFacts], since: list[GameFacts], form: str
) -> tuple[str, list[str], str]:
    """Return the title, the numbers of both sides in both periods, and whether the player's became better or worse."""
    sides = [[tally(g, opponent) for g in games] for opponent in (False, True) for games in (before, since)]
    numbers = ["–" if (average := rate(side)) is None else form.format(average) for side in sides]
    if min(len(before), len(since)) < SMALL_SAMPLE:
        return title, numbers, TOO_EARLY
    return title, numbers, {1: BETTER, -1: WORSE, 0: NO_CHANGE}[moved(sides[0], sides[1], LUCK_OF_MANY)]


def _score(facts: GameFacts, opponent: bool) -> Tally:
    return (1 - facts.game.score if opponent else facts.game.score), 1


def _accuracy(facts: GameFacts, opponent: bool) -> Tally:
    moves = own_moves(facts, facts.opponent_moves if opponent else facts.moves)
    return sum(accuracy(m.loss) for m in moves), len(moves)
