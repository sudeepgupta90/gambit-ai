"""Write the report as Markdown."""

import math
from datetime import datetime

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.lines import COSTLY, LINE_GAMES, LINE_PLIES, MIN_COSTLY, MIN_REACHED, Leak, find_leaks
from gambit_ai.markdown import table
from gambit_ai.patterns import MIN_OCCURRENCES, OPENING_GAMES, Chances, Context, OpeningRow, Pattern, Score, find_chances, find_patterns, pick_practice, summarise

FINDINGS = 3
RESIGNATIONS_SHOWN = 3
MIN_MOVES = 300  # in a phase, before judging it
MIN_FOR_PERCENT = 20

INTRO = (
    "Win chance is the computer's estimate of how good your position is, from 0% (lost) to 100% (won). "
    "A mistake is a move that drops it by 10 points or more, and each mistake is counted under one cause. "
    "Your opponents are usually rated close to you, so they show what is normal."
)
FOOTNOTE = (
    "*How to read this: ± is the range that luck alone could explain, 95% of the time. "
    "Accuracy uses the Lichess formula, leaves out the opening moves everyone knows, and cannot be compared "
    "with Chess.com's. The computer's win chance assumes strong play: players below master level win such "
    "positions less often.*"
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
TRAINING = "https://lichess.org/training/"
THEMES = {
    "fork": "fork",
    "skewer": "skewer",
    "discovered attack": "discoveredAttack",
    "pin": "pin",
    "promotion": "promotion",
}
# What to do about each cause, and the Lichess puzzles that train it.
ACTIONS = {
    "allowed_mate": ("Before each move, look at every check your opponent could give next.", "mate"),
    "missed_mate": ("Look at every check first, even the ones that seem to lose a piece.", "mate"),
    "hanging": ("Before each move, ask what your opponent can take.", "hangingPiece"),
    "allowed_tactic": (
        "Before each move, look for your opponent's checks, captures and double attacks.", "defensiveMove"
    ),
    "missed_material": ("On every turn, check which enemy pieces are undefended.", "hangingPiece"),
    "missed_tactic": ("On every turn, look at your own checks, captures and double attacks first.", "advantage"),
    "missed_recapture": ("When your opponent takes something, look at taking back before anything else.", None),
    "missed_break": ("When you have no clear plan, look for a pawn move that attacks an enemy pawn.", None),
}
HINTS = {
    "fork": "Two targets at once",
    "skewer": "Two pieces on one line",
    "discovered attack": "Move one piece to open a line for another",
    "pin": "A piece that cannot move",
    "promotion": "A pawn that wants to become a queen",
}
CAUSE_HINTS = {
    "missed_mate": "There is a forced checkmate",
    "missed_material": "Something can be taken",
    "missed_tactic": "Material can be won in a few moves",
}
REPEATED_LINES = (
    f"The longest line you repeated in each opening, up to move {LINE_PLIES // 2} and in at least {LINE_GAMES} games. "
    "If several are that long, this is the one you played most:"
)
PHASES = {"opening": "Opening (to move 10)", "middlegame": "Middlegame", "endgame": "Endgame (few pieces left)"}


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
            *_practice(pick_practice(games)),
            *_chances(find_chances(games)),
            *_openings(context.openings),
            *_leaks(find_leaks(games)),
            *_numbers(context),
            FOOTNOTE,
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
    blocks = ["## Work on these", INTRO]
    for rank, pattern in enumerate(ranked[:FINDINGS], start=1):
        blocks += _pattern(rank, pattern, len(games))
    if not ranked:
        blocks.append(
            f"Nothing repeated often enough to rank (a cause needs {MIN_OCCURRENCES} or more cases)."
        )
    others = ranked[FINDINGS:] + [p for p in rare if p.occurrences]
    if others:
        rows = [f"| {p.title} | {p.occurrences} | {p.opponents} | {p.total_loss:.0f} |" for p in others]
        blocks += ["**Also seen:**", table(["Cause", "You", "Opponents", "Win-chance points lost in total"], rows)]
    unnamed = context.about_a_pawn + context.no_material
    if unnamed:
        blocks.append(
            f"{context.mistakes - unnamed} of your {context.mistakes} mistakes have one of these causes. "
            f"Of the rest, {context.about_a_pawn} came down to a pawn or two, and {context.no_material} "
            "were about something other than material, such as a poor plan or a weakened king. This report cannot explain those yet."
        )
    return blocks


def _pattern(rank: int, pattern: Pattern, games: int) -> list[str]:
    per_game = pattern.total_loss / games
    points = "less than 1" if per_game < 0.5 else f"{per_game:.0f}"
    named = [(name, count) for name, count in pattern.tactics if count >= MIN_OCCURRENCES]
    kinds = ""
    if named:
        other = pattern.occurrences - sum(count for _, count in named)
        parts = [f"{name} {count}" for name, count in named] + ([f"other {other}"] if other else [])
        kinds = f" By kind: {', '.join(parts)}."
    action, theme = ACTIONS[pattern.key]
    if pattern.key == "missed_tactic" and named:
        theme = THEMES[named[0][0]]
    puzzles = f" Then practise with [these puzzles]({TRAINING}{theme}), 10 a day." if theme else ""
    return [
        f"### {rank}. {pattern.title}",
        CAUSES[pattern.key],
        f"**You {_times(pattern.occurrences)}, your opponents {_times(pattern.opponents)}.** "
        f"It costs you {points} win-chance points per game.{kinds}",
        "\n".join(_example(move) for move in pattern.examples),
        f"**Do this:** {action}{puzzles}",
    ]


def _practice(moves: list[MoveFact]) -> list[str]:
    if not moves:
        return []
    rows = []
    for move in moves:
        colour = "White" if move.game.player_is_white else "Black"
        board = _board(move.fen, move.game.player_is_white)
        hint = HINTS.get(move.cause.tactic) or CAUSE_HINTS[move.cause.key]
        rows.append(f"| {move.move_number}, {colour} | [Board]({board}) | {hint} | [Game]({move.game.id}) |")
    return [
        "## Try these",
        "Wins you missed, from your own games. Find the move on the board before you open the game.",
        table(["Move", "Position", "Hint", "Check yourself"], rows),
    ]


def _example(move: MoveFact) -> str:
    return (
        f"- [Move {move.move_number}]({move.game.id}): "
        f"played {move.played}, better was {move.best} (-{move.loss:.0f})"
    )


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
        "## Tactics",
        "Positions where one move was clearly best and won at least 2 pawns' worth of material, or forced "
        f"checkmate. Rows with fewer than {MIN_FOR_PERCENT} chances are too small to judge.",
        table(["Chance", "You found", "Opponents found"], rows),
    ]


def _openings(openings: list[OpeningRow]) -> list[str]:
    if not openings:
        return []

    def line(row: OpeningRow, name: str) -> str:
        chance = "-" if row.win_chance_move_13 is None else f"{row.win_chance_move_13:.0f}%"
        mistakes = f"{row.mistakes / row.moves:.0%}" if row.moves else "-"
        return f"| {name} | {row.score.games} | {_percent(row.score)} | {chance} | {mistakes} |"

    rows = []
    for row in openings:
        rows.append(line(row, f"{row.name} ({row.colour})"))
        rows += [line(variation, f"- {variation.name}") for variation in row.variations]
    lines = [
        f"- {row.name} ({row.colour}): {row.line.label} ({_games(row.line.games)}, score {_percent(row.line)})"
        for row in openings
        if row.line
    ]
    return [
        "## Openings",
        "Openings and variations you reached at least 10 times. If your win chance at move 13 is good but your "
        "score is not, the opening is not the problem.",
        table(["Opening", "Games", "Score", "Win chance at move 13", "Mistakes up to move 12"], rows),
        *([REPEATED_LINES, "\n".join(lines)] if lines else []),
    ]


def _leaks(leaks: list[Leak]) -> list[str]:
    if not leaks:
        return []
    rows = [
        f"| [{leak.moves or 'Start'}]({_board(leak.fen, leak.white)}) | {_games(leak.reached)} "
        f"| {leak.played} ({_games(leak.costly)}) | **{leak.better}** | {leak.average_loss:.0f} |"
        for leak in leaks
    ]
    return [
        "### Opening moves to change",
        f"Positions you reached in {MIN_REACHED} or more games, where the same move cost you {COSTLY} or more points of "
        f"win chance in at least {MIN_COSTLY} games. The games and points beside each move count only those games. "
        "The move to play instead was the computer's choice in most of the games that reached the position.",
        table(["Position after", "Reached in", "Costly move", "Play instead", "Win-chance points lost, on average"], rows),
    ]


def _board(fen: str, white: bool) -> str:
    """Link to a board without an engine, seen from the player's side."""
    return f"https://lichess.org/editor/{fen.replace(' ', '_')}?color={'white' if white else 'black'}"


def _numbers(context: Context) -> list[str]:
    colours = [row for row in context.colours if row.games]
    blocks = [
        "## Your games in numbers",
        table(["Colour", "Games", "Score"], [f"| {r.label} | {r.games} | {_percent(r)} |" for r in colours]),
    ]
    if len(colours) == 2 and min(row.games for row in colours) >= OPENING_GAMES:
        white, black = colours
        if abs(white.score - black.score) <= math.hypot(white.margin, black.margin):
            blocks.append("No clear difference between the colours.")
        else:
            blocks.append(f"You score clearly better as {max(colours, key=lambda r: r.score).label}.")

    rows = []
    for phase in context.phases:
        mine, theirs = phase.mine, phase.opponents
        if min(mine.moves, theirs.moves) >= MIN_MOVES:
            rows.append(
                f"| {PHASES[phase.label]} | {mine.accuracy:.0f} | {theirs.accuracy:.0f} "
                f"| {mine.mistakes / mine.moves:.0%} | {theirs.mistakes / theirs.moves:.0%} |"
            )
        elif mine.moves:
            rows.append(f"| {PHASES[phase.label]} | too few moves to judge | | | |")
    if rows:
        headings = ["Phase", "Your accuracy", "Opponents", "Your moves that were mistakes", "Opponents"]
        blocks.append(table(headings, rows))

    if context.reached_winning:
        blocks.append(
            f"You reached a winning position in {_games(context.reached_winning)} and did not win "
            f"{context.winning_not_won} of them. Winning means a win chance of 80% or more on your turn."
        )
    early = sorted(context.early_resignations, key=lambda g: g.final_win_chance, reverse=True)
    if early:
        links = ", ".join(
            f"[{_date(g.game.end_time)}]({g.game.id}) ({g.final_win_chance:.0f}%)"
            for g in early[:RESIGNATIONS_SHOWN]
        )
        blocks.append(
            f"You resigned early in {len(early)} of the {_games(context.resignations)} you resigned: "
            f"your win chance was still 35% or more. For example: {links}."
        )
    return blocks


def _games(count: int) -> str:
    return f"{count} game" + ("" if count == 1 else "s")


def _percent(score: Score) -> str:
    return f"{score.score:.0%} ±{100 * score.margin:.0f}"
