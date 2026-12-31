"""The `gambit` command."""

import itertools
import logging
import os
import re
import sqlite3
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from time import monotonic, sleep
from typing import Annotated

import chess.engine
import typer

from gambit_ai import lichess
from gambit_ai.analysis import MIN_PLIES, Engine, analyse_games, ply_count, settings_key
from gambit_ai.chesscom import (
    UNREADABLE,
    Game,
    NetworkError,
    UnknownPlayer,
    fetch_month,
    months_between,
    parse_game,
)
from gambit_ai.config import ConfigError, Settings, load_settings
from gambit_ai.facts import GameFacts, derive
from gambit_ai.focus import Chosen, load_week, save_week
from gambit_ai.game import render_game
from gambit_ai.plan import render_plan
from gambit_ai.progress import first_day, render_progress
from gambit_ai.report import render
from gambit_ai.sheet import render_sheet
from gambit_ai.stockfish import EngineSetupError, find_stockfish, install_stockfish
from gambit_ai.store import Store
from gambit_ai.week import find, this_week
from gambit_ai.wording import count_games

FAILURES_SHOWN = 5
FIRST_LOOK = 40  # games, a few minutes of analysis; only worth it if as many are left
CHAT_GAMES = 10  # new games to analyse while a chat waits, about 40 seconds
FIRST_RUN = "Analysing your games. A first run can take half an hour. Ctrl-C keeps what is done."
ADDRESS = re.compile(r"(?:https?://)?(?:[\w-]+\.)*(chess\.com|lichess\.org)(/.*)", re.IGNORECASE)
# A player's own link has 12 characters, of which the first 8 name the game.
LICHESS_GAME = re.compile(r"(?:/game)?/([A-Za-z0-9]{8})(?:[A-Za-z0-9]{4})?(?:/(?:white|black))?/?(?:[?#].*)?")
# Pages of Lichess whose names are as long as the ID of a game.
LICHESS_PAGES = {"analysis", "bookmark", "features", "insights", "manifest", "practice", "streamer", "timeline", "training"}

# Options that several commands share.
Days = Annotated[int | None, typer.Option(help="How far back to look (default: 180).")]
Username = Annotated[str | None, typer.Option(help="Your username on the site.")]
Site = Annotated[str | None, typer.Option(help="chess.com or lichess (default: chess.com).")]
TimeClass = Annotated[str | None, typer.Option(help="rapid, blitz, bullet, daily or all (default: all).")]
Workers = Annotated[int | None, typer.Option(help="Games analysed at once (default: 4).")]

FirstLook = Callable[[list[GameFacts], int], None]  # gets the facts so far, and how many games are left

app = typer.Typer(no_args_is_help=True, add_completion=False)


@dataclass(frozen=True)
class Tools:
    """What the commands work with; tests replace the parts that reach outside."""

    root: Path
    now: datetime
    fetch: Callable
    lichess_opener: Callable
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
    lichess_opener=urllib.request.urlopen,
) -> int:
    """Run the command and return its exit code.

    `root` is the project folder, by default the current one. `now` is a
    timezone-aware datetime, by default the current time.
    """
    root = Path.cwd() if root is None else root
    now = datetime.now(timezone.utc) if now is None else now
    # In a file or a pipe, Windows would use an encoding that lacks letters of some openings.
    sys.stdout.reconfigure(encoding="utf-8")

    def run(command, options: dict, *args, folder: Path | None = None) -> int:
        """Run `command(settings, tools, *args)` and return the exit code."""
        return _run(command, options, args, Tools(folder or root, now, fetch, lichess_opener, engine_factory, install))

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
    days: Days = None,
    username: Username = None,
    site: Site = None,
    time_class: TimeClass = None,
    workers: Workers = None,
) -> None:
    """Report on your recent games. Options override data/config.toml."""
    options = {"days": days, "username": username, "site": site, "time_class": time_class, "workers": workers}
    raise typer.Exit(context.obj(_report, options))


@app.command("plan")
def _plan_command(
    context: typer.Context,
    days: Days = None,
    username: Username = None,
    site: Site = None,
    time_class: TimeClass = None,
    workers: Workers = None,
    new: Annotated[bool, typer.Option("--new", help="Choose a focus now, before the week ends.")] = False,
) -> None:
    """Get one thing to work on this week. Options override data/config.toml."""
    options = {"days": days, "username": username, "site": site, "time_class": time_class, "workers": workers}
    raise typer.Exit(context.obj(_plan, options, new))


@app.command("progress")
def _progress_command(
    context: typer.Context,
    days: Days = None,
    username: Username = None,
    site: Site = None,
    time_class: TimeClass = None,
    workers: Workers = None,
) -> None:
    """See whether your weaknesses are shrinking. Options override data/config.toml."""
    options = {"days": days, "username": username, "site": site, "time_class": time_class, "workers": workers}
    raise typer.Exit(context.obj(_show_progress, options))


@app.command("game")
def _game_command(
    context: typer.Context,
    link: Annotated[str | None, typer.Argument(help="Link or number of the game (default: your latest).")] = None,
    username: Username = None,
    site: Site = None,
    all_moves: Annotated[bool, typer.Option("--all-moves", help="List every move of both players.")] = False,
    move: Annotated[
        int | None, typer.Option(help="Instead, print the facts about your move with this number, for a chatbot to explain.")
    ] = None,
) -> None:
    """Show what decided one of your games."""
    raise typer.Exit(context.obj(_game, {"username": username, "site": site}, link, all_moves, move))


@app.command("coach")
def _coach_command(
    context: typer.Context,
    folder: Annotated[
        Path | None, typer.Option(help="The folder with your data folder, for programs that start elsewhere.")
    ] = None,
    username: Username = None,
    site: Site = None,
) -> None:
    """Let a chatbot look up your games. A chat program starts this itself, as an MCP server."""
    raise typer.Exit(context.obj(_coach, {"username": username, "site": site}, folder=folder and folder.absolute()))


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
        _say(" ".join(f"Could not use the files in {tools.root / 'data'} (gambit.db, reports, plans, progress): {error}".split()))
        return 1
    return 0


def _report(settings: Settings, tools: Tools) -> None:
    name = f"{_today(tools)}-{_file_name(settings)}-{settings.time_class}-{settings.days}-days.md"
    path = tools.root / "data" / "reports" / name
    schools = _link(path, tools.root / "docs" / "schools-of-chess.md")

    def first_look(facts: list[GameFacts], left: int) -> None:
        notice = (
            f"This is a first look at {count_games(len(facts))}, starting with your newest. Another {left} are still being "
            "analysed, and the full report will replace this one."
        )
        _save(render(facts, settings.days, [notice], _player(settings), settings.time_class, schools), path)
        _say(f"\nFirst look saved to {path}. The full report will replace it.")

    facts, notices = _recent_facts(settings, tools, "report", first_look=first_look)
    _publish(render(facts, settings.days, notices, _player(settings), settings.time_class, schools), path, "Report")


def _link(source: Path, page: Path) -> str | None:
    """Return the link from one file to another, or None if the page is not there."""
    return Path(os.path.relpath(page, source.parent)).as_posix() if page.is_file() else None


def _plan(settings: Settings, tools: Tools, new: bool) -> None:
    facts, notices = _recent_facts(settings, tools, "plan")
    found, today = find(facts), _today(tools)
    stored = _week_file(settings, tools)
    week = this_week(found, load_week(stored), today, new)
    if week.focus:  # otherwise keep the stored one, which knows the positions already shown
        if stored.exists() and not load_week(stored):
            kept = stored.with_name(f"{stored.stem}-unreadable-{tools.now:%Y%m%d-%H%M%S}.txt")
            stored.replace(kept)
            _say(f"Your earlier plans could not be read. The file is kept as {kept}")
        save_week(stored, week)
    text = render_plan(found, week, settings.days, notices, _player(settings), settings.time_class)
    _publish(text, stored.with_name(f"{today}-{stored.stem}.md"), "Plan")


def _show_progress(settings: Settings, tools: Tools) -> None:
    today = _today(tools)
    history, since, unreadable = _focuses(settings, tools)
    facts, notices = _recent_facts(settings, tools, "progress report", since)
    notices += unreadable
    text = render_progress(
        facts, history, settings.days, notices, _player(settings), settings.time_class, tools.now, _site_option(settings)
    )
    name = f"{today}-{_file_name(settings)}-{settings.time_class}-{settings.days}-days.md"
    _publish(text, tools.root / "data" / "progress" / name, "Progress")


def _focuses(settings: Settings, tools: Tools) -> tuple[tuple[Chosen, ...], datetime, list[str]]:
    """Return what the player worked on, from when games are needed to judge it, and a notice if it cannot be read."""
    stored = _week_file(settings, tools)
    week = load_week(stored)
    history = week.history if week else ()
    # The focuses are compared with games from before them, which can be older than --days.
    since = datetime.combine(first_day(history, settings.days, _today(tools)), time()).astimezone(timezone.utc)
    if week or not stored.exists():
        return history, since, []
    return history, since, [
        f"Your earlier plans could not be read from {stored.name}, so they are not in this progress report."
    ]


def _week_file(settings: Settings, tools: Tools) -> Path:
    return tools.root / "data" / "plans" / f"{_file_name(settings)}-{settings.time_class}.json"


def _file_name(settings: Settings) -> str:
    """Return the player's name for files. No username has an @, so those of the two sites cannot clash."""
    return settings.username.lower() + ("" if settings.site == "chess.com" else f"@{settings.site}")


def _player(settings: Settings) -> str:
    return settings.username if settings.site == "chess.com" else f"{settings.username} on {settings.site_name}"


def _site_option(settings: Settings) -> str:
    """Return what a command in our advice needs to use this site; nothing if the player never chose a site."""
    if settings.site == settings.configured_site == "chess.com":
        return ""
    return f" --site {settings.site}"


def _recent_facts(
    settings: Settings, tools: Tools, output: str, since: datetime | None = None, first_look: FirstLook | None = None
) -> tuple[list[GameFacts], list[str]]:
    """Download and analyse the games since then, by default those of the last `settings.days` days.

    Return the facts, and what the reader of the `output` must know. A long run calls `first_look` on the way.
    """
    since = since or tools.now - timedelta(days=settings.days)
    notices = []
    with Store(tools.root / "data" / "gambit.db") as store:
        network_error = _download(store, settings, since, tools)
        if network_error:
            if not store.games(settings.username, since=0, site=settings.site):
                raise CommandError(str(network_error))
            notices.append(f"{network_error}. Some games may be missing.")
        games = store.games(settings.username, int(since.timestamp()), settings.time_class, settings.site)
        facts, failed = _facts(games, store, settings, tools, FIRST_RUN, first_look)
    if failed:
        for game_id, reason in list(failed.items())[:FAILURES_SHOWN]:
            _say(f"Could not analyse {game_id}: {reason}")
        games_are = "game could not be analysed and is" if len(failed) == 1 else "games could not be analysed and are"
        notices.append(f"{len(failed)} {games_are} not in this {output}.")
    return facts, notices


def _today(tools: Tools) -> date:
    return tools.now.astimezone().date()


def _save(text: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _publish(text: str, path: Path, name: str) -> None:
    """Save the text, print it, and say where it is."""
    _save(text, path)
    sys.stdout.write(text)
    _say(f"{name} saved to {path}")


def _game(settings: Settings, tools: Tools, link: str | None, all_moves: bool, move: int | None) -> None:
    if all_moves and move is not None:
        raise CommandError("Use either --move or --all-moves.")
    facts, note = _open_game(settings, tools, link)
    if note:
        _say(note)
    if move is None:
        sys.stdout.write(render_game(facts, all_moves))
    else:
        sys.stdout.write(_sheet(facts, move, settings, tools))


def _open_game(settings: Settings, tools: Tools, link: str | None) -> tuple[GameFacts, str | None]:
    """Return the facts about the game, by default the latest, and what the player must know about the choice."""
    number = kind = note = None
    if link is not None:
        site, number, kind = _parse_link(link, settings)
        settings = replace(settings, site=site)
    with Store(tools.root / "data" / "gambit.db") as store:
        game = _find_game(store, settings, number, kind) if number else None
        if game is None:
            since = tools.now - timedelta(days=settings.days)
            network_error = _download(store, settings, since, tools)
            game = _find_game(store, settings, number, kind)
            if network_error:
                if game is None:
                    raise CommandError(str(network_error))
                if number is None:
                    note = f"{network_error}. This is the latest game already downloaded."
        if game is None:
            if number is None:
                raise CommandError(f"No games found for {_player(settings)} in the last {settings.days} days.")
            of_site = "" if settings.site == "chess.com" else "Lichess "
            raise CommandError(
                f"Game {number} is not among {settings.username}'s {of_site}games of the last {settings.days} days. "
                f"For an older one, first run: gambit report{_site_option(settings)} --days N"
            )
        facts, failed = _facts(
            [game], store, settings, tools, "Analysing the game. This takes about half a minute."
        )
    if failed:
        raise CommandError(f"Could not analyse {game.id}: {failed[game.id]}")
    if not facts:
        raise CommandError(f"{game.id} is too short to analyse.")
    return facts[0], note


def _coach(settings: Settings, tools: Tools) -> None:
    """Answer the questions of a chat program until it closes the connection."""
    try:
        from gambit_ai.coach import Desk, create_server
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] not in ("mcp", "mcp_types", "pydantic"):
            raise
        raise CommandError('The coach needs one more library. In the folder with the code of gambit, run: pip install ".[coach]"') from error
    started = monotonic()

    def no_install(root: Path) -> Path:
        raise CommandError("There is no Stockfish yet. Run gambit report once in a terminal, which downloads it.")

    def current() -> Tools:
        """The same tools, at the time it is now: a chat can stay open for days."""
        return replace(tools, now=tools.now + timedelta(seconds=monotonic() - started), install=no_install)

    def stored() -> list[Game]:
        with Store(tools.root / "data" / "gambit.db") as store:
            return store.games(settings.username, since=0, site=settings.site)

    def recent(count: int) -> tuple[list[Game], str | None]:
        now = current()
        with Store(tools.root / "data" / "gambit.db") as store:
            error = _download(store, settings, now.now - timedelta(days=settings.days), now)
        games = stored()[: -count - 1 : -1]
        if not games:
            raise CommandError(str(error) if error else f"No games found in the last {settings.days} days.")
        return games, f"{error}. Some games may be missing." if error else None

    def analysed(period: Settings, now: Tools, since: datetime, output: str) -> tuple[list[GameFacts], list[Game], list[str]]:
        """Return the facts, their games, and notes. Unlike a command, leave out new games if they would take long."""
        notes = []
        with Store(tools.root / "data" / "gambit.db") as store:
            error = _download(store, period, since, now)
            games = store.games(period.username, int(since.timestamp()), period.time_class, period.site)
            if not games:
                raise CommandError(str(error) if error else f"No games found in the last {period.days} days.")
            if error:
                notes.append(f"{error}. Some games may be missing.")
            key = _evaluated_with(settings, now)
            new = {game.id for game in games if not store.evals(game.id, key) and ply_count(game) >= MIN_PLIES}
            if len(new) > CHAT_GAMES:
                games = [game for game in games if game.id not in new]
                notes.append(
                    f"{count_games(len(new))} {'is' if len(new) == 1 else 'are'} not analysed yet and not in this "
                    f"{output}. To add them, the player can run gambit report in a terminal."
                )
            facts, failed = _facts(games, store, period, now, "Analysing the new games.")
        if failed:
            notes.append(f"{count_games(len(failed))} could not be analysed.")
        if not facts:
            raise CommandError(" ".join(notes) or "These games are too short to analyse.")
        return facts, games, notes

    def report(days: int | None) -> tuple[str, list[Game], str | None]:
        now, period = current(), replace(settings, days=days or settings.days)
        facts, games, notes = analysed(period, now, now.now - timedelta(days=period.days), "report")
        return render(facts, period.days, [], "the player", period.time_class), games, " ".join(notes) or None

    def progress(recent_days: int | None) -> tuple[str, str | None]:
        # The page compares the two halves of a period.
        now, period = current(), replace(settings, days=2 * recent_days if recent_days else settings.days)
        history, since, unreadable = _focuses(period, now)
        facts, _, notes = analysed(period, now, since, "answer")
        text = render_progress(
            facts, history, period.days, [], "the player", period.time_class, now.now, _site_option(period)
        )
        return text, " ".join(notes + unreadable) or None

    create_server(
        Desk(
            recent=recent,
            stored=stored,
            open=lambda link: _open_game(settings, current(), link),
            sheet=lambda facts, move: _sheet(facts, move, settings, current()),
            report=report,
            progress=progress,
            errors=(CommandError, EngineSetupError, OSError, sqlite3.Error),
            username=settings.username,
            root=tools.root,
        )
    ).run()


def _evaluated_with(settings: Settings, tools: Tools) -> str:
    """Return the key of the evaluations that the present Stockfish makes."""
    path = str(find_stockfish(settings.stockfish, tools.root) or tools.install(tools.root))
    try:
        with tools.engine_factory(path) as engine:
            return settings_key(engine.name)
    except (OSError, chess.engine.EngineError) as error:
        raise CommandError(f"Could not run Stockfish at {path}: {error}") from error


def _sheet(facts: GameFacts, number: int, settings: Settings, tools: Tools) -> str:
    move = next((m for m in facts.moves if m.move_number == number), None)
    if move is None:
        raise CommandError(f"You made no move {number} in this game.")
    path = str(find_stockfish(settings.stockfish, tools.root) or tools.install(tools.root))
    try:
        with tools.engine_factory(path) as engine:
            settled = engine.settles_at(chess.Board(move.fen), move.best_uci)
    except (OSError, chess.engine.EngineError) as error:
        raise CommandError(f"Could not run Stockfish at {path}: {error}") from error
    return render_sheet(move, settled)


def _parse_link(link: str, settings: Settings) -> tuple[str, str, str | None]:
    """Return the site and number of the game, and "live" or "daily" if the link says which.

    A link says itself which site it is from; a number is from the site in the settings.
    """
    text = link.strip()
    address = ADDRESS.fullmatch(text)
    if address and address[1].lower() == "lichess.org":
        number = LICHESS_GAME.fullmatch(address[2])
        if number and number[1].lower() not in LICHESS_PAGES:
            return "lichess", number[1], None
    elif address:
        path = address[2].lower()
        number = re.search(r"(?:/(?:game|live|daily)/|[#?&]g=)(\d+)(?![^/?#&])", path)
        if number:
            kind = re.search(r"/(live|daily)\b", path)
            return "chess.com", number[1], kind and kind[1]
    elif (
        re.fullmatch(r"\d+" if settings.site == "chess.com" else r"[A-Za-z0-9]{8}", text)
        and text.lower() not in LICHESS_PAGES
    ):
        return settings.site, text, None
    number = "number" if settings.site == "chess.com" else "ID"
    raise CommandError(f"{link} is not a {settings.site_name} game link or {number}.")


def _find_game(store: Store, settings: Settings, number: str | None, kind: str | None) -> Game | None:
    """Return the stored game with this number and, if given, of this kind; without a number, the latest one."""
    games = store.games(settings.username, since=0, site=settings.site)
    if number is None:
        return games[-1] if games else None
    for game in games:
        _, game_kind, game_number = game.id.rsplit("/", 2)
        if game_number == number and kind in (None, game_kind):
            return game
    return None


def _facts(
    games: list[Game],
    store: Store,
    settings: Settings,
    tools: Tools,
    announcement: str,
    first_look: FirstLook | None = None,
) -> tuple[list[GameFacts], dict[str, str]]:
    """Analyse what is new, after saying so with `announcement`. Return the facts, and the games that failed with the reasons."""
    if not games:
        return [], {}
    path = find_stockfish(settings.stockfish, tools.root)
    if path is None:
        _say("No Stockfish found. Downloading it (about 80 MB) to the engines folder...")
        path = tools.install(tools.root)

    def derived(key: str) -> list[GameFacts]:
        # Games that failed, or were too short to analyse, have no evaluations.
        return [derive(game, evals) for game in games if (evals := store.evals(game.id, key))]

    def progress(done: int, total: int, key: str) -> None:
        _progress(done, total)
        if first_look and done == FIRST_LOOK and total >= 2 * FIRST_LOOK:
            first_look(derived(key), total - done)

    failed, key = _analyse(games, store, str(path), settings.workers, tools.engine_factory, announcement, progress)
    return derived(key), failed


def _download(store: Store, settings: Settings, since: datetime, tools: Tools) -> NetworkError | None:
    """Store the games since then that are not stored yet. Return the error that stopped it, if any."""
    _say(f"Downloading games from {settings.site_name}...")
    unreadable = set()
    try:
        if settings.site == "lichess":
            lichess.download(
                store, settings.username, since, tools.lichess_opener, _wait_for_lichess, unreadable.add
            )
        else:
            _download_months(store, settings.username, since, tools, unreadable.add)
    except UnknownPlayer as error:
        if not store.games(settings.username, since=0, site=settings.site):
            raise CommandError(f"No {settings.site_name} player named {settings.username}") from error
        # The account was closed or renamed, but its games are still here.
        return NetworkError(f"{settings.site_name} no longer has a player named {settings.username}")
    except NetworkError as error:
        return error
    finally:
        if unreadable:
            _say(f"Left out {count_games(len(unreadable))} with data that could not be read, such as {min(unreadable)}")
    return None


def _wait_for_lichess(seconds: int) -> None:
    _say(f"Lichess is busy. Trying again in {seconds} seconds...")
    sleep(seconds)


def _download_months(
    store: Store, username: str, since: datetime, tools: Tools, unreadable: Callable[[str], None]
) -> None:
    """Store the games of each month that may have new ones on Chess.com.

    Call `unreadable` with the link of each game that is left out because its record makes no sense.
    """
    # Chess.com's monthly archives run on UTC.
    now = tools.now.astimezone(timezone.utc)
    for year, month in months_between(since.astimezone(timezone.utc), now):
        if store.is_final(username, year, month):
            continue
        records = tools.fetch(username, year, month)
        games, complete = [], True
        for record in records:
            try:
                game = parse_game(record, username)
            except UNREADABLE:
                complete = False  # so ask for this month again next time
                link = record.get("url") if isinstance(record, dict) else None
                unreadable(str(link or "a game without a link"))
                continue
            if game:
                games.append(game)
        next_month = datetime(year + month // 12, month % 12 + 1, 1, tzinfo=timezone.utc)
        final = complete and now >= next_month + timedelta(days=1)
        store.save_month(username, year, month, games, final)


def _analyse(games, store: Store, path: str, workers: int, engine_factory, announcement: str, progress) -> tuple[dict[str, str], str]:
    """Evaluate what is new, the newest first. Return the failed games with reasons, and the key the evaluations are stored under."""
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
        failed = analyse_games(
            games[::-1], store, path, workers, lambda done, total: progress(done, total, settings_key(names[0])), start_engine
        )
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
