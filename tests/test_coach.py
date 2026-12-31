import asyncio
from datetime import timedelta

import chess.engine
import pytest

pytest.importorskip("mcp")

from mcp.client.client import Client
from mcp.server.mcpserver import MCPServer

from gambit_ai.chesscom import NetworkError, UnknownPlayer
from gambit_ai.cli import main
from gambit_ai.focus import Chosen, Focus, Week, save_week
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
    ("recent_games", {}), ("game_summary", {}), ("explain_move", dict(move=3)), ("report", {}),
    ("progress", {}),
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


def test_the_report_is_about_all_games_of_the_days_asked_for(serve, two_games):
    call = serve(two_games)
    text = call("report")
    assert text.startswith("# Chess report for the player: last 180 days") and "2 games" in text
    assert "## Openings" in text or "## Your games in numbers" in text
    recent = call("report", days=2)
    assert "last 2 days" in recent and "1 game," in recent
    call("report", days=0, fails=True)
    call("report", days=366, fails=True)


def test_the_report_names_games_so_that_the_other_tools_can_open_them(serve, record):
    # Alice resigns level positions, which the report gives as examples.
    lost = dict(username="Alice", rating=1000, result="resigned")
    games = [record(n, ended=NOW - timedelta(days=n), white=lost, black=dict(username="Bob", rating=1000, result="win"))
             for n in range(1, 7)]
    call = serve(FakeChessCom({(2026, 12): games}))
    text = call("report")
    shown = [f"game {name(NOW - timedelta(days=n))}" for n in range(1, 7)]
    assert any(game in text for game in shown)
    assert "](" not in text and "http" not in text


def test_progress_compares_the_newer_half_with_the_older(serve, record, root, monkeypatch):
    fetch = FakeChessCom({(2026, 12): [record(n, ended=NOW - timedelta(days=n)) for n in (2, 3, 15)]})
    call = serve(fetch)
    text = call("progress", recent_days=10)
    assert text.startswith("# Progress for the player")
    assert "## The last 10 days against the 10 days before" in text
    assert "Before (1 game)" in text and "Now (2 games)" in text
    call("progress", recent_days=0, fails=True)
    # The same analysis as before a report: never long, and it says what is missing.
    monkeypatch.setattr("gambit_ai.cli.CHAT_GAMES", 0)
    fetch.months[2026, 12].append(record(9, ended=NOW - timedelta(days=1)))
    text = call("progress", recent_days=10)
    assert "Note: 1 game is not analysed yet" in text and "Now (2 games)" in text


def test_progress_follows_the_focus_of_the_plan(serve, record, root):
    # The focus began 170 days ago, so games from before the usual 180 days are needed to compare with.
    focus, started = Focus("wins"), (NOW - timedelta(days=170)).date()
    path = root / "data" / "plans" / "alice-all.json"
    save_week(path, Week(focus, started, 1, history=(Chosen(focus, started),)))
    old = NOW - timedelta(days=300)
    fetch = FakeChessCom({(2026, 12): [record(1)], (old.year, old.month): [record(2, ended=old)]})
    call = serve(fetch)
    text = call("progress")
    assert "Your latest focus, first chosen on" in text and "| The 180 days before | 1 |" in text
    path.write_text("not a plan")
    text = call("progress")
    assert "earlier plans could not be read" in text and "alice" not in text


def test_a_report_in_a_chat_does_not_start_half_an_hour_of_analysis(serve, record, monkeypatch):
    monkeypatch.setattr("gambit_ai.cli.CHAT_GAMES", 2)
    fetch = FakeChessCom({(2026, 12): [record(n, ended=NOW - timedelta(days=n)) for n in (5, 6)]})
    engines = FakeEngines()
    call = serve(fetch, engines)
    assert "2 games" in call("report")
    done = engines.evaluations
    fetch.months[2026, 12] += [record(n, ended=NOW - timedelta(days=n)) for n in (2, 3, 4)]
    fetch.months[2026, 12].append(record(9, ended=NOW - timedelta(days=1), pgn=SHORT_PGN))
    text = call("report")
    assert engines.evaluations == done
    assert "Note: 3 games are not analysed yet and not in this report" in text and "gambit report" in text
    assert "2 games" in text


def test_after_an_update_of_stockfish_the_chat_does_not_analyse_everything_again(serve, two_games, monkeypatch):
    call = serve(two_games)
    call("report")
    monkeypatch.setattr("gambit_ai.cli.CHAT_GAMES", 1)
    monkeypatch.setattr("gambit_ai.cli.settings_key", lambda name: "a newer Stockfish")
    assert "2 games are not analysed yet" in call("report", fails=True)


def test_without_any_analysed_game_the_player_is_sent_to_the_terminal(serve, two_games, monkeypatch):
    monkeypatch.setattr("gambit_ai.cli.CHAT_GAMES", 1)
    assert "gambit report" in serve(two_games)("report", fails=True)


def test_the_report_without_games_or_internet(serve, two_games):
    call = serve(two_games)
    assert "No games found" in serve(FakeChessCom())("report", fails=True)
    call("report")
    two_games.errors = {None: NetworkError("no answer for alice")}
    text = call("report")
    assert "may be missing" in text and "alice" not in text and "2 games" in text


def test_every_tool_says_what_it_is_for(serve, two_games):
    async def ask(server):
        async with Client(server) as client:
            return (await client.list_tools()).tools

    server = serve(two_games).server
    tools = asyncio.run(ask(server))
    assert {tool.name for tool in tools} == {"recent_games", "game_summary", "explain_move", "report", "progress"}
    for tool in tools:
        assert tool.description and not tool.annotations.destructive_hint
        assert all("description" in field for field in tool.input_schema["properties"].values())
    assert "luck" in next(tool.description for tool in tools if tool.name == "report")
    assert "explain_move" in server.instructions and "game_summary" in server.instructions


def test_without_the_mcp_library_the_command_says_how_to_get_it(root, monkeypatch, capsys):
    import sys

    monkeypatch.delitem(sys.modules, "gambit_ai.coach", raising=False)
    monkeypatch.setitem(sys.modules, "mcp.server.mcpserver", None)
    assert main(["coach"], root=root, now=NOW) == 1
    # Not by its name, which on PyPI could belong to somebody else.
    assert 'pip install ".[coach]"' in capsys.readouterr().err
