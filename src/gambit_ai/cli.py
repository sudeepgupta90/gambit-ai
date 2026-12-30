"""The `gambit` command."""

import argparse
import itertools
import logging
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess.engine

from gambit_ai.analysis import MIN_PLIES, Engine, analyse_games, ply_count, settings_key
from gambit_ai.chesscom import NetworkError, UnknownPlayer, fetch_month, months_between, parse_game
from gambit_ai.config import ConfigError, Settings, load_settings
from gambit_ai.facts import derive
from gambit_ai.report import render
from gambit_ai.stockfish import EngineSetupError, find_stockfish, install_stockfish
from gambit_ai.store import Store


class CommandError(Exception):
    """Ends the command with this one-line message."""


def main(
    argv: list[str] | None = None,
    root: Path | None = None,
    fetch=fetch_month,
    engine_factory=Engine,
    install=install_stockfish,
    now: datetime | None = None,
) -> int:
    """Run the command and return its exit code.

    `root` is the project folder, by default the current one. `now` is a
    timezone-aware datetime, by default the current time.
    """
    args = vars(_parser().parse_args(argv))
    del args["command"]
    root = Path.cwd() if root is None else root
    now = datetime.now(timezone.utc) if now is None else now
    # Ctrl-C also reaches Stockfish, and asyncio then warns about a process that is already gone.
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    try:
        _report(load_settings(root, args), root, now, fetch, engine_factory, install)
    except KeyboardInterrupt:
        if sys.stderr.isatty():
            _say("")  # leave the progress line
        _say("Interrupted. Your progress is saved; run the same command to carry on.")
        return 130
    except (ConfigError, EngineSetupError, CommandError) as error:
        _say(" ".join(str(error).split()))
        return 1
    except (OSError, sqlite3.Error) as error:
        _say(" ".join(f"Could not use the files in {root / 'data'} (gambit.db, reports): {error}".split()))
        return 1
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gambit", description="Find the recurring weaknesses in your chess games.")
    commands = parser.add_subparsers(dest="command", required=True)
    report = commands.add_parser(
        "report",
        help="report on your recent games",
        description="Report on your recent games. Options override data/config.toml.",
    )
    report.add_argument("--days", type=int, metavar="N", help="how far back to look (default: 30)")
    report.add_argument("--username", metavar="NAME", help="your Chess.com username")
    report.add_argument("--time-class", metavar="CLASS", help="rapid, blitz, bullet, daily or all (default: all)")
    report.add_argument("--workers", type=int, metavar="N", help="games analysed at once (default: 4)")
    return parser


def _report(settings: Settings, root: Path, now: datetime, fetch, engine_factory, install) -> None:
    since = now - timedelta(days=settings.days)
    notices = []
    with Store(root / "data" / "gambit.db") as store:
        network_error = _download(store, settings.username, since, now, fetch)
        if network_error:
            if not store.games(settings.username, since=0):
                raise CommandError(str(network_error))
            notices.append(f"{network_error}. The newest games may be missing.")
        games = store.games(settings.username, int(since.timestamp()), settings.time_class)
        facts = []
        if games:
            path = find_stockfish(settings.stockfish, root)
            if path is None:
                _say("No Stockfish found. Downloading it (81 MB) to engines/stockfish...")
                path = install(root)
            failed, key = _analyse(games, store, str(path), settings.workers, engine_factory)
            if failed:
                games_are = "game could not be analysed and is" if len(failed) == 1 else "games could not be analysed and are"
                notices.append(f"{len(failed)} {games_are} not in this report.")
            # Games that failed, or were too short to analyse, have no evaluations.
            for game in games:
                evals = store.evals(game.id, key)
                if evals:
                    facts.append(derive(game, evals))

    text = render(facts, settings.days, notices)
    saved = root / "data" / "reports" / f"{now.astimezone().date()}.md"
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    _say(f"Report saved to {saved}")


def _download(store: Store, username: str, since: datetime, now: datetime, fetch) -> NetworkError | None:
    """Store the games of each month that may have new ones. Return the error that stopped it, if any."""
    # Chess.com's monthly archives run on UTC.
    now = now.astimezone(timezone.utc)
    months = [
        month
        for month in months_between(since.astimezone(timezone.utc), now)
        if not store.is_final(username, *month)
    ]
    if months:
        _say("Downloading games from Chess.com...")
    for year, month in months:
        try:
            records = fetch(username, year, month)
        except UnknownPlayer as error:
            raise CommandError(f"No Chess.com player named {username}") from error
        except NetworkError as error:
            return error
        games = [game for record in records if (game := parse_game(record, username))]
        next_month = datetime(year + month // 12, month % 12 + 1, 1, tzinfo=timezone.utc)
        store.save_month(username, year, month, games, final=now >= next_month + timedelta(days=1))
    return None


def _analyse(games, store: Store, path: str, workers: int, engine_factory) -> tuple[list[str], str]:
    """Evaluate what is new. Return the failed games' IDs and the key the evaluations are stored under."""
    names = []
    starts = itertools.count()

    def start_engine(engine_path):
        engine = engine_factory(engine_path)
        names.append(engine.name)
        # analyse_games starts one engine to learn its name; the next one is the first to analyse.
        if next(starts) == 1:
            _say("Analysing your games. A first run can take a few minutes.")
        return engine

    try:
        failed = analyse_games(games, store, path, workers, _progress, start_engine)
    except (OSError, chess.engine.EngineError) as error:
        raise CommandError(f"Could not run Stockfish at {path}: {error}") from error
    return failed, settings_key(names[0])


def _progress(done: int, total: int) -> None:
    line = f"Analysed {done}/{total} games"
    if sys.stderr.isatty():
        print(f"\r{line}", end="\n" if done == total else "", file=sys.stderr, flush=True)
    elif done * 4 // total > (done - 1) * 4 // total:  # at most four lines
        _say(line)


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)
