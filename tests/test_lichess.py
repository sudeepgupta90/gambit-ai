import io
from datetime import datetime, timedelta, timezone
from http.client import HTTPResponse
from urllib.error import HTTPError, URLError

import pytest

from gambit_ai.analysis import ply_count
from gambit_ai.chesscom import NetworkError, UnknownPlayer
from gambit_ai.facts import derive
from gambit_ai.lichess import BATCH, download, parse_game
from gambit_ai.store import PositionEval, Store

NOW = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
AI = {"aiLevel": 3}


def ms(when):
    return int(when.timestamp() * 1000)


def ago(**period):
    return NOW - timedelta(**period)


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "gambit.db") as store:
        yield store


@pytest.fixture
def game_at(make_lichess_record):
    """A game that started then, and ended ten minutes later unless it is still being played."""

    def game_at(name, started, **overrides):
        times = {"createdAt": ms(started), "lastMoveAt": ms(started + timedelta(minutes=10))}
        return make_lichess_record(id=name, **times | overrides)

    return game_at


def unfinished(record):
    return {k: v for k, v in record.items() if k != "winner"} | {"status": "started"}


def fetch(store, server, days=30, now=NOW, waits=None):
    download(store, "Alice", now - timedelta(days=days), server, (waits if waits is not None else []).append)


def stored(store):
    return [game.id.rsplit("/", 1)[1] for game in store.games("alice", 0, site="lichess")]


def test_a_game_has_the_same_facts_as_one_from_chess_com(make_lichess_record):
    game = parse_game(make_lichess_record(), "aLiCe")

    assert game.id == "https://lichess.org/abcd1234"
    assert (game.end_time, game.time_class, game.time_control) == (1798600000, "blitz", "180+2")
    assert game.player_is_white and (game.player_rating, game.opponent_rating) == (1000, 1010)
    assert game.player_result == "win" and game.score == 1
    assert ply_count(game) == 12


def test_the_player_can_be_black(make_lichess_record):
    game = parse_game(make_lichess_record(), "bob")
    assert not game.player_is_white
    assert (game.player_rating, game.opponent_rating, game.player_result) == (1010, 1000, "resigned")


def test_unrated_games_count(make_lichess_record):
    assert parse_game(make_lichess_record(rated=False), "alice")


@pytest.mark.parametrize("speed, time_class", [
    ("ultraBullet", "bullet"), ("bullet", "bullet"), ("blitz", "blitz"), ("rapid", "rapid"), ("classical", "rapid"),
    ("correspondence", "daily")])
def test_time_classes(make_lichess_record, speed, time_class):
    assert parse_game(make_lichess_record(speed=speed), "alice").time_class == time_class


@pytest.mark.parametrize("status, result", [
    ("resign", "resigned"), ("mate", "checkmated"), ("outoftime", "timeout"), ("timeout", "abandoned"), ("cheat", "cheat")])
def test_lost_games(make_lichess_record, status, result):
    game = parse_game(make_lichess_record(status=status, winner="black"), "alice")
    assert (game.player_result, game.score) == (result, 0)


@pytest.mark.parametrize("status", ["draw", "stalemate", "outoftime", "insufficientMaterialClaim", "timeout"])
def test_drawn_games(make_lichess_record, status):
    record = make_lichess_record(status=status)
    del record["winner"]
    assert parse_game(record, "alice").score == 0.5


@pytest.mark.parametrize("overrides", [
    {"variant": "chess960"}, {"variant": "fromPosition"}, {"initialFen": "8/8/8/8/8/8/8/8 w - - 0 1"}, {"moves": ""},
    {"status": "started"}, {"status": "created"}, {"status": "aborted"}, {"status": "unknownFinish", "winner": None},
])
def test_games_left_out(make_lichess_record, overrides):
    assert parse_game(make_lichess_record(**overrides), "alice") is None


@pytest.mark.parametrize("opponent", [AI, AI | {"rating": 1500}, {}])
def test_games_against_the_computer_or_without_a_rating_are_left_out(make_lichess_record, opponent):
    record = make_lichess_record()
    record["players"]["black"] = opponent
    assert parse_game(record, "alice") is None


def test_games_of_other_players_are_left_out(make_lichess_record):
    assert parse_game(make_lichess_record(), "carol") is None


def facts_of(record):
    game = parse_game(record, "alice")
    evals = [PositionEval(ply, 12, 0, "a2a3" if ply % 2 == 0 else "a7a6") for ply in range(5)]
    return derive(game, evals)


def test_clock_times(make_lichess_record):
    # Hundredths of a second after each move; Lichess starts the clock at the second move.
    clocks = [18003, 18003, 17900, 18150, 17900]
    facts = facts_of(make_lichess_record(moves="e4 e5 Nf3 Nc6", clocks=clocks))
    assert [m.seconds_spent for m in facts.moves] == [None, None]

    clocks = [18003, 18003, 17900, 18150, 17500, 18000, 16350]
    facts = derive(
        parse_game(make_lichess_record(moves="e4 e5 Nf3 Nc6 Bc4 Bc5", clocks=clocks), "alice"),
        [PositionEval(ply, 12, 0, "a2a3" if ply % 2 == 0 else "a7a6") for ply in range(7)],
    )
    assert [m.seconds_spent for m in facts.moves] == [None, None, 6.0]
    assert [m.seconds_spent for m in facts.opponent_moves] == [None, None, 3.5]


def test_the_clock_times_are_written_as_in_other_files(make_lichess_record):
    record = make_lichess_record(moves="e4 e5 Nf3 Nc6", clocks=[600003, 600003, 543210, 17905])
    assert parse_game(record, "alice").pgn == "1. e4 e5 2. Nf3 {[%clk 1:30:32.10]} Nc6 {[%clk 0:02:59.05]} 1-0"


@pytest.mark.parametrize("winner, result", [("white", "1-0"), ("black", "0-1"), (None, "1/2-1/2")])
def test_the_file_ends_with_the_result(make_lichess_record, winner, result):
    record = make_lichess_record(status="outoftime", winner=winner)
    assert parse_game(record, "alice").pgn.endswith(f" {result}")


@pytest.mark.parametrize("increment, times", [(2, 0), (0, 4)])
def test_a_tournament_game_with_an_increment_has_no_clock_times(make_lichess_record, increment, times):
    # A player can give up the increment there, and this answer of Lichess does not say so.
    clocks = [9003, 18003, 8900, 18100, 8800, 18200]
    record = make_lichess_record(clocks=clocks, moves="e4 e5 Nf3 Nc6 Bc4 Bc5", arenaTour={"id": "x", "name": "y"})
    record["clock"]["increment"] = increment
    assert parse_game(record, "alice").pgn.count("%clk") == times


@pytest.mark.parametrize("days", [{"daysPerTurn": 3}, {}])
def test_correspondence_games_have_no_clock(make_lichess_record, days):
    record = make_lichess_record(speed="correspondence", moves="e4 e5 Nf3 Nc6", **days)
    del record["clock"]
    assert [m.seconds_spent for m in facts_of(record).moves] == [None, None]
    assert parse_game(record, "alice").time_control == ("1/259200" if days else "1/0")


def test_the_request(store, fake_lichess):
    server = fake_lichess()
    download(store, "Al/ice", ago(days=30), server)

    [request] = server.requests
    assert request.full_url.startswith("https://lichess.org/api/games/user/al%2Fice?")
    assert request.get_header("User-agent") == "gambit-ai/0.1"
    assert request.get_header("Accept") == "application/x-ndjson"
    assert not request.has_header("Authorization")
    [query] = server.asked
    assert query["since"] == [str(ms(ago(days=30)))] and "until" not in query  # this computer's clock can be wrong
    assert query["clocks"] == ["true"] and query["ongoing"] == ["true"]
    # With a kind of game, Lichess would use its search, which leaves out unfinished games and sorts otherwise.
    assert "perfType" not in query


def test_a_very_long_period_starts_with_the_first_time_lichess_accepts(store, fake_lichess, game_at):
    server = fake_lichess(game_at("one", ago(days=1)))
    fetch(store, server, days=36500)
    assert server.asked[0]["since"] == ["1356998400070"]
    fetch(store, server, days=36500)
    assert len(server.requests) == 2  # the second time only what is new


def test_only_new_games_are_asked_for(store, fake_lichess, game_at):
    server = fake_lichess(game_at("first", ago(days=3)), game_at("second", ago(days=2)))
    fetch(store, server)
    assert stored(store) == ["first", "second"]

    server.games.append(game_at("third", ago(days=-1)))
    fetch(store, server, now=ago(days=-2))
    fetch(store, server, now=ago(days=-3))

    assert stored(store) == ["first", "second", "third"]
    assert [query["since"] for query in server.asked[1:]] == [[str(ms(ago(days=2)))], [str(ms(ago(days=-1)))]]


@pytest.mark.parametrize("error", [timedelta(days=400), timedelta(days=3), timedelta(days=-3), timedelta(days=-400)])
@pytest.mark.parametrize("wrong_run", [1, 2])
def test_a_wrong_clock_loses_no_games(store, fake_lichess, game_at, error, wrong_run):
    server = fake_lichess(game_at("before", ago(days=1)))
    for run in (1, 2):
        fetch(store, server, now=NOW + (error if run == wrong_run else timedelta()))
    server.games.append(game_at("after", NOW + timedelta(hours=1)))

    fetch(store, server, now=NOW + timedelta(days=1))

    assert stored(store) == ["before", "after"]


def test_nothing_is_remembered_before_a_game_has_arrived(store, fake_lichess, broken):
    server = fake_lichess()
    fetch(store, server)
    assert store.lichess_span("alice") is None
    server.breaks = [(0, broken)]
    with pytest.raises(NetworkError):
        fetch(store, server)
    assert store.lichess_span("alice") is None


def test_two_games_that_started_at_the_same_moment(store, fake_lichess, game_at, broken):
    server = fake_lichess(*[game_at(name, ago(days=2)) for name in ("one", "two")])
    server.breaks = [(1, broken)]
    with pytest.raises(NetworkError):
        fetch(store, server)

    fetch(store, server)

    assert sorted(stored(store)) == ["one", "two"]


def test_a_longer_period_asks_only_for_the_older_games(store, fake_lichess, game_at):
    server = fake_lichess(game_at("old", ago(days=50)), game_at("new", ago(days=3)))
    fetch(store, server)
    server.requests.clear()

    fetch(store, server, days=60)

    assert stored(store) == ["old", "new"]
    newer, older = server.asked
    assert newer["since"] == [str(ms(ago(days=3)))]
    assert (older["since"], older["until"]) == ([str(ms(ago(days=60)))], [str(ms(ago(days=30)) + 1)])


def test_a_game_that_was_unfinished_is_asked_for_by_its_id(store, fake_lichess, game_at):
    slow = game_at("slow", ago(days=20))
    server = fake_lichess(unfinished(slow), game_at("quick", ago(days=1)))
    fetch(store, server)
    assert stored(store) == ["quick"]
    server.requests.clear()

    fetch(store, server)
    assert server.asked[0] == "slow" and stored(store) == ["quick"]

    server.games[0] = slow
    fetch(store, server)
    assert stored(store) == ["slow", "quick"]
    server.requests.clear()

    fetch(store, server)
    assert "slow" not in server.asked


def test_a_new_unfinished_game_does_not_replace_an_older_one(store, fake_lichess, game_at):
    server = fake_lichess(unfinished(game_at("one", ago(days=2))))
    fetch(store, server)
    server.games.append(unfinished(game_at("two", ago(days=-1))))
    fetch(store, server, now=ago(days=-2))
    server.requests.clear()

    fetch(store, server, now=ago(days=-2))

    assert server.asked[0] == "one,two"


def test_a_game_that_was_deleted_is_no_longer_asked_for(store, fake_lichess, game_at):
    server = fake_lichess(unfinished(game_at("gone", ago(days=2))))
    fetch(store, server)
    server.games.clear()
    fetch(store, server)
    server.requests.clear()

    fetch(store, server)

    assert "gone" not in server.asked


def test_at_most_300_games_are_asked_for_by_id(store, fake_lichess, game_at):
    names = [f"g{n:03}" for n in range(301)]
    server = fake_lichess(*[unfinished(game_at(name, ago(hours=n + 1))) for n, name in enumerate(names)])
    fetch(store, server)
    fetch(store, server)
    assert len(server.asked[1].split(",")) == 300
    server.games.clear()

    fetch(store, server)  # the 300 are gone, but one was not asked for
    fetch(store, server)
    assert len(server.asked[-2].split(",")) == 1


def test_a_download_that_breaks_keeps_what_came_and_carries_on(store, fake_lichess, game_at, broken):
    server = fake_lichess(*[game_at(f"g{n}", ago(days=n)) for n in range(1, 5)])
    server.breaks = [(2, broken)]
    with pytest.raises(NetworkError, match="Lichess"):
        fetch(store, server)
    assert stored(store) == ["g2", "g1"]  # the newest come first
    server.requests.clear()

    fetch(store, server)

    assert stored(store) == ["g4", "g3", "g2", "g1"]
    assert server.asked[1]["until"] == [str(ms(ago(days=2)) + 1)]


def test_a_break_among_the_new_games_leaves_no_gap(store, fake_lichess, game_at, broken):
    server = fake_lichess(game_at("g0", ago(days=1)))
    fetch(store, server)
    server.games += [game_at(f"g{n}", NOW + timedelta(days=n)) for n in range(1, 5)]
    server.breaks = [(3, broken)]  # the newest stored game comes again
    later = NOW + timedelta(days=6)
    with pytest.raises(NetworkError):
        fetch(store, server, now=later)
    assert stored(store) == ["g0", "g1", "g2"]

    fetch(store, server, now=later)

    assert stored(store) == ["g0", "g1", "g2", "g3", "g4"]


def test_a_break_among_the_unfinished_games_forgets_none(store, fake_lichess, game_at, broken):
    games = [game_at(f"g{n}", ago(days=n)) for n in range(1, 4)]
    server = fake_lichess(*map(unfinished, games))
    fetch(store, server)
    server.games = games
    server.breaks = [(1, broken)]
    with pytest.raises(NetworkError):
        fetch(store, server)

    fetch(store, server)

    assert sorted(stored(store)) == ["g1", "g2", "g3"]


def test_an_interrupted_download_keeps_what_came(store, fake_lichess, game_at):
    server = fake_lichess(*[game_at(f"g{n}", ago(hours=n)) for n in range(1, BATCH + 9)])
    server.breaks = [(BATCH + 3, KeyboardInterrupt())]
    with pytest.raises(KeyboardInterrupt):
        fetch(store, server)
    assert len(stored(store)) == BATCH + 3

    fetch(store, server)
    assert len(stored(store)) == BATCH + 8


def test_games_are_saved_on_the_way(store, fake_lichess, game_at, monkeypatch):
    sizes = []
    save = store.save_lichess
    monkeypatch.setattr(store, "save_lichess", lambda name, games, span: (sizes.append(len(games)), save(name, games, span)))
    fetch(store, fake_lichess(*[game_at(f"g{n}", ago(hours=n)) for n in range(1, BATCH + 9)]))
    assert sizes[:2] == [BATCH, 8]


class Socket:
    def __init__(self, data):
        self.data = data

    def makefile(self, mode):
        return io.BufferedReader(io.BytesIO(self.data))


@pytest.mark.parametrize("cut", [0, 5])
def test_a_connection_that_closes_early_is_noticed(store, fake_lichess, game_at, cut):
    # As on the wire: chunks of one game each, without the empty chunk that ends a complete answer.
    line = fake_lichess(game_at("only", ago(days=1)))(
        type("Request", (), {"data": b"only", "full_url": "https://lichess.org/api/games/export/_ids"}), 1
    ).getvalue()
    chunk = f"{len(line):x}\r\n".encode() + line + b"\r\n"

    def opener(request, timeout):
        body = chunk + chunk[: len(chunk) - cut] if cut else chunk
        response = HTTPResponse(Socket(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + body))
        response.begin()
        return response

    with pytest.raises(NetworkError):
        download(store, "alice", ago(days=30), opener)
    assert stored(store) == ["only"]


def http_error(code):
    return HTTPError("https://lichess.org", code, "error", {}, io.BytesIO())


def test_an_unknown_player(store, fake_lichess):
    server = fake_lichess()
    server.errors = [error := http_error(404)]
    with pytest.raises(UnknownPlayer):
        fetch(store, server)
    assert error.fp.closed and stored(store) == []


def test_a_busy_server_is_left_alone_for_a_minute(store, fake_lichess, game_at):
    server, waits = fake_lichess(game_at("one", ago(days=1))), []
    server.errors = [http_error(429), http_error(429)]
    fetch(store, server, waits=waits)
    assert stored(store) == ["one"] and waits == [60, 120]


def test_a_server_that_stays_busy_is_a_network_error(store, fake_lichess):
    server, waits = fake_lichess(), []
    server.errors = [http_error(429) for _ in range(3)]
    with pytest.raises(NetworkError, match="Lichess says there were too many requests"):
        fetch(store, server, waits=waits)
    assert waits == [60, 120] and len(server.requests) == 3


@pytest.mark.parametrize("error, words", [
    (500, "Lichess answered with HTTP 500"), (URLError("no route"), "no route"), (TimeoutError("slow"), "slow")])
def test_other_failures_are_not_tried_again(store, fake_lichess, error, words):
    server, waits = fake_lichess(), []
    server.errors = [http_error(error) if error == 500 else error]
    with pytest.raises(NetworkError, match=words):
        fetch(store, server, waits=waits)
    assert waits == [] and len(server.requests) == 1


@pytest.mark.parametrize("body", [b"<html>\n", b"[]\n", b'{"error": "Not now"}\n', b'{"id": "abc'])
def test_a_garbled_answer_is_a_network_error(store, body):
    with pytest.raises(NetworkError):
        download(store, "alice", ago(days=30), lambda request, timeout: io.BytesIO(body))


def test_empty_lines_are_skipped(store):
    download(store, "alice", ago(days=30), lambda request, timeout: io.BytesIO(b"\n\n"))
    assert stored(store) == []


def test_every_answer_is_closed(store, fake_lichess, game_at, broken):
    server = fake_lichess(game_at("one", ago(days=1)))
    server.breaks = [(1, broken)]
    with pytest.raises(NetworkError):
        fetch(store, server)
    fetch(store, server)
    assert len(server.answers) == 3 and all(answer.closed for answer in server.answers)


def test_an_unreadable_game_is_left_out_and_asked_for_again(store, fake_lichess, game_at):
    whole = game_at("odd", ago(days=2))
    server = fake_lichess(game_at("one", ago(days=3)), {k: v for k, v in whole.items() if k != "lastMoveAt"}, game_at("two", ago(days=1)))
    left_out = []
    download(store, "alice", ago(days=30), server, unreadable=left_out.append)
    assert stored(store) == ["one", "two"]
    assert left_out == ["https://lichess.org/odd"]

    server.games[1] = whole
    fetch(store, server)
    assert stored(store) == ["one", "odd", "two"]
    assert store.lichess_span("alice").open == ()
