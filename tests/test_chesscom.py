import io
from datetime import datetime
from urllib.error import HTTPError, URLError

import pytest

from gambit_ai.chesscom import (
    NetworkError,
    UnknownPlayer,
    fetch_month,
    months_between,
    opening_family,
    parse_game,
)


def test_username_case_does_not_matter(make_record):
    game = parse_game(make_record(), "aLiCe")
    assert game.player_is_white and game.player_rating == 1000 and game.score == 1.0


def test_player_can_be_black(make_record):
    game = parse_game(make_record(), "bob")
    assert not game.player_is_white
    assert (game.player_rating, game.opponent_rating, game.player_result) == (1010, 1000, "resigned")


def test_games_of_other_players_are_skipped(make_record):
    assert parse_game(make_record(), "carol") is None


def test_variants_are_skipped(make_record):
    assert parse_game(make_record(rules="chess960"), "alice") is None


START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
ENDGAME = "8/8/8/4k3/8/8/4P3/4K3 w - - 0 1"


@pytest.mark.parametrize("fen, normal", [(START, True), ("", True), (ENDGAME, False)])
def test_games_from_a_set_up_position_are_skipped(make_record, fen, normal):
    assert (parse_game(make_record(initial_setup=fen), "alice") is not None) is normal
    if fen:
        record = make_record(pgn=f'[SetUp "1"]\n[FEN "{fen}"]\n\n1. e4 1-0\n')
        assert (parse_game(record, "alice") is not None) is normal


def test_the_position_at_the_end_is_not_a_set_up(make_record):
    record = make_record(pgn=f'[CurrentPosition "{ENDGAME}"]\n\n1. e4 e5 1-0\n')
    assert parse_game(record, "alice")


def test_games_without_a_pgn_are_skipped(make_record):
    record = make_record()
    del record["pgn"]
    assert parse_game(record, "alice") is None


@pytest.mark.parametrize("code, score", [
    ("win", 1.0), ("resigned", 0.0), ("checkmated", 0.0), ("timeout", 0.0), ("abandoned", 0.0),
    ("agreed", 0.5), ("repetition", 0.5), ("stalemate", 0.5), ("insufficient", 0.5),
    ("50move", 0.5), ("timevsinsufficient", 0.5)])
def test_score(make_record, code, score):
    record = make_record()
    record["white"]["result"] = code
    assert parse_game(record, "alice").score == score


@pytest.mark.parametrize("slug, family", [
    ("Queens-Pawn-Opening-Zukertort-Variation-2...e6", "Queens Pawn Opening"),
    ("Indian-Game-2.Nc3", "Indian Game"),
    ("Caro-Kann-Defense", "Caro Kann Defense"),
    ("Ruy-Lopez-3...a6", "Ruy Lopez"),
    ("Undefined", "Undefined"),
    ("", "Unknown")])
def test_opening_family(slug, family):
    url = f"https://www.chess.com/openings/{slug}" if slug else ""
    assert opening_family(url) == family


def test_missing_opening_is_unknown(make_record):
    record = make_record()
    del record["eco"]
    assert parse_game(record, "alice").opening == "Unknown"


def test_months_cross_a_year():
    assert months_between(datetime(2026, 11, 20), datetime(2027, 1, 2)) == [(2026, 11), (2026, 12), (2027, 1)]


def test_request_is_identified():
    seen = []

    def opener(request, timeout):
        seen.append(request)
        return io.BytesIO(b'{"games": []}')

    assert fetch_month("Alice", 2026, 3, opener) == []
    assert seen[0].full_url == "https://api.chess.com/pub/player/alice/games/2026/03"
    assert seen[0].get_header("User-agent") == "gambit-ai/0.1"


def failing(error):
    def opener(request, timeout):
        raise error

    return opener


def http_error(code):
    return HTTPError("https://api.chess.com", code, "error", {}, io.BytesIO())


def test_http_404_raises_unknown_player():
    with pytest.raises(UnknownPlayer):
        fetch_month("nobody", 2026, 3, failing(http_error(404)))


def test_failed_response_is_closed():
    error = http_error(500)
    with pytest.raises(NetworkError):
        fetch_month("alice", 2026, 3, failing(error))
    assert error.fp.closed


@pytest.mark.parametrize("error", [URLError("no route"), TimeoutError()])
def test_other_failures_raise_network_error(error):
    with pytest.raises(NetworkError):
        fetch_month("alice", 2026, 3, failing(error))


@pytest.mark.parametrize("body", [b"<html>", b"{}", b"[]"])
def test_garbled_response_raises_network_error(body):
    with pytest.raises(NetworkError):
        fetch_month("alice", 2026, 3, lambda request, timeout: io.BytesIO(body))


def test_odd_usernames_stay_inside_the_url():
    seen = []

    def opener(request, timeout):
        seen.append(request.full_url)
        return io.BytesIO(b'{"games": []}')

    fetch_month("a/b?c", 2026, 3, opener)
    assert seen == ["https://api.chess.com/pub/player/a%2Fb%3Fc/games/2026/03"]


def busy(retry_after=None):
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return HTTPError("https://api.chess.com", 429, "Too Many Requests", headers, io.BytesIO())


def fetch_with(*answers):
    """Fetch a month with these answers in turn. Return the games, or the error, and the waits in between."""
    answers, waits = list(answers), []

    def opener(request, timeout):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)

    try:
        return fetch_month("alice", 2026, 3, opener, waits.append), waits
    except NetworkError as error:
        return error, waits


def test_a_busy_server_is_asked_again_after_a_pause():
    assert fetch_with(busy(), b'{"games": []}') == ([], [10])


def test_the_pause_is_the_one_the_server_asks_for():
    assert fetch_with(busy("25"), b'{"games": []}') == ([], [25])


@pytest.mark.parametrize("asked, pause", [("3600", 60), ("-5", 10), ("Wed, 21 Oct 2026 07:28:00 GMT", 10)])
def test_an_odd_or_long_pause_is_limited(asked, pause):
    assert fetch_with(busy(asked), b'{"games": []}')[1] == [pause]


def test_a_server_that_stays_busy_is_a_network_error():
    first = busy()
    error, waits = fetch_with(first, busy(), busy())
    assert "too many requests" in str(error)
    assert waits == [10, 30]
    assert first.fp.closed


def test_other_errors_are_not_tried_again():
    error, waits = fetch_with(http_error(500), b'{"games": []}')
    assert "HTTP 500" in str(error) and waits == []
