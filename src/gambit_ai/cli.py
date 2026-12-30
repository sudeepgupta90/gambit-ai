"""The `gambit` command."""

import itertools
import logging
import re
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

import chess.engine
import typer

from gambit_ai.analysis import MIN_PLIES, Engine, analyse_games, ply_count, settings_key
from gambit_ai.chesscom import Game, NetworkError, UnknownPlayer, fetch_month, months_between, parse_game
from gambit_ai.config import ConfigError, Settings, load_settings
from gambit_ai.facts import GameFacts, derive
from gambit_ai.game import render_game
from gambit_ai.report import render
from gambit_ai.stockfish import EngineSetupError, find_stockfish, install_stockfish
from gambit_ai.store import Store

FAILURES_SHOWN = 5
ADDRESS = re.compile(r"(?:https?://)?(?:[\w-]+\.)*chess\.com(/.*)", re.IGNORECASE)

app = typer.Typer(no_args_is_help=True, add_completion=False)


@dataclass(frozen=True)
class Tools:
    """What the commands work with; tests replace the parts that reach outside."""

    root: Path
    now: datetime
    fetch: Callable
    engine_factory: Callable
    install: Callable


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
    root = Path.cwd() if root is None else root
    now = datetime.now(timezone.utc) if now is None else now

    def run(command, options: dict, *args) -> int:
        """Run `command(settings, tools, *args)` and return the exit code."""
        return _run(command, options, args, Tools(root, now, fetch, engine_factory, install))

    try:
        app(args=argv, prog_name="gambit", obj=run)
    except SystemExit as exit:  # how Typer ends every command
        return exit.code
    return 0


@app.callback()
def _gambit() -> None:
    """Find the recurring weaknesses in your chess games."""


@app.command("report")
def _report_command(
    context: typer.Context,
    days: Annotated[int | None, typer.Option(help="How far back to look (default: 180).")] = None,
    username: Annotated[str | None, typer.Option(help="Your Chess.com username.")] = None,
    time_class: Annotated[str | None, typer.Option(help="rapid, blitz, bullet, daily or all (default: all).")] = None,
    workers: Annotated[int | None, typer.Option(help="Games analysed at once (default: 4).")] = None,
) -> None:
    """Report on your recent games. Options override data/config.toml."""
    options = {"days": days, "username": username, "time_class": time_class, "workers": workers}
    raise typer.Exit(context.obj(_report, options))


@app.command("game")
def _game_command(
    context: typer.Context,
    link: Annotated[str | None, typer.Argument(help="Chess.com link or number (default: your latest game).")] = None,
    username: Annotated[str | None, typer.Option(help="Your Chess.com username.")] = None,
    all_moves: Annotated[bool, typer.Option("--all-moves", help="List every move of both players.")] = False,
) -> None:
    """Show what decided one of your games."""
    raise typer.Exit(context.obj(_game, {"username": username}, link, all_moves))


def _run(command, options: dict, args: tuple, tools: Tools) -> int:
    """Run the command and return the exit code, with one line on stderr if it fails."""
    # Ctrl-C also reaches Stockfish, and asyncio then warns about a process that is already gone.
    logging.getLogger("asyncio").setLevel(logging.ERROR)
    try:
        command(load_settings(tools.root, options), tools, *args)
    except KeyboardInterrupt:
        if sys.stderr.isatty():
            _say("")  # leave the progress line
        _say("Interrupted. Your progress is saved; run the same command to carry on.")
        return 130
    except (ConfigError, EngineSetupError, CommandError) as error:
        _say(" ".join(str(error).split()))
        return 1
    except (OSError, sqlite3.Error) as error:
        _say(" ".join(f"Could not use the files in {tools.root / 'data'} (gambit.db, reports): {error}".split()))
        return 1
    return 0


def _report(settings: Settings, tools: Tools) -> None:
    since = tools.now - timedelta(days=settings.days)
    notices = []
    with Store(tools.root / "data" / "gambit.db") as store:
        network_error = _download(store, settings.username, since, tools)
        if network_error:
            if not store.games(settings.username, since=0):
                raise CommandError(str(network_error))
            notices.append(f"{network_error}. Some games may be missing.")
        games = store.games(settings.username, int(since.timestamp()), settings.time_class)
        facts, failed = _facts(
            games, store, settings, tools,
            "Analysing your games. A first run can take half an hour. Ctrl-C keeps what is done.",
        )
        if failed:
            for game_id, reason in list(failed.items())[:FAILURES_SHOWN]:
                _say(f"Could not analyse {game_id}: {reason}")
            games_are = "game could not be analysed and is" if len(failed) == 1 else "games could not be analysed and are"
            notices.append(f"{len(failed)} {games_are} not in this report.")

    text = render(facts, settings.days, notices, settings.username, settings.time_class)
    saved = tools.root / "data" / "reports" / f"{tools.now.astimezone().date()}-{settings.username.lower()}-{settings.time_class}-{settings.days}-days.md"
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    _say(f"Report saved to {saved}")


def _game(settings: Settings, tools: Tools, link: str | None, all_moves: bool) -> None:
    number, kind = (None, None) if link is None else _parse_link(link)
    with Store(tools.root / "data" / "gambit.db") as store:
        game = _find_game(store, settings.username, number, kind) if number else None
        if game is None:
            since = tools.now - timedelta(days=settings.days)
            network_error = _download(store, settings.username, since, tools)
            game = _find_game(store, settings.username, number, kind)
            if network_error:
                if game is None:
                    raise CommandError(str(network_error))
                if number is None:
                    _say(f"{network_error}. This is the latest game already downloaded.")
        if game is None:
            if number is None:
                raise CommandError(f"No games found for {settings.username} in the last {settings.days} days.")
            raise CommandError(
                f"Game {number} is not among {settings.username}'s games of the last {settings.days} days. "
                "For an older one, first run: gambit report --days N"
            )
        facts, failed = _facts(
            [game], store, settings, tools, "Analysing the game. This takes about half a minute."
        )
    if failed:
        raise CommandError(f"Could not analyse {game.id}: {failed[game.id]}")
    if not facts:
        raise CommandError(f"{game.id} is too short to analyse.")
    sys.stdout.write(render_game(facts[0], all_moves))


def _parse_link(link: str) -> tuple[str, str | None]:
    """Return the number of the game, and "live" or "daily" if the link says which."""
    text = link.strip()
    if re.fullmatch(r"\d+", text):
        return text, None
    address = ADDRESS.fullmatch(text)
    path = address[1].lower() if address else ""
    number = re.search(r"(?:/(?:game|live|daily)/|[#?&]g=)(\d+)(?![^/?#&])", path)
    if not number:
        raise CommandError(f"{link} is not a Chess.com game link or number.")
    kind = re.search(r"/(live|daily)\b", path)
    return number[1], kind and kind[1]


def _find_game(store: Store, username: str, number: str | None, kind: str | None) -> Game | None:
    """Return the stored game with this number and, if given, of this kind; without a number, the latest one."""
    games = store.games(username, since=0)
    if number is None:
        return games[-1] if games else None
    for game in games:
        _, game_kind, game_number = game.id.rsplit("/", 2)
        if game_number == number and kind in (None, game_kind):
            return game
    return None


def _facts(
    games: list[Game], store: Store, settings: Settings, tools: Tools, announcement: str
) -> tuple[list[GameFacts], dict[str, str]]:
    """Analyse what is new, after saying so with `announcement`. Return the facts, and the games that failed with the reasons."""
    if not games:
        return [], {}
    path = find_stockfish(settings.stockfish, tools.root)
    if path is None:
        _say("No Stockfish found. Downloading it (81 MB) to engines/stockfish...")
        path = tools.install(tools.root)
    failed, key = _analyse(games, store, str(path), settings.workers, tools.engine_factory, announcement)
    # Games that failed, or were too short to analyse, have no evaluations.
    return [derive(game, evals) for game in games if (evals := store.evals(game.id, key))], failed


def _download(store: Store, username: str, since: datetime, tools: Tools) -> NetworkError | None:
    """Store the games of each month that may have new ones. Return the error that stopped it, if any."""
    # Chess.com's monthly archives run on UTC.
    now = tools.now.astimezone(timezone.utc)
    months = [
        month
        for month in months_between(since.astimezone(timezone.utc), now)
        if not store.is_final(username, *month)
    ]
    if months:
        _say("Downloading games from Chess.com...")
    for year, month in months:
        try:
            records = tools.fetch(username, year, month)
        except UnknownPlayer as error:
            raise CommandError(f"No Chess.com player named {username}") from error
        except NetworkError as error:
            return error
        games = [game for record in records if (game := parse_game(record, username))]
        next_month = datetime(year + month // 12, month % 12 + 1, 1, tzinfo=timezone.utc)
        store.save_month(username, year, month, games, final=now >= next_month + timedelta(days=1))
    return None


def _analyse(games, store: Store, path: str, workers: int, engine_factory, announcement: str) -> tuple[dict[str, str], str]:
    """Evaluate what is new. Return the failed games with reasons, and the key the evaluations are stored under."""
    names = []
    starts = itertools.count()

    def start_engine(engine_path):
        engine = engine_factory(engine_path)
        names.append(engine.name)
        # analyse_games starts one engine to learn its name; the next one is the first to analyse.
        if next(starts) == 1:
            _say(announcement)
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
