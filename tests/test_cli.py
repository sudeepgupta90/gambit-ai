import io
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError

import chess
import chess.engine
import pytest

from gambit_ai.analysis import settings_key
from gambit_ai.chesscom import NetworkError, UnknownPlayer
from gambit_ai.cli import main
from gambit_ai.focus import Focus
from gambit_ai.stockfish import EngineSetupError
from gambit_ai.store import Store

NOW = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
PGN = "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d3 d6 6. O-O O-O 1-0"
SHORT_PGN = "1. e4 e5 1-0"


class FakeChessCom:
    """Records the months asked for; answers from `months`, or raises."""

    def __init__(self, months=None, errors=None):
        self.months = months or {}
        self.errors = errors or {}  # (year, month) or None for every month
        self.asked = []

    def __call__(self, username, year, month):
        self.asked.append((year, month))
        error = self.errors.get((year, month), self.errors.get(None))
        if error:
            raise error
        return self.months.get((year, month), [])


class FakeEngines:
    """Stands in for the Engine class: every position is level."""

    def __init__(self, on_start=lambda: None, on_evaluate=lambda board: None, on_settle=lambda board, best: None):
        self.on_start = on_start
        self.on_evaluate = on_evaluate
        self.on_settle = on_settle
        self.started = []  # paths
        self.evaluations = 0

    def __call__(self, path):
        engines = self
        engines.started.append(path)
        engines.on_start()

        class Fake:
            name = "Fake 1"

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                pass

            def evaluate(self, board, depth):
                engines.on_evaluate(board)
                engines.evaluations += 1
                return 0, next(iter(board.legal_moves)).uci()

            def settles_at(self, board, best):
                engines.on_settle(board, best)
                return 3

        return Fake()


@pytest.fixture(autouse=True)
def no_real_stockfish(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))


@pytest.fixture
def root(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "config.toml").write_text('username = "alice"\n')
    engine = tmp_path / "engines" / "stockfish"
    engine.parent.mkdir()
    engine.write_text("fake")
    engine.chmod(0o755)
    return tmp_path


@pytest.fixture
def record(make_record):
    def record(number=1, ended=NOW - timedelta(days=2), pgn=PGN, **overrides):
        return make_record(
            url=f"https://www.chess.com/game/live/{number}",
            end_time=int(ended.timestamp()),
            pgn=pgn,
            **overrides,
        )

    return record


@pytest.fixture
def chesscom(record):
    return FakeChessCom({(2026, 12): [record()]})


def run(root, fetch, engines=None, args=(), now=NOW, install=None):
    def no_install(root):
        pytest.fail("Stockfish should not be installed")

    return main(
        ["report", *args],
        root=root,
        fetch=fetch,
        engine_factory=engines or FakeEngines(),
        install=install or no_install,
        now=now,
    )


def report_path(root, now=NOW):
    return root / "data" / "reports" / f"{now.astimezone().date()}-alice-all-180-days.md"


def test_report_is_printed_and_saved(root, chesscom, capsys):
    assert run(root, chesscom) == 0

    out = capsys.readouterr().out
    assert out == report_path(root).read_text()
    assert out.startswith("# Chess report for alice: last 180 days")
    assert "1 game," in out


def test_report_links_to_the_schools_page_only_if_it_is_there(root, record, capsys, monkeypatch):
    monkeypatch.setattr("gambit_ai.style.MIN_GAMES", 1)
    monkeypatch.setattr("gambit_ai.style.MIN_CASES", 0)
    fetch = FakeChessCom({(2026, 12): [record()]})
    assert run(root, fetch) == 0
    assert "schools-of-chess" not in capsys.readouterr().out
    page = root / "docs" / "schools-of-chess.md"
    page.parent.mkdir()
    page.write_text("# The schools of chess")
    assert run(root, fetch) == 0
    link = "../../docs/schools-of-chess.md"
    assert f"({link})" in capsys.readouterr().out
    assert (report_path(root).parent / link).resolve() == page.resolve()


def test_options_reach_the_report(root, chesscom, capsys):
    assert run(root, chesscom, args=["--days", "7", "--time-class", "blitz"]) == 0

    assert "No blitz games to report from the last 7 days." in capsys.readouterr().out


def test_second_run_uses_stored_results(root, chesscom, capsys):
    first, second = FakeEngines(), FakeEngines()
    run(root, chesscom, first)
    report = capsys.readouterr().out

    assert run(root, chesscom, second) == 0

    assert first.evaluations > 0
    assert second.evaluations == 0
    output = capsys.readouterr()
    assert output.out == report
    assert "minutes" not in output.err


def test_slow_analysis_is_announced_before_it_starts(root, chesscom, capsys):
    seen = []
    engines = FakeEngines(on_evaluate=lambda board: seen or seen.append(capsys.readouterr().err))

    run(root, chesscom, engines)

    assert "half an hour" in seen[0]


def test_progress_is_a_handful_of_lines(root, record, capsys):
    fetch = FakeChessCom({(2026, 12): [record(n) for n in range(40)]})

    run(root, fetch, args=["--days", "365"])

    err = capsys.readouterr().err
    assert len(err.splitlines()) <= 8
    assert "40/40" in err


def test_progress_updates_one_line_on_a_terminal(root, record, capsys, monkeypatch):
    fetch = FakeChessCom({(2026, 12): [record(n) for n in range(3)]})
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)

    run(root, fetch)

    assert "\rAnalysed 1/3 games\rAnalysed 2/3 games\rAnalysed 3/3 games\n" in capsys.readouterr().err


def test_final_months_are_not_fetched_again(root, chesscom):
    run(root, chesscom, args=["--days", "40"])
    chesscom.asked.clear()

    run(root, chesscom, args=["--days", "40"])

    assert (2026, 11) not in chesscom.asked


def test_current_month_is_fetched_again(root, chesscom):
    run(root, chesscom)
    chesscom.asked.clear()

    run(root, chesscom)

    assert chesscom.asked == [(2026, 12)]


@pytest.mark.parametrize("hour_of_2nd, final", [(-1, False), (0, True)])
def test_a_month_is_final_a_day_after_it_ends_in_utc(root, hour_of_2nd, final):
    # Given in another timezone, where the date differs from the UTC one.
    east = timezone(timedelta(hours=10))
    now = (datetime(2026, 12, 2, tzinfo=timezone.utc) + timedelta(hours=hour_of_2nd)).astimezone(east)
    fetch = FakeChessCom()
    run(root, fetch, args=["--days", "30"], now=now)
    assert fetch.asked == [(2026, 11), (2026, 12)]
    fetch.asked.clear()

    run(root, fetch, args=["--days", "30"], now=now)

    assert ((2026, 11) not in fetch.asked) == final


def test_report_is_named_after_the_local_date(root, chesscom):
    now = datetime(2026, 12, 30, 23, 30, tzinfo=timezone.utc)

    run(root, chesscom, now=now)

    assert report_path(root, now).exists()


def test_network_down_uses_stored_games(root, chesscom, capsys):
    run(root, chesscom)
    capsys.readouterr()
    chesscom.errors = {None: NetworkError("Could not read games from Chess.com: offline")}

    assert run(root, chesscom) == 0

    out = capsys.readouterr().out
    assert "Some games may be missing" in out
    assert "1 game," in out


def test_months_downloaded_before_a_failure_are_kept(root, record, capsys):
    fetch = FakeChessCom(
        {(2026, 11): [record(1, NOW - timedelta(days=35))]},
        {(2026, 12): NetworkError("offline")},
    )

    assert run(root, fetch, args=["--days", "40"]) == 0

    out = capsys.readouterr().out
    assert "Some games may be missing" in out
    assert "1 game," in out


def test_network_down_with_nothing_stored(root, capsys):
    fetch = FakeChessCom(errors={None: NetworkError("Could not read games from Chess.com: offline")})

    assert run(root, fetch) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.splitlines()[1:] == ["Could not read games from Chess.com: offline"]


def test_unknown_player(root, chesscom, capsys):
    chesscom.errors = {None: UnknownPlayer("alice")}

    assert run(root, chesscom) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert "No Chess.com player named alice" in output.err


def test_a_player_who_is_gone_keeps_the_stored_games(root, chesscom, capsys):
    run(root, chesscom)
    capsys.readouterr()
    chesscom.errors = {None: UnknownPlayer("alice")}

    assert run(root, chesscom) == 0

    out = capsys.readouterr().out
    assert "Chess.com no longer has a player named alice. Some games may be missing." in out
    assert "1 game," in out


def test_an_unreadable_game_does_not_stop_the_rest(root, record, capsys):
    odd = record(2, NOW - timedelta(days=40))
    del odd["time_class"]
    fetch = FakeChessCom({(2026, 11): [odd, record(1, NOW - timedelta(days=41)), None]})

    assert run(root, fetch) == 0

    output = capsys.readouterr()
    assert "1 game," in output.out
    assert "Left out 2 games with data that could not be read, such as a game without a link" in output.err
    fetch.asked.clear()
    run(root, fetch)
    assert (2026, 11) in fetch.asked and (2026, 10) not in fetch.asked  # only that month is asked for again


def test_output_to_a_file_does_not_depend_on_the_code_page(root, chesscom, monkeypatch):
    file = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(file, encoding="cp932"))
    monkeypatch.setattr("gambit_ai.cli.render", lambda *args: "Gr\u00fcnfeld Defense \u2013 Caf\u00e9")
    assert run(root, chesscom) == 0
    sys.stdout.flush()
    assert file.getvalue().decode("utf-8") == "Gr\u00fcnfeld Defense \u2013 Caf\u00e9"


def test_bad_setting_is_one_line(root, chesscom, capsys):
    assert run(root, chesscom, args=["--days", "0"]) == 1

    assert len(capsys.readouterr().err.splitlines()) == 1
    assert chesscom.asked == []


def test_no_games_in_window(root, capsys):
    (root / "engines" / "stockfish").unlink()
    engines = FakeEngines()

    assert run(root, FakeChessCom(), engines) == 0

    out = capsys.readouterr().out
    assert "No games to report" in out
    assert out == report_path(root).read_text()
    assert engines.started == []


def test_variants_and_games_outside_the_window_are_left_out(root, record, capsys):
    fetch = FakeChessCom(
        {(2026, 11): [record(1, NOW - timedelta(days=31))], (2026, 12): [record(2, rules="chess960")]}
    )

    assert run(root, fetch, args=["--days", "30"]) == 0

    assert "No games to report" in capsys.readouterr().out


def test_short_games_are_left_out_quietly(root, record, capsys):
    fetch = FakeChessCom({(2026, 12): [record(1), record(2, pgn=SHORT_PGN)]})

    assert run(root, fetch) == 0

    out = capsys.readouterr().out
    assert "1 game," in out
    assert "could not be analysed" not in out


def test_failed_games_are_mentioned(root, record, capsys):
    def evaluate(board):
        if board.piece_at(chess.D4):
            raise chess.engine.EngineError("crashed")

    fetch = FakeChessCom({(2026, 12): [record(1), record(2, pgn="1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O")]})

    assert run(root, fetch, FakeEngines(on_evaluate=evaluate)) == 0

    captured = capsys.readouterr()
    assert "1 game could not be analysed and is not in this report." in captured.out
    assert "Could not analyse https://www.chess.com/game/live/2: crashed" in captured.err
    assert "1 game," in captured.out


def test_missing_engine_is_installed(root, chesscom, capsys):
    path = root / "engines" / "stockfish"
    path.unlink()
    installs = []

    def install(where):
        installs.append(where)
        path.write_text("fake")
        path.chmod(0o755)
        return path

    engines = FakeEngines()
    assert run(root, chesscom, engines, install=install) == 0

    assert installs == [root]
    assert set(engines.started) == {str(path)}
    assert "about 80 MB" in capsys.readouterr().err


def test_present_engine_is_not_installed(root, chesscom, capsys):
    assert run(root, chesscom) == 0  # `run` fails the test if it installs

    assert "about 80 MB" not in capsys.readouterr().err


def test_failed_install(root, chesscom, capsys):
    (root / "engines" / "stockfish").unlink()

    def install(where):
        raise EngineSetupError("Could not install Stockfish: disk full")

    assert run(root, chesscom, install=install) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.splitlines()[-1] == "Could not install Stockfish: disk full"

    # The downloaded games stay stored.
    chesscom.errors = {None: NetworkError("offline")}
    path = root / "engines" / "stockfish"
    path.write_text("fake")
    path.chmod(0o755)
    assert run(root, chesscom) == 0
    assert "1 game," in capsys.readouterr().out


def test_bad_configured_engine(root, chesscom, capsys):
    (root / "data" / "config.toml").write_text('username = "alice"\nstockfish = "nowhere"\n')

    assert run(root, chesscom) == 1

    assert str(root / "nowhere") in capsys.readouterr().err.splitlines()[-1]


@pytest.mark.parametrize("error", [OSError("Exec format error"), chess.engine.EngineError("not UCI")])
def test_engine_that_cannot_start(root, chesscom, capsys, error):
    def fail():
        raise error

    assert run(root, chesscom, FakeEngines(on_start=fail)) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert str(error) in output.err.splitlines()[-1]
    assert "Traceback" not in output.err


def test_unusable_database_is_one_line(root, chesscom, capsys):
    (root / "data" / "gambit.db").mkdir()  # SQLite cannot open a folder

    assert run(root, chesscom) == 1

    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1
    assert "gambit.db" in err


@pytest.mark.parametrize("stage", ["fetch", "install", "start", "analysis"])
def test_interrupt_exits_130(root, chesscom, capsys, stage):
    def interrupt(*args):
        raise KeyboardInterrupt

    engines, install = FakeEngines(), None
    if stage == "fetch":
        chesscom = interrupt
    elif stage == "install":
        (root / "engines" / "stockfish").unlink()
        install = interrupt
    elif stage == "start":
        engines = FakeEngines(on_start=interrupt)
    else:
        engines = FakeEngines(on_evaluate=interrupt)

    assert run(root, chesscom, engines, install=install) == 130

    output = capsys.readouterr()
    assert output.out == ""
    assert "progress is saved" in output.err.splitlines()[-1]
    assert "Traceback" not in output.err


def test_asyncio_warnings_are_not_shown(root, chesscom, monkeypatch):
    # python-chess runs the engine on asyncio, which warns when Ctrl-C has already killed the process.
    logger = logging.getLogger("asyncio")
    monkeypatch.setattr(logger, "level", logging.NOTSET)

    run(root, chesscom)

    assert not logger.isEnabledFor(logging.WARNING)


def test_no_command_shows_the_help(capsys):
    main([])
    captured = capsys.readouterr()
    assert "Find the recurring weaknesses" in captured.out + captured.err


def test_report_help_lists_the_options(capsys):
    assert main(["report", "--help"]) == 0
    text = capsys.readouterr().out
    for option in ("--days", "--username", "--time-class", "--workers"):
        assert option in text


def test_wrong_option_is_a_usage_error(root, capsys):
    assert main(["report", "--days", "soon"], root=root) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_reports_for_other_players_do_not_replace_yours(root, chesscom):
    for name in ("alice", "Bob"):
        assert main(["report", "--username", name], root, chesscom, FakeEngines(), now=NOW) == 0
    names = {path.name.split("-", 3)[3] for path in (root / "data" / "reports").iterdir()}
    assert names == {"alice-all-180-days.md", "bob-all-180-days.md"}


def run_game(root, fetch, *args, engines=None):
    return main(["game", *args], root=root, fetch=fetch, engine_factory=engines or FakeEngines(), now=NOW)


@pytest.mark.parametrize("link", [
    "https://www.chess.com/game/live/2", "https://www.chess.com/game/live/2?move=5", "2",
    " 2 ", "https://www.chess.com/game/live/2&x=1", "https://www.chess.com/live#g=2", "https://www.chess.com/live/game/2",
    "https://www.chess.com/analysis/game/live/2/review", "https://www.chess.com/game/2", "chess.com/game/live/2/",
])
def test_one_game_by_link_or_number(root, record, capsys, link):
    fetch = FakeChessCom({(2026, 12): [record(1), record(2), record(22)]})

    assert run_game(root, fetch, link) == 0

    out, err = capsys.readouterr()
    assert "about half a minute" in err
    assert out.startswith("# You (") and "/live/2\n" in out
    assert not (root / "data" / "reports").exists()


def test_the_latest_game_is_the_default(root, record, capsys):
    fetch = FakeChessCom({(2026, 12): [record(1, NOW - timedelta(days=1)), record(2, NOW - timedelta(days=3))]})

    assert run_game(root, fetch) == 0

    assert "/live/1\n" in capsys.readouterr().out


def test_a_stored_game_needs_no_download(root, chesscom, capsys):
    run(root, chesscom)
    chesscom.asked.clear()
    engines = FakeEngines()

    assert run_game(root, chesscom, "1", engines=engines) == 0

    assert chesscom.asked == [] and engines.evaluations == 0


def test_an_unknown_game_is_explained(root, chesscom, capsys):
    assert run_game(root, chesscom, "999") == 1
    err = capsys.readouterr().err
    assert "Game 999 is not among alice's games of the last 180 days" in err and "--days" in err

    assert run_game(root, chesscom, "nonsense") == 1
    assert "nonsense is not a Chess.com game link or number" in capsys.readouterr().err


def test_a_game_too_short_to_analyse(root, record, capsys):
    assert run_game(root, FakeChessCom({(2026, 12): [record(1, pgn=SHORT_PGN)]})) == 1

    assert "too short to analyse" in capsys.readouterr().err


def test_no_games_at_all(root, capsys):
    assert run_game(root, FakeChessCom()) == 1

    assert "No games found for alice in the last 180 days" in capsys.readouterr().err


@pytest.mark.parametrize("link", [
    "https://lichess.org/game/live/1", "https://notchess.com/game/live/1", "https://chess.com.example.org/game/live/1",
    "https://example.org/?u=https://www.chess.com/game/live/1", "https://www.chess.com/member/1a", "1 1",
])
def test_other_addresses_are_rejected(root, chesscom, capsys, link):
    run(root, chesscom)
    capsys.readouterr()

    assert run_game(root, chesscom, link) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == f"{link} is not a Chess.com game link or number.\n"


@pytest.mark.parametrize("kind", ["live", "daily"])
def test_a_link_does_not_open_a_game_of_the_other_kind(root, record, capsys, kind):
    games = {name: record(1) | {"url": f"https://www.chess.com/game/{name}/1"} for name in ("live", "daily")}
    other = "daily" if kind == "live" else "live"
    link = f"https://www.chess.com/game/{kind}/1"

    assert run_game(root, FakeChessCom({(2026, 12): [games[other]]}), link) == 1
    assert "Game 1 is not among" in capsys.readouterr().err

    assert run_game(root, FakeChessCom({(2026, 12): [games[other], games[kind]]}), link) == 0
    assert f"/{kind}/1\n" in capsys.readouterr().out


def test_a_game_of_an_earlier_month_is_found(root, record, capsys):
    fetch = FakeChessCom({(2026, 9): [record(1, NOW - timedelta(days=100))], (2026, 12): [record(2)]})

    assert run_game(root, fetch, "1") == 0

    assert "/live/1\n" in capsys.readouterr().out


def test_a_game_that_cannot_be_analysed(root, chesscom, capsys):
    def fail(board):
        raise chess.engine.EngineError("crashed")

    assert run_game(root, chesscom, engines=FakeEngines(on_evaluate=fail)) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.splitlines()[-1] == "Could not analyse https://www.chess.com/game/live/1: crashed"


@pytest.mark.parametrize("args", [(), ("1",)])
def test_a_game_that_is_not_stored_while_offline(root, capsys, args):
    assert run_game(root, FakeChessCom(errors={None: NetworkError("offline")}), *args) == 1

    assert capsys.readouterr().err.splitlines()[-1] == "offline"


def test_the_latest_stored_game_is_shown_while_offline(root, chesscom, capsys):
    run(root, chesscom)
    capsys.readouterr()
    chesscom.errors = {None: NetworkError("offline")}

    assert run_game(root, chesscom) == 0

    output = capsys.readouterr()
    assert "/live/1\n" in output.out
    assert "offline. This is the latest game already downloaded." in output.err


def test_a_game_asked_for_is_not_called_the_latest_after_a_failure(root, record, capsys):
    fetch = FakeChessCom({(2026, 11): [record(1, NOW - timedelta(days=35))]}, {(2026, 12): NetworkError("offline")})

    assert run_game(root, fetch, "1") == 0

    output = capsys.readouterr()
    assert "/live/1\n" in output.out
    assert "latest" not in output.err


def test_the_facts_about_one_move(root, record, capsys):
    fetch = FakeChessCom({(2026, 12): [record(1)]})
    assert run_game(root, fetch, "1", "--move", "2") == 0
    out = capsys.readouterr().out
    assert out.startswith("# Facts about one move") and "- Played: 2" in out
    assert "as good as Stockfish's choice" in out and "## Rules for explaining this move" in out


def test_the_facts_are_about_the_players_move_and_its_position(root, record, capsys):
    asked = []
    engines = FakeEngines(on_settle=lambda board, best: asked.append((board.fen(), best)))
    fetch = FakeChessCom({(2026, 12): [record(1)]})
    assert run_game(root, fetch, "1", "--move", "2", engines=engines) == 0
    out = capsys.readouterr().out
    assert "White to move. That is the player" in out
    [(fen, best)] = asked
    assert f"`{fen}`" in out and chess.Move.from_uci(best) in chess.Board(fen).legal_moves


def test_stockfish_failing_on_the_one_move(root, record, capsys):
    def fail(board, best):
        raise chess.engine.EngineError("gone")

    fetch = FakeChessCom({(2026, 12): [record(1)]})
    assert run_game(root, fetch, "1", "--move", "2", engines=FakeEngines(on_settle=fail)) == 1
    assert "Could not run Stockfish" in capsys.readouterr().err


def test_one_move_or_all_moves(root, record, capsys):
    fetch = FakeChessCom({(2026, 12): [record(1)]})
    assert run_game(root, fetch, "1", "--move", "2", "--all-moves") == 1
    assert "Use either --move or --all-moves." in capsys.readouterr().err


@pytest.mark.parametrize("number", ["0", "99"])
def test_a_move_that_was_not_played(root, record, capsys, number):
    fetch = FakeChessCom({(2026, 12): [record(1)]})
    assert run_game(root, fetch, "1", "--move", number) == 1
    assert f"You made no move {number} in this game." in capsys.readouterr().err


def run_plan(root, fetch, *args, now=NOW, engines=None):
    return main(["plan", *args], root=root, fetch=fetch, engine_factory=engines or FakeEngines(), now=now)


def plan_path(root, now=NOW):
    return root / "data" / "plans" / f"{now.astimezone().date()}-alice-all.md"


@pytest.fixture
def focuses(monkeypatch):
    """The focus that the games would give; change the list to change it."""
    focuses = [Focus("mistake", "hanging")]
    monkeypatch.setattr("gambit_ai.week.choose_focus", lambda points, ranked: focuses[0])
    return focuses


HANGING, WINS = "Stop leaving things", "Turn winning positions into wins"


def test_the_plan_is_printed_and_saved(root, chesscom, capsys):
    assert run_plan(root, chesscom) == 0

    out, err = capsys.readouterr()
    assert out == plan_path(root).read_text()
    assert out.startswith("# Study plan for alice") and "your 1 game of the last 180 days" in out
    assert f"Plan saved to {plan_path(root)}" in err
    assert not (root / "data" / "reports").exists()


def test_the_plan_and_the_report_share_games_and_options(root, chesscom, capsys):
    run(root, chesscom)
    engines = FakeEngines()

    assert run_plan(root, chesscom, "--days", "7", "--time-class", "blitz", "--workers", "1", engines=engines) == 0

    assert engines.evaluations == 0
    assert "no blitz games from the last 7 days" in capsys.readouterr().out


def test_the_focus_is_kept_for_a_week(root, chesscom, capsys, focuses):
    run_plan(root, chesscom)
    focuses[0] = Focus("wins")
    for days, expected in ((6, HANGING), (7, WINS), (8, WINS)):
        capsys.readouterr()
        if days == 8:
            focuses[0] = Focus("mistake", "hanging")
        assert run_plan(root, chesscom, now=NOW + timedelta(days=days)) == 0
        assert expected in capsys.readouterr().out


def test_new_chooses_now_and_keeps_that(root, chesscom, capsys, focuses):
    run_plan(root, chesscom)
    focuses[0] = Focus("wins")
    assert run_plan(root, chesscom, "--new") == 0
    focuses[0] = None
    capsys.readouterr()

    run_plan(root, chesscom)

    assert WINS in capsys.readouterr().out


def test_a_run_that_finds_no_focus_keeps_the_stored_week(root, chesscom, capsys, focuses):
    run_plan(root, chesscom)
    [stored] = (root / "data" / "plans").glob("*.json")
    before = stored.read_text()
    focuses[0] = None
    capsys.readouterr()

    assert run_plan(root, chesscom, "--new") == 0
    assert HANGING in capsys.readouterr().out and stored.read_text() == before

    assert run_plan(root, chesscom, now=NOW + timedelta(days=9)) == 0
    assert "Nothing stands out" in capsys.readouterr().out and stored.read_text() == before


def test_each_player_and_time_class_has_its_own_focus(root, chesscom, capsys, focuses):
    run_plan(root, chesscom)
    focuses[0] = Focus("wins")
    capsys.readouterr()
    for args, expected in (
        (["--username", "Bob"], WINS), (["--time-class", "rapid"], WINS), (["--username", "ALICE", "--days", "7"], HANGING),
    ):
        assert run_plan(root, chesscom, *args) == 0
        assert expected in capsys.readouterr().out


def test_a_damaged_focus_is_chosen_anew(root, chesscom, capsys, focuses):
    run_plan(root, chesscom)
    [stored] = (root / "data" / "plans").glob("*.json")
    stored.write_text("{")
    focuses[0] = Focus("wins")
    capsys.readouterr()

    assert run_plan(root, chesscom) == 0

    assert WINS in capsys.readouterr().out


def test_the_week_starts_on_the_local_date(root, chesscom, capsys, focuses, monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        run_plan(root, chesscom, now=datetime(2026, 12, 30, 23, 30, tzinfo=timezone.utc))
    finally:
        monkeypatch.undo()
        time.tzset()

    assert "31 Dec 2026 to 6 Jan 2027" in capsys.readouterr().out


def test_failed_games_are_mentioned_in_the_plan(root, record, capsys):
    def fail(board):
        raise chess.engine.EngineError("crashed")

    assert run_plan(root, FakeChessCom({(2026, 12): [record(1)]}), engines=FakeEngines(on_evaluate=fail)) == 0

    out = capsys.readouterr().out
    assert "1 game could not be analysed and is not in this plan." in out


def test_a_plan_that_cannot_be_saved_is_one_line(root, chesscom, capsys):
    (root / "data" / "plans").write_text("a file, not a folder")

    assert run_plan(root, chesscom) == 1

    output = capsys.readouterr()
    assert output.out == "" and "plans" in output.err.splitlines()[-1]


def test_plan_help_lists_the_options(capsys):
    assert main(["plan", "--help"]) == 0
    text = capsys.readouterr().out
    for option in ("--days", "--username", "--time-class", "--workers", "--new"):
        assert option in text


def run_progress(root, fetch, *args, now=NOW, engines=None):
    return main(["progress", *args], root=root, fetch=fetch, engine_factory=engines or FakeEngines(), now=now)


def test_the_progress_is_printed_and_saved(root, chesscom, capsys):
    assert run_progress(root, chesscom) == 0

    out, err = capsys.readouterr()
    path = root / "data" / "progress" / f"{NOW.astimezone().date()}-alice-all-180-days.md"
    assert out == path.read_text() and f"Progress saved to {path}" in err
    assert out.startswith("# Progress for alice") and "`gambit plan`" in out
    assert not (root / "data" / "plans").exists()


def test_the_progress_follows_the_plan(root, record, capsys, focuses):
    fetch = FakeChessCom({(2026, 12): [record()], (2026, 5): [record(2, NOW - timedelta(days=230))]})
    run_plan(root, fetch, "--days", "30", now=NOW - timedelta(days=60))
    capsys.readouterr()

    assert run_progress(root, fetch, "--days", "30") == 0

    out = capsys.readouterr().out
    first = (NOW - timedelta(days=60)).astimezone().date()
    assert f"first chosen on {first.day} {first:%b %Y}" in out
    assert "| The 180 days before | 1 |" in out and "| Since then | 1 |" in out  # although --days is 30
    assert "## The last 15 days against the 15 days before" in out and "There is 1 game in the last 15 days" in out


def test_the_progress_remembers_earlier_focuses(root, chesscom, capsys, focuses):
    run_plan(root, chesscom, now=NOW - timedelta(days=20))
    focuses[0] = Focus("wins")
    run_plan(root, chesscom, now=NOW - timedelta(days=5))
    capsys.readouterr()

    assert run_progress(root, chesscom) == 0

    out = capsys.readouterr().out
    assert out.index("Your latest focus") < out.index("An earlier focus")


def test_an_unreadable_week_is_kept_and_mentioned(root, chesscom, capsys, focuses):
    run_plan(root, chesscom)
    [stored] = (root / "data" / "plans").glob("*.json")
    stored.write_text("{")
    capsys.readouterr()

    assert run_progress(root, chesscom) == 0
    assert f"Your earlier plans could not be read from {stored.name}" in capsys.readouterr().out

    assert run_plan(root, chesscom) == 0
    [kept] = (root / "data" / "plans").glob("*unreadable*")
    assert kept.read_text() == "{"
    assert str(kept) in capsys.readouterr().err


def test_the_progress_leaves_the_plan_alone(root, chesscom, focuses):
    run_plan(root, chesscom)
    [stored] = (root / "data" / "plans").glob("*.json")
    before = stored.read_bytes()

    assert run_progress(root, chesscom, now=NOW + timedelta(days=20)) == 0

    assert stored.read_bytes() == before


def test_failed_games_are_mentioned_in_the_progress(root, record, capsys):
    def fail(board):
        raise chess.engine.EngineError("crashed")

    assert run_progress(root, FakeChessCom({(2026, 12): [record(1)]}), engines=FakeEngines(on_evaluate=fail)) == 0

    assert "1 game could not be analysed and is not in this progress report." in capsys.readouterr().out


def test_progress_help_lists_the_options(capsys):
    assert main(["progress", "--help"]) == 0
    text = capsys.readouterr().out
    for option in ("--days", "--username", "--time-class", "--workers"):
        assert option in text


def many(record, count):
    """Games that ended an hour apart, the first of them last of all."""
    return FakeChessCom({(2026, 12): [record(n, ended=NOW - timedelta(hours=n)) for n in range(1, count + 1)]})


def run_with_first_look(root, fetch):
    """Run the report with an engine that waits after 40 games until the first look is saved, and return that."""
    looks = []

    def wait(board):
        if len(engines.started) != 42 or looks:  # one engine to learn the name, then one for each game
            return
        for _ in range(1000):
            if report_path(root).exists() and "first look" in (text := report_path(root).read_text()):
                looks.append(text)
                return
            time.sleep(0.01)

    engines = FakeEngines(on_evaluate=wait)
    assert run(root, fetch, engines, args=["--workers", "1"]) == 0
    [look] = looks
    return look


def test_a_long_first_run_saves_a_first_look(root, record, capsys):
    look = run_with_first_look(root, many(record, 80))

    assert look.startswith("# Chess report for alice")
    assert "40 games," in look
    assert "first look at 40 games, starting with your newest. Another 40 are still being analysed" in look
    out, err = capsys.readouterr()
    assert f"First look saved to {report_path(root)}" in err
    assert out == report_path(root).read_text()  # the full report has replaced it
    assert "80 games," in out and "first look" not in out


def test_a_first_look_links_to_the_schools_page_too(root, record, monkeypatch):
    monkeypatch.setattr("gambit_ai.style.MIN_GAMES", 1)
    page = root / "docs" / "schools-of-chess.md"
    page.parent.mkdir()
    page.write_text("# The schools of chess")
    assert "(../../docs/schools-of-chess.md)" in run_with_first_look(root, many(record, 80))


def test_the_newest_games_are_analysed_first(root, record):
    def stop(board):
        if engines.evaluations > 30:
            raise KeyboardInterrupt

    engines = FakeEngines(on_evaluate=stop)
    assert run(root, many(record, 5), engines, args=["--workers", "1"]) == 130

    with Store(root / "data" / "gambit.db") as store:
        done = [n for n in range(1, 6) if store.evals(f"https://www.chess.com/game/live/{n}", settings_key("Fake 1"))]
    assert done and done == list(range(1, len(done) + 1)) and len(done) < 5


@pytest.mark.parametrize("command", ["plan", "progress"])
def test_only_the_report_has_a_first_look(root, record, capsys, command):
    main([command], root=root, fetch=many(record, 80), engine_factory=FakeEngines(), now=NOW)
    assert "First look" not in capsys.readouterr().err


def test_a_short_run_has_no_first_look(root, record, capsys):
    assert run(root, many(record, 79)) == 0
    assert "First look" not in capsys.readouterr().err


def test_a_first_look_counts_the_games_analysed_before(root, record, capsys):
    assert run(root, FakeChessCom({(2026, 12): [record(200, ended=NOW - timedelta(days=9))]})) == 0
    assert "41 games," in run_with_first_look(root, many(record, 80))


@pytest.fixture
def lichess(fake_lichess, make_lichess_record):
    def games(*names, ended=NOW - timedelta(days=2), **overrides):
        times = {"createdAt": int(ended.timestamp() - 600) * 1000, "lastMoveAt": int(ended.timestamp()) * 1000}
        return fake_lichess(*[make_lichess_record(id=name, **times | overrides) for name in names])

    return games


def run_lichess(root, server, command="report", *args, engines=None, fetch=None, site=("--site", "lichess")):
    def no_chesscom(*args):
        pytest.fail("Chess.com should not be asked")

    return main(
        [command, *site, *args], root=root, fetch=fetch or no_chesscom, engine_factory=engines or FakeEngines(),
        now=NOW, lichess_opener=server,
    )


@pytest.mark.parametrize("command, folder, title", [
    ("report", "reports", "# Chess report for alice on Lichess: last 180 days"),
    ("plan", "plans", "# Study plan for alice on Lichess"),
    ("progress", "progress", "# Progress for alice on Lichess"),
])
def test_every_command_reads_lichess(root, lichess, capsys, focuses, command, folder, title):
    assert run_lichess(root, lichess("abcd1234"), command) == 0

    out, err = capsys.readouterr()
    assert out.startswith(title + "\n") and "1 game" in out
    assert "Downloading games from Lichess..." in err and "Chess.com" not in err
    names = {path.name for path in (root / "data" / folder).iterdir()}
    day = NOW.astimezone().date()
    expected = {f"{day}-alice@lichess-all.md", "alice@lichess-all.json"}
    assert names == (expected if command == "plan" else {f"{day}-alice@lichess-all-180-days.md"})


def test_the_site_can_be_set_in_the_config_file(root, lichess, capsys):
    (root / "data" / "config.toml").write_text('username = "alice"\nsite = "lichess"\n')
    assert run_lichess(root, lichess("abcd1234"), site=()) == 0
    assert "alice on Lichess" in capsys.readouterr().out


def test_the_same_name_on_both_sites_never_mixes(root, chesscom, lichess, capsys, focuses):
    server = lichess("abcd1234", "abcd5678")
    assert run(root, chesscom) == 0
    before = capsys.readouterr().out
    assert run_plan(root, chesscom) == 0
    kept = {path: path.read_text() for path in (root / "data").rglob("*alice*")}
    focuses[0] = Focus("wins")
    capsys.readouterr()

    assert run_lichess(root, server) == 0
    assert "2 games," in capsys.readouterr().out
    assert run_lichess(root, server, "plan") == 0
    assert WINS in capsys.readouterr().out
    assert {path: path.read_text() for path in kept} == kept

    engines = FakeEngines()
    assert run(root, chesscom, engines) == 0
    assert capsys.readouterr().out == before and engines.evaluations == 0


def test_offline_with_games_of_the_other_site_only(root, chesscom, lichess, capsys):
    run(root, chesscom)
    server = lichess()
    server.errors = [URLError("offline")]
    capsys.readouterr()

    assert run_lichess(root, server) == 1

    out, err = capsys.readouterr()
    assert out == "" and "offline" in err.splitlines()[-1]


def test_a_lichess_download_that_breaks_is_mentioned(root, lichess, capsys, broken):
    server = lichess("abcd1234", "abcd5678")
    server.breaks = [(1, broken)]
    assert run_lichess(root, server) == 0
    out = capsys.readouterr().out
    assert "1 game," in out and "The connection to Lichess broke off. Some games may be missing" in out

    assert run_lichess(root, server) == 0
    out = capsys.readouterr().out
    assert "2 games," in out and "missing" not in out


def test_an_unknown_lichess_player(root, lichess, capsys):
    server = lichess()
    server.errors = [HTTPError("https://lichess.org", 404, "", {}, io.BytesIO())]
    assert run_lichess(root, server) == 1
    assert capsys.readouterr().err.splitlines()[-1] == "No Lichess player named alice"


@pytest.mark.parametrize("link", [
    "https://lichess.org/abcd1234", "lichess.org/abcd1234/black", "https://lichess.org/abcd1234/white#24",
    "https://lichess.org/abcd1234wxyz", "https://lichess.org/game/abcd1234/black", "https://www.lichess.org/abcd1234?x=1", " https://lichess.org/abcd1234/ ",
])
def test_a_lichess_link_picks_the_site(root, lichess, capsys, link):
    assert run_lichess(root, lichess("ABCD1234", "abcd1234", "zzzz9999"), "game", link, site=()) == 0
    out = capsys.readouterr().out
    assert out.startswith("# You (1000)") and "https://lichess.org/abcd1234\n" in out


def test_a_chess_com_link_picks_the_site(root, chesscom, lichess, capsys):
    server = lichess("abcd1234")
    link = "https://www.chess.com/game/live/1"
    assert run_lichess(root, server, "game", link, fetch=chesscom) == 0
    assert "/live/1\n" in capsys.readouterr().out and server.requests == []


@pytest.mark.parametrize("args", [("abcd1234",), ()])
def test_a_lichess_game_by_its_id_or_the_latest(root, lichess, capsys, args):
    assert run_lichess(root, lichess("abcd1234"), "game", *args) == 0
    assert "https://lichess.org/abcd1234\n" in capsys.readouterr().out


def test_an_id_of_digits_is_a_lichess_game_on_lichess(root, lichess, capsys):
    assert run_lichess(root, lichess("12345678"), "game", "12345678") == 0
    assert "https://lichess.org/12345678\n" in capsys.readouterr().out


@pytest.mark.parametrize("link", ["https://lichess.org/@/alice", "https://notlichess.org/abcd1234", "abcd", "abcd1234x",
    "https://lichess.org/training", "lichess.org/analysis/", "https://lichess.org/streamer?x=1", "https://lichess.org/Practice",
    "https://lichess.org/insights", "https://lichess.org/timeline", "https://lichess.org/features", "training",
])
def test_other_lichess_addresses_are_rejected(root, lichess, capsys, link):
    server = lichess("abcd1234")
    assert run_lichess(root, server, "game", link) == 1
    assert capsys.readouterr().err == f"{link} is not a Lichess game link or ID.\n"
    assert server.requests == []


def test_an_unknown_lichess_game_is_explained(root, lichess, capsys):
    assert run_lichess(root, lichess("abcd1234"), "game", "https://lichess.org/zzzz9999", site=()) == 1
    err = capsys.readouterr().err
    assert "Game zzzz9999 is not among alice's Lichess games of the last 180 days" in err
    assert "gambit report --site lichess --days N" in err

    assert run_lichess(root, lichess(), "game", "--username", "carol") == 1
    assert "No games found for carol on Lichess in the last 180 days" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["report", "plan", "progress", "game"])
def test_the_help_lists_the_site(capsys, command):
    assert main([command, "--help"]) == 0
    assert "--site" in capsys.readouterr().out


def test_an_unknown_site_is_one_line(root, chesscom, capsys):
    assert run(root, chesscom, args=["--site", "chess24"]) == 1
    assert capsys.readouterr().err == "site must be one of: chess.com, lichess.\n"


@pytest.mark.parametrize("configured, option, link, advice", [
    ("chess.com", (), "999", "gambit report --days N"),
    ("lichess", (), "https://www.chess.com/game/live/999", "gambit report --site chess.com --days N"),
    ("lichess", ("--site", "chess.com"), "999", "gambit report --site chess.com --days N"),
    ("lichess", (), "zzzz9999", "gambit report --site lichess --days N"),
])
def test_the_advice_for_an_older_game_is_for_its_site(root, chesscom, lichess, capsys, configured, option, link, advice):
    (root / "data" / "config.toml").write_text(f'username = "alice"\nsite = "{configured}"\n')
    assert run_lichess(root, lichess(), "game", link, fetch=chesscom, site=option) == 1
    assert advice in capsys.readouterr().err


@pytest.mark.parametrize("configured, args, hint", [
    ("chess.com", (), "`gambit plan`"),
    ("chess.com", ("--time-class", "blitz"), "`gambit plan --time-class blitz`"),
    ("chess.com", ("--site", "lichess", "--time-class", "blitz"), "`gambit plan --site lichess --time-class blitz`"),
    ("lichess", (), "`gambit plan --site lichess`"),
    ("lichess", ("--site", "chess.com"), "`gambit plan --site chess.com`"),
])
def test_the_progress_page_names_the_plan_of_its_site(root, record, lichess, capsys, configured, args, hint):
    (root / "data" / "config.toml").write_text(f'username = "alice"\nsite = "{configured}"\n')
    fetch = FakeChessCom({(2026, 12): [record(time_class="blitz")]})
    assert run_lichess(root, lichess("abcd1234"), "progress", *args, fetch=fetch, site=()) == 0
    assert hint in capsys.readouterr().out


def test_a_wait_for_lichess_is_announced(root, lichess, capsys, monkeypatch):
    server, heard = lichess("abcd1234"), []
    server.errors = [HTTPError("https://lichess.org", 429, "", {}, io.BytesIO())]
    monkeypatch.setattr("gambit_ai.cli.sleep", lambda seconds: heard.append((seconds, capsys.readouterr().err)))
    assert run_lichess(root, server) == 0
    [(seconds, said)] = heard
    assert seconds == 60 and "Lichess is busy. Trying again in 60 seconds..." in said
