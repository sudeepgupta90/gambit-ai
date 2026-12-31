"""Let a chatbot look up the player's own games: a small MCP server with checked facts, and nobody's name."""

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from gambit_ai.analysis import ply_count
from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts
from gambit_ai.game import RESULTS, render_game

LINK = re.compile(r"https?://\S+")
MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
PUZZLES = "https://lichess.org/training/"
NAME = "%Y-%m-%d %H:%M:%S"
INSTRUCTIONS = (
    "The chess games of the person you are talking to, analysed by gambit and Stockfish. "
    "If they ask about a move of their last game, call explain_move with only the number of the move. For another "
    "game, find its name with recent_games. If they ask why they lost, or name no move, start with game_summary. "
    "If they ask what to study, or about their weaknesses, openings, style or results over many games, call "
    "report; if they ask whether they got better, call progress. Follow what these say about luck. "
    "Follow the rules at the end of explain_move, and do not judge positions yourself. Say nothing about the rest of "
    "a game before you have looked at its game_summary. For questions like "
    '"what if I had played this?", use the tools of a chess engine server if there is one; if not, say that you '
    "cannot check it. Not for games in progress."
)
Which = Annotated[
    str | None,
    Field(
        description="The game, by its name from recent_games, the start of the name such as the date, or a link that "
        "the player gave. Leave it out for the latest game.",
        max_length=200,
    ),
]


@dataclass(frozen=True)
class Desk:
    """How the server reaches the games. Each function raises one of `errors` if it cannot answer."""

    recent: Callable[[int], tuple[list[Game], str | None]]  # the newest games, and what is wrong with the list, if anything
    stored: Callable[[], list[Game]]  # all that are on this computer
    open: Callable[[str | None], tuple[GameFacts, str | None]]  # by link; the same for one game, without one the latest
    sheet: Callable[[GameFacts, int], str]
    report: Callable[[int | None], tuple[str, list[Game], str | None]]  # on so many days; and the games it is about
    progress: Callable[[int | None], tuple[str, str | None]]  # in the last so many days, against as many before
    errors: tuple[type[Exception], ...]
    username: str
    root: Path


def create_server(desk: Desk) -> MCPServer:
    lock = threading.Lock()  # one question at a time: each may download games or run Stockfish
    # Looking for new games asks the chess site, and stores them.
    hints = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=True)
    server = MCPServer("gambit", instructions=INSTRUCTIONS, log_level="WARNING")

    def answer(work: Callable[[], tuple[str, str | None]]) -> str:
        """Return the text, after the note if there is one. Neither names anybody."""
        try:
            with lock:
                text, note = work()
        except desk.errors as error:
            raise ToolError(_anonymous(str(error), desk)) from error
        # The facts name nobody, and a username can be a word of chess, so only the note needs a look.
        note = f"Note: {_anonymous(note, desk)}\n\n" if note else ""
        return note + LINK.sub("", text).strip() + "\n"

    def tool(function):
        return server.tool(annotations=hints, structured_output=False)(function)

    @tool
    def recent_games(
        count: Annotated[int, Field(description="How many games, the newest first", ge=1, le=50)] = 10,
    ) -> str:
        """List the player's latest games: when they ended, colour, result, opening, ratings and length."""

        def work():
            games, note = desk.recent(count)
            lines = [f"- {_name(game)}: {_describe(game)}" for game in games]
            return "The player's games by the time they ended, newest first:\n\n" + "\n".join(lines), note

        return answer(work)

    @tool
    def game_summary(game: Which = None) -> str:
        """Say what decided one of the player's games, which moves are worth a look, and how each phase went.

        A game that is not analysed yet takes about half a minute.
        """

        def work():
            facts, note = desk.open(_find(game, desk))
            return f"The game that ended {_name(facts.game)}\n\n{render_game(facts, all_moves=False)}", note

        return answer(work)

    @tool
    def explain_move(
        move: Annotated[int, Field(description="The number of the player's move in the game", ge=1)],
        game: Which = None,
    ) -> str:
        """Get the checked facts about one move of the player, and the rules for explaining it.

        A game that is not analysed yet takes about half a minute.
        """

        def work():
            facts, note = desk.open(_find(game, desk))
            return f"The game that ended {_name(facts.game)}\n\n{desk.sheet(facts, move)}", note

        return answer(work)

    @tool
    def report(
        days: Annotated[int | None, Field(description="How many days back. Leave it out for the usual period.", ge=1, le=365)] = None,
    ) -> str:
        """Get the report on all the player's recent games: what to learn, costliest mistakes, themes, openings, style.

        Pick what answers the question instead of repeating the whole report. The games it names can be opened with the
        other tools. Reports on two periods differ by luck alone, so never call a difference between them an
        improvement or a decline, or give a reason for it. Whether the player got better is a question for progress.
        """

        def work():
            text, games, note = desk.report(days)
            return _name_games(text, games), note

        return answer(work)

    @tool
    def progress(
        recent_days: Annotated[
            int | None,
            Field(
                description="Compare the last so many days with as many days before them. Leave it out for the usual period.",
                ge=1,
                le=182,
            ),
        ] = None,
    ) -> str:
        """Say whether the player got better, tested for luck, and how the focuses of their plan went.

        Call a change real only if the last column does, and say plainly if it finds none. Give no reason for a change:
        the numbers do not know it. The player can see their rating with recent_games.
        """

        def work():
            return desk.progress(recent_days)

        return answer(work)

    return server


def _name_games(text: str, games: list[Game]) -> str:
    """Turn links to games into names that the other tools take, and leave out links to boards."""
    names = {game.id: _name(game) for game in games}

    def shown(match: re.Match) -> str:
        label, target = match.groups()
        if target in names:
            return f"game {names[target]}" if label.lower() in ("game", "this game") else f"{label} (game {names[target]})"
        if target.startswith(PUZZLES):
            return f"{label} (lichess.org/training/{target.removeprefix(PUZZLES)})"
        return label

    return MARKDOWN_LINK.sub(shown, text)


def _find(name: str | None, desk: Desk) -> str | None:
    """Return the link of the game with this name, or None for the latest."""
    if name is None or "/" in name:
        return name
    found = [game for game in desk.stored() if name.strip() and _name(game).startswith(name.strip())]
    if len(found) == 1:
        return found[0].id
    if found:
        names = ", ".join(_name(game) for game in found[:-11:-1])
        raise ToolError(f"{len(found)} games fit this name. Ask the player which one: {names}")
    raise ToolError("No game has this name. The names are in recent_games.")


def _name(game: Game) -> str:
    return datetime.fromtimestamp(game.end_time).strftime(NAME)


def _describe(game: Game) -> str:
    colour = "White" if game.player_is_white else "Black"
    how = "" if game.player_result == "win" else f" ({game.player_result})"
    moves = (ply_count(game) + 1) // 2
    return (
        f"{game.time_class}, {colour}, {RESULTS[game.score]}{how}, {game.opening}, "
        f"player rated {game.player_rating}, opponent {game.opponent_rating}, {moves} moves"
    )


def _anonymous(text: str, desk: Desk) -> str:
    """Take out what says who the player is: links, the username and the folders of this computer."""
    text = LINK.sub("(link left out)", text)
    for private, shown in ((str(desk.root), "the gambit folder"), (str(Path.home()), "~"), (desk.username, "the player")):
        text = re.sub(rf"(?<!\w){re.escape(private)}(?!\w)", shown, text, flags=re.IGNORECASE)
    return text
