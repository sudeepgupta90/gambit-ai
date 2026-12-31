import asyncio
from datetime import timedelta

import chess.engine
import pytest

pytest.importorskip("mcp")

from mcp.client.client import Client
from mcp.server.mcpserver import MCPServer

from gambit_ai.chesscom import NetworkError, UnknownPlayer
from gambit_ai.cli import main
from test_cli import NOW, SHORT_PGN, FakeChessCom, FakeEngines, no_real_stockfish, record, root  # noqa: F401

LATER = "1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O 6. Nf3 h6 0-1"


def name(ended):
    return ended.astimezone().strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture
def serve(root, monkeypatch):
    """Start `gambit coach` and return a function that calls one of its tools and gives the text."""

    def start(fetch, engines=None, **options):
        servers = []
        monkeypatch.setattr(MCPServer, "run", lambda self, *args: servers.append(self))

        def no_install(folder):
            pytest.fail("a chat must not download Stockfish")

        options = {"root": root, "args": [], "now": NOW} | options
        code = main(
            ["coach", *options["args"]],
            root=options["root"],
            fetch=fetch,
            engine_factory=engines or FakeEngines(),
            install=no_install,
            now=options["now"],
        )
        assert code == 0
        [server] = servers

        def call(tool, *, fails=False, **arguments):
            async def ask():
                async with Client(server) as client:
                    return await client.call_tool(tool, arguments)

            result = asyncio.run(ask())
            text = result.content[0].text
            assert bool(result.is_error) == fails, text
            return text

        call.server = server
        return call

    return start


@pytest.fixture
def two_games(record):
    return FakeChessCom({(2026, 12): [
        record(1, ended=NOW - timedelta(days=3)),
        record(2, ended=NOW - timedelta(days=2), pgn=LATER),
    ]})


def test_explains_a_move_of_the_last_game_without_a_link(serve, two_games):
    text = serve(two_games)("explain_move", move=3)
    assert "Played: 3. Nc3" in text and "## Rules for explaining this move" in text


def test_the_games_have_names_that_the_other_tools_take(serve, two_games):
    call = serve(two_games)
    text = call("recent_games")
    newer, older = name(NOW - timedelta(days=2)), name(NOW - timedelta(days=3))
    assert text.index(newer) < text.index(older)
    assert "White, won, Kings" in text
    assert "Played: 3. Bc4" in call("explain_move", move=3, game=older)
    assert "Played: 3. Bc4" in call("explain_move", move=3, game=older[:10])
    assert "Played: 3. Bc4" in call("explain_move", move=3, game="https://www.chess.com/game/live/1")
    assert older in call("game_summary", game=older)


def test_the_list_says_what_a_player_remembers_of_a_game(serve, record):
    black = dict(username="Alice", rating=927, result="resigned")
    games = [record(1, white=dict(username="Bob", rating=950, result="win"), black=black)]
    text = serve(FakeChessCom({(2026, 12): games}))("recent_games")
    assert (
        f"- {name(NOW - timedelta(days=2))}: rapid, Black, lost (resigned), Kings Pawn Opening, "
        "player rated 927, opponent 950, 6 moves" in text
    )


def test_how_many_games(serve, two_games):
    call = serve(two_games)
    assert call("recent_games", count=1).count("moves") == 1
    call("recent_games", count=0, fails=True)
    call("recent_games", count=51, fails=True)


def test_a_game_that_ended_during_the_chat_is_the_last_one(serve, record):
    fetch = FakeChessCom({(2026, 12): [record(1, ended=NOW - timedelta(days=3))]})
    call = serve(fetch)
    assert "Played: 3. Bc4" in call("explain_move", move=3)
    fetch.months[2026, 12].append(record(2, ended=NOW - timedelta(days=2), pgn=LATER))
    assert "Played: 3. Nc3" in call("explain_move", move=3)


def test_the_time_goes_on_while_the_chat_is_open(serve, record, monkeypatch):
    fetch = FakeChessCom({(2026, 12): [record()]})
    clock = [0.0]
    monkeypatch.setattr("gambit_ai.cli.monotonic", lambda: clock[0])
    call = serve(fetch)
    clock[0] = timedelta(days=3).total_seconds()
    call("recent_games")
    assert fetch.asked[-1] == (2027, 1)


def test_the_summary_says_what_decided_the_game(serve, two_games):
    text = serve(two_games)("game_summary")
    assert "## What decided it" in text


@pytest.mark.parametrize("tool, arguments", [
    ("recent_games", {}), ("game_summary", {}), ("explain_move", dict(move=3)),
])
def test_no_answer_names_anybody_or_links_to_the_game(serve, two_games, tool, arguments):
    text = serve(two_games)(tool, **arguments).lower()
    assert "alice" not in text and "http" not in text and "chess.com/" not in text


def test_a_username_that_is_a_word_of_chess_changes_no_facts(serve, record, root):
    (root / "data" / "config.toml").write_text('username = "pawns"\n')
    fetch = FakeChessCom({(2026, 12): [record(white=dict(username="pawns", rating=1000, result="win"))]})
    assert "pawns a2, b2" in serve(fetch)("explain_move", move=3)


@pytest.mark.parametrize("errors", [{None: NetworkError("Chess.com: alice at https://api.chess.com/alice")}])
def test_without_internet_the_stored_games_are_used_and_the_answer_says_so(serve, two_games, errors):
    call = serve(two_games)
    call("recent_games")
    two_games.errors = errors
    for text in (call("recent_games"), call("explain_move", move=3), call("game_summary")):
        assert "Note: " in text and ("may be missing" in text or "already downloaded" in text)
        assert "alice" not in text and "http" not in text


@pytest.mark.parametrize("fetch, arguments, words", [
    (FakeChessCom(errors={None: UnknownPlayer("alice")}), dict(move=3), "No Chess.com player"),
    (FakeChessCom(errors={None: NetworkError("no answer for alice")}), dict(move=3), "no answer"),
    (FakeChessCom(), dict(move=3), "No games found"),
])
def test_errors_name_nobody(serve, fetch, arguments, words):
    text = serve(fetch)("explain_move", fails=True, **arguments)
    assert words in text and "alice" not in text


def test_mistaken_requests_are_explained(serve, two_games, record):
    call = serve(two_games)
    assert "no move 40" in call("explain_move", move=40, fails=True)
    call("explain_move", move=0, fails=True)
    assert "recent_games" in call("explain_move", move=3, game="yesterday", fails=True)
    assert "recent_games" in call("explain_move", move=3, game="", fails=True)
    both = call("explain_move", move=3, game="2026-12", fails=True)
    assert name(NOW - timedelta(days=2)) in both and name(NOW - timedelta(days=3)) in both
    two_games.months[2026, 12].append(record(3, ended=NOW - timedelta(days=1), pgn=SHORT_PGN))
    short = call("explain_move", move=1, fails=True)
    assert "too short" in short and "http" not in short


def test_no_folder_is_named(serve, two_games, root):
    def fail():
        raise chess.engine.EngineError("died")

    text = serve(two_games, FakeEngines(on_start=fail))("explain_move", move=3, fails=True)
    assert "Stockfish" in text and str(root) not in text


def test_a_chat_does_not_download_stockfish(serve, two_games, root):
    (root / "engines" / "stockfish").unlink()
    text = serve(two_games)("explain_move", move=3, fails=True)
    assert "gambit report" in text


def test_nothing_else_reaches_standard_output(serve, two_games, capsys):
    call = serve(two_games)
    capsys.readouterr()
    call("recent_games")
    call("explain_move", move=3)
    assert capsys.readouterr().out == ""


def test_the_folder_can_be_named(serve, two_games, root, tmp_path_factory):
    call = serve(two_games, root=tmp_path_factory.mktemp("elsewhere"), args=["--folder", str(root)])
    assert "Played: 3. Nc3" in call("explain_move", move=3)


def test_every_tool_says_what_it_is_for(serve, two_games):
    async def ask(server):
        async with Client(server) as client:
            return (await client.list_tools()).tools

    server = serve(two_games).server
    tools = asyncio.run(ask(server))
    assert {tool.name for tool in tools} == {"recent_games", "game_summary", "explain_move"}
    for tool in tools:
        assert tool.description and not tool.annotations.destructive_hint
        assert all("description" in field for field in tool.input_schema["properties"].values())
    assert "explain_move" in server.instructions and "game_summary" in server.instructions


def test_without_the_mcp_library_the_command_says_how_to_get_it(root, monkeypatch, capsys):
    import sys

    monkeypatch.delitem(sys.modules, "gambit_ai.coach", raising=False)
    monkeypatch.setitem(sys.modules, "mcp.server.mcpserver", None)
    assert main(["coach"], root=root, now=NOW) == 1
    # Not by its name, which on PyPI could belong to somebody else.
    assert 'pip install ".[coach]"' in capsys.readouterr().err
