"""Write the report as Markdown."""

from datetime import datetime

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.patterns import MIN_OCCURRENCES, Chances, Context, Pattern, Rate, find_chances, find_patterns, summarise

RESIGNATIONS_SHOWN = 5
MIN_FOR_PERCENT = 20

INTRO = (
    "Win chance is the computer's estimate of how good your position is, "
    "from 0% (lost) to 100% (won). "
    "A mistake is a move that drops it by 10 points or more. "
    "The number after each example move, like (-12), is the points it dropped."
)
CAUSES = {
    "allowed_mate": "After your move, your opponent could force checkmate.",
    "missed_mate": "You could have forced checkmate, and your move gave that up.",
    "hanging": "After your move, your opponent could take material at once and come out at least 2 pawns' worth ahead.",
    "allowed_tactic": "Your move let your opponent win at least 2 pawns' worth of material within a few moves.",
    "missed_material": "You could have taken at least 2 pawns' worth of material at once.",
    "missed_tactic": "You could have won at least 2 pawns' worth of material within a few moves.",
    "missed_recapture": "Your opponent had just taken something, and you should have taken back.",
    "missed_break": "The best move was a pawn move attacking an enemy pawn.",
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
            *_chances(find_chances(games)),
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
    blocks = ["## What costs you most", INTRO + " Each mistake is counted under one cause."]
    for rank, pattern in enumerate(ranked, start=1):
        blocks += _pattern(rank, pattern, len(games))
    if not ranked:
        blocks.append(
            "Nothing repeated often enough to rank "
            f"(a pattern needs {MIN_OCCURRENCES} or more cases)."
        )
    if rare:
        blocks.append(f"Too few to rank: {', '.join(p.title for p in rare)} "
            f"(fewer than {MIN_OCCURRENCES} cases each).")
    unnamed = context.about_a_pawn + context.no_material
    if unnamed:
        blocks.append(
            f"{context.mistakes - unnamed} of your {context.mistakes} mistakes have one of these causes. "
            f"Of the rest, {context.about_a_pawn} came down to about a pawn, and {context.no_material} changed "
            "no material, such as a poor plan or a weakened king. This report cannot explain those yet."
        )
    return blocks


def _pattern(rank: int, pattern: Pattern, games: int) -> list[str]:
    per_game = pattern.total_loss / games
    points = "less than 1" if per_game < 0.5 else f"{per_game:.0f}"
    blocks = [
        f"### {rank}. {pattern.title}",
        CAUSES[pattern.key],
        f"**You {_times(pattern.occurrences)}, your opponents {_times(pattern.opponents)}.** "
        f"It costs you {points} win-chance points per game.",
    ]
    named = [(name, count) for name, count in pattern.tactics if count >= MIN_OCCURRENCES]
    if named:
        other = pattern.occurrences - sum(count for _, count in named)
        kinds = [f"{name} {count}" for name, count in named] + ([f"other {other}"] if other else [])
        blocks.append(f"By kind: {', '.join(kinds)}.")
    return [*blocks, "\n".join(_example(move) for move in pattern.examples)]


def _times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"


def _chances(chances: list[Chances]) -> list[str]:
    if not chances:
        return []

    def rate(found: int, total: int) -> str:
        return f"{found} of {total}" + (f" ({found / total:.0%})" if total >= MIN_FOR_PERCENT else "")

    rows = [
        f"| {row.kind.capitalize()} | {rate(row.found, row.total)} "
        f"| {rate(row.opponents_found, row.opponents_total)} |"
        for row in chances
    ]
    return [
        "## Chances to win material or mate",
        "Positions where one move was clearly best and won at least 2 pawns' worth of material, or forced "
        "checkmate. Your opponents are usually rated close to you, so they show what is normal.",
        "\n".join(["| Chance | You found | Opponents found |", "|---|---|---|", *rows]),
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
