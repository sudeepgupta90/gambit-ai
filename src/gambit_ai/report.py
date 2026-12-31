"""Write the report as Markdown."""

import math
from datetime import datetime

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.learning import (
    EarlyResignations,
    FineOpenings,
    OpeningMove,
    Point,
    SlowOpening,
    WeakSpot,
    WinsGivenAway,
    find_points,
)
from gambit_ai.lines import COSTLY, LINE_GAMES, LINE_PLIES, MIN_COSTLY, MIN_REACHED, Leak, find_leaks
from gambit_ai.markdown import table
from gambit_ai.paths import PLAN_BY_MOVE, Lesson
from gambit_ai.patterns import (
    AHEAD,
    EARLY_RESIGNATION,
    MIN_OCCURRENCES,
    OPENING_GAMES,
    WINNING,
    Chances,
    Context,
    OpeningRow,
    Pattern,
    Score,
    Stage,
    find_chances,
    find_patterns,
    find_pawns,
    pick_practice,
    summarise,
)
from gambit_ai.scoring import LAST_OPENING_MOVE
from gambit_ai.style import (
    CASTLING,
    CHECKS,
    CLASSICAL,
    HYPERMODERN,
    MIN_GAMES,
    PACE,
    ROMANTIC,
    TAKING,
    Example,
    Habit,
    Style,
    find_style,
)
from gambit_ai.themes import ALLOWED, CENTRE, MEANINGS, Theme, find_themes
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
    share,
)

FINDINGS = 3
RESIGNATIONS_SHOWN = 3
THEMES_SHOWN = 3
MIN_MOVES = 300  # in a phase, before judging it

INTRO = (
    "Win chance is the computer's estimate of how good your position is, from 0% (lost) to 100% (won). "
    "A mistake is a move that drops it by 10 points or more, and each mistake is counted under one cause. "
    "The numbers for your opponents come only from their moves in these same games. "
    "They are usually rated close to you, so they show what is normal."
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
    "missed_recapture": "Your opponent had just taken something, and you did not take back, or did so with the wrong piece.",
    "missed_break": "The best move was a pawn move attacking an enemy pawn.",
}
THEMES = {
    "fork": "fork",
    "skewer": "skewer",
    "discovered attack": "discoveredAttack",
    "pin": "pin",
    "promotion": "promotion",
    "trapped piece": "trappedPiece",
    "removing the defender": "capturingDefender",
}
HINTS = {
    "fork": "Two targets at once",
    "skewer": "Two pieces on one line",
    "discovered attack": "Move one piece to open a line for another",
    "pin": "A piece that cannot move",
    "promotion": "A pawn that wants to become a queen",
    "trapped piece": "A piece with nowhere to go",
    "removing the defender": "A piece that guards another",
}
CAUSE_HINTS = {
    "missed_mate": "There is a forced checkmate",
    "missed_material": "Something can be taken",
    "missed_tactic": "Material can be won in a few moves",
}
PHASES = {"opening": "Opening (to move 10)", "middlegame": "Middlegame", "endgame": "Endgame (few pieces left)"}

HABITS = {
    TAKING: "Took, when that lost no material",
    CHECKS: "Gave check, when that lost no material",
    CASTLING: "Castled queenside, when castling",
    PACE: "Time for a move",
}
TENDENCIES = {
    (TAKING, -1): "You leave pieces and pawns facing each other more often than your opponents do.",
    (TAKING, 1): "You take and trade more readily than your opponents do.",
    (CHECKS, -1): "You give check less often than your opponents do.",
    (CHECKS, 1): "You give check more often than your opponents do.",
    (CASTLING, -1): "You castle queenside less often. That often depends on the opening.",
    (CASTLING, 1): "You castle queenside more often. That often depends on the opening.",
    (PACE, -1): "You decide faster.",
    (PACE, 1): "You take more time.",
}
# The link between habits and schools is a reading of chess books. No games of these players were measured.
CLOSEST = {
    ROMANTIC: (
        "the Romantics",
        "You take more and check more than your opponents. The attacking players of the 19th century also looked for "
        "forcing moves first.",
    ),
    CLASSICAL: (
        "the Classical school",
        "You take more but check less than your opponents. Capablanca also liked to trade into clear positions, and "
        "did not hurry the attack.",
    ),
    HYPERMODERN: (
        "the Hypermoderns",
        "You take less and check less than your opponents. Players like Nimzowitsch and Réti also kept the tension "
        "and waited with direct action.",
    ),
}


def render(
    games: list[GameFacts], days: int, notices: list[str], username: str, time_class: str, schools: str | None = None
) -> str:
    """Return the report on the player's games of the last `days` days.

    `schools` is the link from the report to the page about the schools of chess, if there is one.
    """
    kind = "" if time_class == "all" else f"{time_class} "
    blocks = [f"# Chess report for {username}: last {days} days"]
    notes = [f"**Note:** {notice}" for notice in notices]
    if not games:
        blocks += [*notes, f"No {kind}games to report from the last {days} days."]
    else:
        context = summarise(games)
        ranked, rare = find_patterns(games)
        chances, leaks, practice = find_chances(games), find_leaks(games), pick_practice(games)
        shown = {(m.game.id, m.ply) for m in practice + [m for p in ranked[:FINDINGS] for m in p.examples]}
        blocks += [
            _header(games, kind),
            *notes,
            *_learn(find_points(games, context, ranked, chances, leaks)),
            *_patterns(ranked, rare, find_pawns(games), context, len(games)),
            *_themes(find_themes(games, shown)),
            *_practice(practice),
            *_chances(chances),
            *_openings(context, len(games)),
            *_leaks(leaks),
            *_style(find_style(games), len(games), schools),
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


def _learn(points: list[Point]) -> list[str]:
    blocks = ["## What to learn", INTRO]
    if not points:
        return [
            *blocks,
            "Nothing stands out clearly enough yet to give as advice. The sections below show what was counted. "
            "More games will give a clearer picture.",
        ]
    lines = []
    for number, point in enumerate(points, start=1):
        lesson, evidence, action = WORDING[type(point)](point)
        lines.append(f"{number}. **{lesson}** {evidence}\n\n   **Do this:** {action}")
    return [*blocks, *lines]


def _learn_weak_spot(point: WeakSpot) -> tuple[str, str, str]:
    pattern, chances = point.pattern, point.chances
    evidence = (
        f"Your mistake: {MISTAKES[pattern.key]}. You did this {count_times(pattern.occurrences)}. "
        f"Your opponents did it {count_times(pattern.opponents)}."
    )
    if chances:
        evidence += (
            f" Counting only positions where one move was clearly best, you had {chances.total} such chances and found "
            f"{chances.found / chances.total:.0%} of them. Your opponents had {chances.opponents_total} and found "
            f"{chances.opponents_found / chances.opponents_total:.0%}."
        )
        if chances.total > chances.opponents_total:
            evidence += " So part of the gap is that you had more chances."
    theme = _theme(pattern)
    action = f"Solve 10 of [these puzzles]({TRAINING}{theme}) a day." if theme else ACTIONS[pattern.key][0]
    return LESSONS[pattern.key], evidence + _shown(pattern.examples[0]), action


def _learn_to_win(point: WinsGivenAway) -> tuple[str, str, str]:
    evidence = (
        f"You had a winning position (a win chance of {WINNING}% or more on your turn) in {count_games(point.reached)} "
        f"and did not win {point.games} of them."
    )
    if point.opponents_reached >= MIN_FOR_PERCENT:
        evidence += (
            f" Your opponents had one in {count_games(point.opponents_reached)} and did not win "
            f"{point.opponents_not_won} of them."
        )
    action = "Slow down once you are winning."
    if point.cause:
        evidence += (
            f" The mistake that gave the win away most often: {MISTAKES[point.cause]}, "
            f"in {point.cause_games} of the {point.games}."
        )
        action += f" {ACTIONS[point.cause][0]}"
    return "Turn winning positions into wins.", evidence + _shown(point.example), action


def _learn_to_play_on(point: EarlyResignations) -> tuple[str, str, str]:
    return (
        "Do not resign while you can still play.",
        f"You resigned {count_games(point.resigned)}. In {point.games} of them your win chance was still "
        f"{EARLY_RESIGNATION}% or more. Example: [this game]({point.example.game.id}), where it was "
        f"{point.example.final_win_chance:.0f}%.",
        "Before you resign, count the pieces and pawns on both sides. If you are only a pawn or two behind and your "
        "king is safe, play on.",
    )


def _learn_after_opening(point: SlowOpening) -> tuple[str, str, str]:
    row = point.row
    evidence = (
        f"After {LAST_OPENING_MOVE} moves you were ahead (a win chance of {AHEAD}% or more) in {count_games(point.games)}, "
        f"but you scored only {row.ahead.score:.0%} in them. In your other openings you scored "
        f"{row.detail.others_ahead.score:.0%} when you were ahead."
    )
    if point.games < SMALL_SAMPLE:
        evidence += few_games_hint(point.games)
    return (
        f"In the {row.name} ({row.colour}), work on what comes after the opening.",
        evidence + _shown(point.example),
        f"Keep playing this opening. Replay the games you did not win from move {LAST_OPENING_MOVE + 1} on, and look "
        "for the move where your lead went. `gambit game` with the link of a game shows it.",
    )


def _learn_openings_are_fine(point: FineOpenings) -> tuple[str, str, str]:
    return (
        "Your openings as a whole are fine. Work on what comes after them.",
        f"After {LAST_OPENING_MOVE} moves you were ahead (a win chance of {AHEAD}% or more) in {count_games(point.ahead)}, "
        f"level in {point.level} and behind (below {100 - AHEAD}%) in {point.behind}. You did not win {point.games} of "
        f"the {count_games(point.ahead)} in which you were ahead." + _shown(point.example),
        "Spend your study time on the middlegame, not on new openings.",
    )


def _learn_opening_move(point: OpeningMove) -> tuple[str, str, str]:
    leak = point.leak
    small = few_games_hint(leak.costly) if leak.costly < MIN_OCCURRENCES else ""
    position = f"the position after {leak.moves}" if leak.moves else "the starting position"
    return (
        f"Change one opening move: play {leak.better} instead of {leak.played}.",
        f"This is about [{position}]({board_link(leak.fen, leak.white)}). You reached it in {count_games(leak.reached)}. "
        f"In {leak.costly} of them you played {leak.played} and it cost you {COSTLY} points of win chance or more, "
        f"{leak.average_loss:.0f} on average.{small}",
        f"Open the position, play {leak.better} on the board, and remember it for your next game.",
    )


WORDING = {
    WeakSpot: _learn_weak_spot,
    WinsGivenAway: _learn_to_win,
    EarlyResignations: _learn_to_play_on,
    SlowOpening: _learn_after_opening,
    FineOpenings: _learn_openings_are_fine,
    OpeningMove: _learn_opening_move,
}


def _shown(move: MoveFact | None) -> str:
    """Return an example as sentences, to follow others."""
    if move is None:
        return ""
    return (
        f" Example: [move {move.move_number}]({move.game.id}), where you played {move.played}. "
        f"Better was {move.best}. It cost you {move.loss:.0f} points of win chance."
    )


def _patterns(
    ranked: list[Pattern], rare: list[Pattern], pawns: list[Pattern], context: Context, games: int
) -> list[str]:
    blocks = ["## Work on these"]
    if ranked:
        blocks.append("The kinds of mistake that cost you the most win chance in total.")
    for rank, pattern in enumerate(ranked[:FINDINGS], start=1):
        blocks += _pattern(rank, pattern, games)
    if not ranked:
        blocks.append(
            f"Nothing repeated often enough to rank (a cause needs {MIN_OCCURRENCES} or more cases)."
        )
    pawns = [p for p in pawns if p.occurrences]
    others = ranked[FINDINGS:] + pawns + [p for p in rare if p.occurrences]
    others.sort(key=lambda p: p.total_loss, reverse=True)
    if others:
        rows = [f"| {p.title} | {p.occurrences} | {p.opponents} | {p.total_loss:.0f} |" for p in others]
        blocks += ["**Also seen:**", table(["Cause", "You", "Opponents", "Win-chance points lost in total"], rows)]
    if pawns:
        blocks.append("Mistakes about a single pawn are only counted here, because they decide fewer games.")
    unnamed = context.about_a_pawn + context.no_material
    if unnamed:
        blocks.append(
            f"{context.mistakes - unnamed} of your {context.mistakes} mistakes have one of these causes. "
            f"This report cannot explain the other {unnamed} yet: {context.about_a_pawn} were partly about a pawn or two, "
            f"and {context.no_material} were about something other than material, such as a poor plan or a weakened king."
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
    action, theme = ACTIONS[pattern.key][0], _theme(pattern)
    puzzles = f" Then practise with [these puzzles]({TRAINING}{theme}), 10 a day." if theme else ""
    return [
        f"### {rank}. {pattern.title}",
        CAUSES[pattern.key],
        f"**You {count_times(pattern.occurrences)}, your opponents {count_times(pattern.opponents)}.** "
        f"It costs you {points} win-chance points per game.{kinds}",
        "\n".join(_example(move) for move in pattern.examples),
        f"**Do this:** {action}{puzzles}",
    ]


def _theme(pattern: Pattern) -> str | None:
    """Return the Lichess puzzles that train this, by the most common kind of tactic if one is common enough."""
    if pattern.key == "missed_tactic" and pattern.tactics and pattern.tactics[0][1] >= MIN_OCCURRENCES:
        return THEMES[pattern.tactics[0][0]]
    return ACTIONS[pattern.key][1]


def _themes(themes: list[Theme]) -> list[str]:
    if not themes:
        return []
    shown, others = themes[:THEMES_SHOWN], themes[THEMES_SHOWN:]
    blocks = [
        "## Themes to study",
        "The ideas behind your mistakes, the costliest first. Look them up by name in books, videos or puzzles. "
        "Only mistakes with a clear theme are counted.",
        *[_theme_to_study(theme) for theme in shown],
    ]
    if others:
        names = ", ".join(f"{theme.name[0].lower()}{theme.name[1:]} ({_cases(theme)} times)" for theme in others)
        blocks.append(f"Also seen often: {names}.")
    return [
        *blocks,
        "**One way to divide the study**, a part per week:\n\n"
        "1. Recognise it in the positions above. Set them up and find it before you read the answer.\n"
        "2. Go through the opening lines you play, and look for where it can come up.\n"
        "3. Look at it from the other side: when can your opponent do it to you?\n"
        "4. Mix it with other positions, and look for it in your newest games.",
    ]


def _cases(theme: Theme) -> int:
    return theme.missed + theme.allowed


def _theme_to_study(theme: Theme) -> str:
    missed = "missed such a push" if theme.name == CENTRE else "missed this"
    sides = [(missed, theme.missed, theme.opponents_missed), ("allowed it", theme.allowed, theme.opponents_allowed)]
    parts = [f"{did} {count_times(mine)} (your opponents {theirs})" for did, mine, theirs in sides if mine or theirs]
    text = f"**{theme.name}.** {MEANINGS[theme.name]} You {' and '.join(parts)}."
    if theme.opening:
        name, colour = theme.opening
        text += (
            f" It stands out in your {name} ({colour}): it came up in {theme.opening_games} of those "
            f"{theme.opening_played} games."
        )
    positions = [
        f"- [Move {move.move_number}]({board_link(move.fen, move.game.player_is_white)}): you "
        f"{'allowed' if move.cause.key in ALLOWED else 'missed'} it with {move.played}. Better was {move.best}. "
        f"[Game]({move.game.id})"
        for move in theme.examples
    ]
    return "\n\n".join([text, *(["\n".join(positions)] if positions else [])])


def _practice(moves: list[MoveFact]) -> list[str]:
    if not moves:
        return []
    rows = []
    for move in moves:
        colour = "White" if move.game.player_is_white else "Black"
        board = board_link(move.fen, move.game.player_is_white)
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


def _chances(chances: list[Chances]) -> list[str]:
    if not chances:
        return []

    rows = [
        f"| {row.kind.capitalize()} | {share(row.found, row.total)} "
        f"| {share(row.opponents_found, row.opponents_total)} |"
        for row in chances
    ]
    return [
        "## Tactics",
        "Positions where one move was clearly best and won at least 2 pawns' worth of material, or forced "
        f"checkmate. Rows with fewer than {MIN_FOR_PERCENT} chances are too small to judge.",
        table(["Chance", "You found", "Opponents found"], rows),
    ]


def _openings(context: Context, games: int) -> list[str]:
    openings = context.openings
    if not openings:
        return []

    def line(row: OpeningRow, name: str) -> str:
        counts = f"{row.ahead.games} | {row.level} | {row.behind} | {row.ended}"
        return f"| {name} | {row.score.games} | {_percent(row.score)} | {counts} |"

    rows, blocks = [], []
    for row in openings:
        name = f"{row.name} ({row.colour})"
        rows.append(line(row, name))
        rows += [line(variation, f"- {variation.name}") for variation in row.variations]
        blocks += [f"### {name}", "\n".join(_opening(row, games))]
        for variation in row.variations:
            if variation.lesson:
                blocks += [f"#### Learn the {variation.name}", "\n".join(_lesson(variation.lesson, variation.score.games))]
    return [
        "## Openings",
        f"Openings and variations you played in at least {OPENING_GAMES} games. The opening here means your first "
        f"{LAST_OPENING_MOVE} moves. Score is your share of the points: a win counts 1 and a draw a half. "
        "The number after ± shows how far luck alone could move the score. "
        f"The last four columns count games by how you stood after those {LAST_OPENING_MOVE} moves. "
        f"Ahead means your win chance was {AHEAD}% or more, behind means below {100 - AHEAD}%, and level is in between. "
        f"Ended sooner means the game was over before your move {LAST_OPENING_MOVE + 1}.",
        table(["Opening", "Games", "Score", "Ahead", "Level", "Behind", "Ended sooner"], rows),
        *_stages(context.stages),
        "More on each opening below. The costliest kind of mistake is the one that lost you the most win chance in "
        f"total. The line you repeated most is the longest one, up to move {LINE_PLIES // 2}, that you played in at least "
        f"{LINE_GAMES} games.",
        *blocks,
    ]


def _stages(stages: list[Stage]) -> list[str]:
    if min(stage.moves for stage in stages) < MIN_MOVES:
        return []
    known, early, middlegame = stages
    return [
        f"On average, one of your moves lost {known.loss:.1f} points of win chance while the moves still had an opening "
        f"name, {early.loss:.1f} in the rest of your first {LAST_OPENING_MOVE} moves, and {middlegame.loss:.1f} in the "
        f"middlegame. For your opponents it was {known.opponents_loss:.1f}, {early.opponents_loss:.1f} and "
        f"{middlegame.opponents_loss:.1f}."
    ]


def _opening(row: OpeningRow, games: int) -> list[str]:
    """Return what happened after this opening, and the line repeated in it."""
    ahead, detail = row.ahead, row.detail
    others = detail.others_ahead
    if not ahead.games:
        text = "this has not happened yet."
    else:
        text = f"you scored {ahead.score:.0%} in {count_games(ahead.games)}."
        if ahead.games < MIN_FOR_PERCENT:
            text += " That is too few to judge."
        elif others.games >= MIN_FOR_PERCENT:
            text += f" In your other openings you scored {others.score:.0%} when ahead, in {count_games(others.games)}."
    lines = [f"- **When you came out ahead:** {text}"]
    if detail.habit:
        lines.append(_habit(detail.habit, row.score.games, detail.habit_in_all_games, games))
    if detail.line:
        line = detail.line
        lines.append(f"- **Line you repeated most:** {line.label} ({count_games(line.games)}, score {_percent(line)})")
    return lines


def _lesson(lesson: Lesson, games: int) -> list[str]:
    path, fix = lesson.path, lesson.fix
    idea = path.idea
    if path.plan:
        idea += f" You played these three moves in this order by move {PLAN_BY_MOVE} in {lesson.plan_games} of your {count_games(games)}."
    parts = [
        ("The idea", idea),
        ("Line to know", path.line),
        ("Watch out", path.watch_out),
        ("Practise", f"solve 10 of [these puzzles]({path.puzzles})."),
    ]
    if path.model_game:
        parts.append(("Model game", f"{path.model_game}."))
    if fix:
        board = f"[this position]({board_link(fix.fen, fix.white)})"
        change = f"you have gone wrong with {fix.played} in {board}, which comes after {fix.moves}. Play {fix.better} there."
        parts.insert(2, ("Move to change", change))
    return [f"- **{title}:** {text}" for title, text in parts]


def _habit(habit: Pattern, played: int, in_all_games: int, games: int) -> str:
    if habit.occurrences < MIN_OCCURRENCES:
        count = f"You did this {count_times(habit.occurrences)}, which is too few to call it a habit."
    else:
        count = (
            f"You did this {count_times(habit.occurrences)}, or {_per_ten(habit.occurrences, played)} per 10 games. "
            f"Across all your games it is {_per_ten(in_all_games, games)} per 10 games."
        )
    return (
        f"- **Costliest kind of mistake after move {LAST_OPENING_MOVE}:** {MISTAKES[habit.key]}. {count}"
        + _shown(habit.examples[0])
    )


def _per_ten(count: int, games: int) -> str:
    return count_times(round(10 * count / games))


def _leaks(leaks: list[Leak]) -> list[str]:
    if not leaks:
        return []
    rows = [
        f"| [{leak.moves or 'Start'}]({board_link(leak.fen, leak.white)}) | {count_games(leak.reached)} "
        f"| {leak.played} ({count_games(leak.costly)}) | **{leak.better}** | {leak.average_loss:.0f} |"
        for leak in leaks
    ]
    return [
        "### Opening moves to change",
        f"Positions you reached in {MIN_REACHED} or more games, where the same move cost you {COSTLY} or more points of "
        f"win chance in at least {MIN_COSTLY} games. The games and points beside each move count only those games. "
        "The move to play instead was the computer's choice in most of the games that reached the position.",
        table(["Position after", "Reached in", "Costly move", "Play instead", "Win-chance points lost, on average"], rows),
    ]


def _style(style: Style | None, games: int, schools: str | None) -> list[str]:
    heading = "## Your playing style"
    if style is None:
        return [
            heading,
            f"This needs at least {MIN_GAMES} analysed games, and this report has {games}. With fewer, luck would "
            "decide the answer.",
        ]
    page = [f"To read on, for fun: [The schools of chess]({schools})."] if schools else []
    if not style.habits:
        return [
            heading,
            "Your games cannot be compared with your opponents' here. That needs enough games with both colours, "
            "because White is compared with White and Black with Black.",
            *page,
        ]
    late = " After move 10 this difference is too small to be sure of."
    leans = [TENDENCIES[habit.key, habit.lean] + late * habit.only_early for habit in style.habits if habit.lean]
    return [
        heading,
        "What you tend to do, next to what your opponents did in the same games. Style is neither good nor bad. The "
        "rows on taking and checks count only level positions after the known opening moves, with more than one good "
        "move, where a good one was played. Replies to a capture or a check are left out. A think of over two minutes "
        "counts as two. The openings you play have a part in all of this.",
        table(["Habit", "You", "Opponents", "By comparison"], [_habit_row(habit) for habit in style.habits]),
        " ".join(leans + [_by_colour(habit) for habit in style.habits if habit.colours])
        or "None of this is clearly different from your opponents. More games may show smaller differences.",
        *(["\n".join(_style_example(example) for example in style.examples)] if style.examples else []),
        _closest(style.school),
        *page,
    ]


def _habit_row(habit: Habit) -> str:
    mine, theirs = _amounts(habit.key, habit.mine, habit.theirs)
    verdict = {-1: "faster", 1: "slower"} if habit.key == PACE else {-1: "less often", 1: "more often"}
    other = "depends on the colour" if habit.colours else "no clear difference"
    return f"| {HABITS[habit.key]} | {mine} | {theirs} | {verdict.get(habit.lean, other)} |"


def _by_colour(habit: Habit) -> str:
    white, black = (_amounts(habit.key, *amounts) for amounts in habit.colours)
    return (
        f"{HABITS[habit.key].split(',')[0]}: this differs with the colour. White: you {white[0]}, opponents {white[1]}. "
        f"Black: you {black[0]}, opponents {black[1]}. That often depends on the opening."
    )


def _amounts(key: str, mine: float, theirs: float) -> tuple[str, str]:
    """Return both amounts as text, with a decimal if they would look the same without one."""
    form = "{:.%df} seconds" if key == PACE else "{:.%d%%}"
    whole, exact = ([(form % digits).format(value) for value in (mine, theirs)] for digits in (0, 1))
    return tuple(exact if whole[0] == whole[1] and mine != theirs else whole)


def _style_example(example: Example) -> str:
    move, other = example.move, example.other
    left = "trade with" if example.key == TAKING else "give check with"
    if "x" in move.played or move.played.endswith(("+", "#")):
        text = f"you played {move.played}, and could play the quiet {other}"
    else:
        text = f"you could {left} {other} and played {move.played}"
    board = board_link(move.fen, move.game.player_is_white)
    return f"- [Move {move.move_number}]({board}): {text}. The computer rates both about the same. [Game]({move.game.id})"


def _closest(school: str | None) -> str:
    if school is None:
        return (
            "**Closest school: no clear lean.** A school is named only if both taking and checks clearly differ from "
            "your opponents, in a way that fits its ideas."
        )
    name, reason = CLOSEST[school]
    return (
        f"**Closest school: {name}.** {reason} This is a loose link, not a "
        "measurement: it rests on two habits only. Sacrifices, plans and defence were not counted."
    )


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
            f"You reached a winning position in {count_games(context.reached_winning)} and did not win "
            f"{context.winning_not_won} of them. Winning means a win chance of 80% or more on your turn."
        )
    early = sorted(context.early_resignations, key=lambda g: g.final_win_chance, reverse=True)
    if early:
        links = ", ".join(
            f"[{_date(g.game.end_time)}]({g.game.id}) ({g.final_win_chance:.0f}%)"
            for g in early[:RESIGNATIONS_SHOWN]
        )
        blocks.append(
            f"You resigned early in {len(early)} of the {count_games(context.resignations)} you resigned: "
            f"your win chance was still 35% or more. For example: {links}."
        )
    return blocks


def _percent(score: Score) -> str:
    return f"{score.score:.0%} ±{100 * score.margin:.0f}"
