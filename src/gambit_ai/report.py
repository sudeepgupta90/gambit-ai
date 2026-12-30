"""Write the report as Markdown."""

from datetime import datetime

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.patterns import MIN_OCCURRENCES, Context, Pattern, Rate, find_patterns, summarise

RESIGNATIONS_SHOWN = 5

INTRO = (
    "Win chance is the computer's estimate of how good your position is, "
    "from 0% (lost) to 100% (won). "
    "A mistake is a move that drops it by 10 points or more. "
    "The number after each example move, like (-12), is the points it dropped."
)
# For each pattern: what it means, and what its count is out of.
PATTERNS = {
    "hanging": (
        "A mistake that let your opponent win material worth at least 2 pawns more than you had just taken.",
        "moves you played",
    ),
    "missed_material": (
        "A mistake where the best move would have won material (2 pawns' worth or more, beyond an even trade).",
        "chances to win material",
    ),
    "missed_break": (
        "The best move was a pawn move attacking an enemy pawn. Missing it cost 5 points or more.",
        "chances to play such a move",
    ),
}
PHASES = {
    "opening": "Opening (up to move 10)",
    "middlegame": "Middlegame",
    "endgame": "Endgame (few pieces left)",
}


def render(games: list[GameFacts], days: int, notices: list[str], username: str, time_class: str) -> str:
    """Return the report on the player's games of the last `days` days."""
    kind = "" if time_class == "all" else f"{time_class} "
    blocks = [f"# Chess report for {username}: last {days} days"]
    notes = [f"**Note:** {notice}" for notice in notices]
    if not games:
        blocks += [*notes, f"No {kind}games to report from the last {days} days."]
    else:
        context = summarise(games)
        blocks += [
            _header(games, kind),
            *notes,
            *_patterns(games, context),
            *_winning(context),
            *_resignations(context),
            *_rates("Mistakes by game phase", context.phases, PHASES),
            *_time(context),
            *_openings(context),
        ]
    return "\n\n".join(blocks) + "\n"


def _header(games: list[GameFacts], kind: str) -> str:
    times = [g.game.end_time for g in games]
    first, last = _date(min(times)), _date(max(times))
    dates = first if first == last else f"{first} to {last}"
    scores = [g.game.score for g in games]
    count = f"{len(games)} {kind}game" + ("" if len(games) == 1 else "s")
    return (
        f"{count}, {dates}: {scores.count(1)} won, "
        f"{scores.count(0.5)} drawn, {scores.count(0)} lost."
    )


def _date(timestamp: int) -> str:
    date = datetime.fromtimestamp(timestamp)
    return f"{date.day} {date:%b %Y}"


def _patterns(games: list[GameFacts], context: Context) -> list[str]:
    ranked, rare = find_patterns(games)
    blocks = ["## What costs you most", INTRO]
    for rank, pattern in enumerate(ranked, start=1):
        blocks += _pattern(rank, pattern, len(games))
    if ranked:
        blocks.append("One move can count in more than one pattern.")
    else:
        blocks.append(
            "Nothing repeated often enough to rank "
            f"(a pattern needs {MIN_OCCURRENCES} or more cases)."
        )
    if rare:
        blocks.append(f"Too few to rank: {', '.join(p.title for p in rare)} "
            f"(fewer than {MIN_OCCURRENCES} cases each).")
    uncovered = context.mistakes - context.covered_mistakes
    if uncovered:
        blocks.append(
            f"These kinds of mistake, common or rare, cover {context.covered_mistakes} of your {context.mistakes} mistakes. "
            f"The other {uncovered} fit none of them yet."
        )
    return blocks


def _pattern(rank: int, pattern: Pattern, games: int) -> list[str]:
    meaning, out_of = PATTERNS[pattern.key]
    per_game = pattern.total_loss / games
    points = "less than 1" if per_game < 0.5 else f"{per_game:.0f}"
    return [
        f"### {rank}. {pattern.title}",
        meaning,
        f"**{pattern.occurrences} of {pattern.opportunities} {out_of}.** "
        f"It costs you {points} win-chance points per game.",
        "\n".join(_example(move) for move in pattern.examples),
    ]


def _example(move: MoveFact) -> str:
    return (
        f"- [Move {move.move_number}]({move.game.id}): "
        f"played {move.played}, better was {move.best} (-{move.loss:.0f})"
    )


def _winning(context: Context) -> list[str]:
    if not context.reached_winning:
        return []
    return [
        "## Winning positions not won",
        "A winning position means a win chance of 80% or more on your turn.",
        "Games with a winning position that you did not win: "
        f"{context.winning_not_won} of {context.reached_winning}.",
    ]


def _resignations(context: Context) -> list[str]:
    early = sorted(context.early_resignations, key=lambda g: g.final_win_chance, reverse=True)
    if not early:
        return []
    lines = [
        f"- [{_date(g.game.end_time)}]({g.game.id}): win chance {g.final_win_chance:.0f}%"
        for g in early[:RESIGNATIONS_SHOWN]
    ]
    blocks = [
        "## Early resignations",
        "Games you resigned while your win chance was still 35% or more: "
        f"{len(early)} of {context.resignations}.",
        "\n".join(lines),
    ]
    if len(early) > RESIGNATIONS_SHOWN:
        blocks.append(f"And {len(early) - RESIGNATIONS_SHOWN} more.")
    return blocks


def _rates(heading: str, rates: list[Rate], labels: dict[str, str]) -> list[str]:
    lines = [
        f"- {labels.get(r.label, r.label)}: {r.mistakes / r.moves:.0%} "
        f"({r.mistakes} of {r.moves} moves)"
        for r in rates
        if r.moves
    ]
    if not lines:
        return []
    return [f"## {heading}", "How many of your moves were mistakes:", "\n".join(lines)]


def _time(context: Context) -> list[str]:
    blocks = _rates("Mistakes by time taken on the move", context.time_spent, {})
    if blocks:
        blocks.append("Fast moves are often the easy ones, so this shows a link, not a cause.")
    return blocks


def _openings(context: Context) -> list[str]:
    if not context.openings:
        return []
    lines = []
    for row in context.openings:
        chance = row.win_chance_move_11
        lines.append(
            f"- {row.family} as {row.colour}: {row.games} games, score {row.score:.0%}, "
            f"win chance at move 11: {'-' if chance is None else f'{chance:.0f}%'}"
        )
    return [
        "## Openings",
        "Openings you played at least 10 times. Score counts a win as 1 and a draw as half.",
        "\n".join(lines),
    ]
