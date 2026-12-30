import json
import sqlite3
from dataclasses import asdict, replace

import pytest

from gambit_ai.chesscom import parse_game
from gambit_ai.store import PositionEval, Span, Store

EVALS = [PositionEval(0, 12, 30, "e2e4"), PositionEval(1, 16, -10000, "e7e5", ("e7e5", "d1h5"), -2, -150)]


@pytest.fixture
def game(make_record):
    return parse_game(make_record(), "alice")


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "gambit.db") as store:
        yield store


def test_saving_a_month_twice_keeps_one_copy(store, game):
    store.save_month("alice", 2026, 12, [game], final=False)
    store.save_month("alice", 2026, 12, [game], final=False)

    assert store.games("alice", 0) == [game]


def test_games_filters_by_time_and_class(store, game):
    old = replace(game, id="old", end_time=99, time_class="blitz")
    edge = replace(game, id="edge", end_time=100, time_class="blitz")
    rapid = replace(game, id="rapid", end_time=101, time_class="rapid")
    store.save_month("alice", 2026, 12, [rapid, edge, old], final=False)

    assert store.games("alice", 100) == [edge, rapid]
    assert store.games("alice", 100, "blitz") == [edge]


def test_usernames_ignore_case(store, game):
    store.save_month("Alice", 2026, 11, [game], final=True)

    assert store.games("alice", 0) == [game]
    assert store.is_final("alice", 2026, 11)
    assert store.is_final("ALICE", 2026, 11)


def test_only_months_saved_as_final_are_final(store, game):
    store.save_month("alice", 2026, 12, [game], final=False)

    assert not store.is_final("alice", 2026, 12)
    assert not store.is_final("alice", 2026, 11)


def test_both_players_keep_their_own_view_of_a_game(store, make_record):
    alice = parse_game(make_record(), "alice")
    bob = parse_game(make_record(), "bob")
    store.save_month("alice", 2026, 12, [alice], final=False)
    store.save_month("bob", 2026, 12, [bob], final=False)

    assert store.games("alice", 0) == [alice]
    assert store.games("bob", 0) == [bob]


def test_evals_round_trip(store):
    store.save_evals("g1", "sf19 12/16", EVALS)

    assert store.evals("g1", "sf19 12/16") == EVALS


def test_other_settings_are_not_reused(store):
    store.save_evals("g1", "sf19 12/16", EVALS)

    assert store.evals("g1", "sf20 12/16") is None


def test_saving_evals_replaces_the_old_ones(store):
    store.save_evals("g1", "sf19 12/16", EVALS)
    store.save_evals("g1", "sf20 12/16", EVALS[:1])

    assert store.evals("g1", "sf19 12/16") is None
    assert store.evals("g1", "sf20 12/16") == EVALS[:1]


def test_failed_save_keeps_the_old_evals(store):
    store.save_evals("g1", "sf19 12/16", EVALS)

    with pytest.raises(sqlite3.IntegrityError):
        store.save_evals("g1", "sf19 12/16", [EVALS[0], EVALS[0]])

    assert store.evals("g1", "sf19 12/16") == EVALS


def test_data_survives_reopening(tmp_path, game):
    path = tmp_path / "data" / "gambit.db"
    with Store(path) as store:
        store.save_month("alice", 2026, 11, [game], final=True)
        store.save_evals(game.id, "sf19 12/16", EVALS)

    with Store(str(path)) as store:
        assert store.games("alice", 0) == [game]
        assert store.is_final("alice", 2026, 11)
        assert store.evals(game.id, "sf19 12/16") == EVALS


def test_a_database_from_version_0_1_keeps_its_games_and_drops_old_evals(tmp_path, game):
    path = tmp_path / "gambit.db"
    with Store(path) as store:
        store.save_month("alice", 2026, 11, [game], final=True)
    old = sqlite3.connect(path)  # as 0.1 left it: no version, and evaluations without lines
    old.executescript("""
        DROP TABLE evals;
        CREATE TABLE evals (game_id TEXT, settings TEXT, ply INTEGER, depth INTEGER, cp INTEGER, best TEXT,
                            PRIMARY KEY (game_id, ply));
        INSERT INTO evals VALUES ('g1', 'sf19 12/16', 0, 12, 30, 'e2e4');
        PRAGMA user_version = 0;
    """)
    old.close()

    with Store(path) as store:
        assert store.games("alice", 0) == [game]
        assert store.evals("g1", "sf19 12/16") is None
        store.save_evals("g1", "sf19 12/16", EVALS)
    with Store(path) as store:
        assert store.evals("g1", "sf19 12/16") == EVALS


def test_a_database_from_a_newer_version_is_refused(tmp_path):
    path = tmp_path / "gambit.db"
    Store(path).db.close()
    newer = sqlite3.connect(path)
    newer.execute("PRAGMA user_version = 99")
    newer.close()

    with pytest.raises(sqlite3.DatabaseError, match="newer version of gambit"):
        Store(path)


VERSION_2 = """
    CREATE TABLE games (
        username TEXT COLLATE NOCASE, id TEXT, end_time INTEGER, time_class TEXT, data TEXT,
        PRIMARY KEY (username, id)
    );
    CREATE TABLE final_months (
        username TEXT COLLATE NOCASE, year INTEGER, month INTEGER,
        PRIMARY KEY (username, year, month)
    );
    CREATE TABLE evals (
        game_id TEXT, settings TEXT, ply INTEGER, depth INTEGER, cp INTEGER, best TEXT, line TEXT, mate INTEGER,
        second INTEGER,
        PRIMARY KEY (game_id, ply)
    );
    PRAGMA user_version = 2;
"""


def test_a_database_from_before_lichess_keeps_everything(tmp_path, game):
    path = tmp_path / "gambit.db"
    old = sqlite3.connect(path)
    old.executescript(VERSION_2)
    old.execute("INSERT INTO games VALUES ('alice', ?, ?, 'rapid', ?)", (game.id, game.end_time, json.dumps(asdict(game))))
    old.execute("INSERT INTO final_months VALUES ('alice', 2026, 11)")
    old.execute("INSERT INTO evals VALUES (?, 'sf19 12/16', 0, 12, 30, 'e2e4', 'e2e4 e7e5', NULL, 20)", (game.id,))
    old.commit()
    old.close()

    for _ in range(2):
        with Store(path) as store:
            assert store.games("alice", 0) == [game]
            assert store.games("alice", 0, site="lichess") == []
            assert store.is_final("alice", 2026, 11)
            assert store.evals(game.id, "sf19 12/16") == [PositionEval(0, 12, 30, "e2e4", ("e2e4", "e7e5"), None, 20)]


def test_an_upgrade_that_was_cut_short_is_finished(tmp_path, game):
    path = tmp_path / "gambit.db"
    with Store(path) as store:
        store.save_month("alice", 2026, 11, [game], final=True)
        store.db.execute("PRAGMA user_version = 2")  # the new column is there, but not yet the version

    with Store(path) as store:
        assert store.games("alice", 0) == [game]


def test_the_sites_do_not_mix(store, game):
    other = replace(game, id="https://lichess.org/abcd1234")
    store.save_month("alice", 2026, 12, [game], final=False)
    store.save_lichess("alice", [other], Span(1, 2))

    assert store.games("alice", 0) == [game]
    assert store.games("ALICE", 0, site="lichess") == [other]


def test_the_span_of_lichess_games_is_remembered(store):
    assert store.lichess_span("alice") is None
    store.save_lichess("Alice", [], Span(1, 2, ("a", "b")))
    store.save_lichess("Alice", [], Span(1, 3, ("a", "b")))
    assert store.lichess_span("alice") == Span(1, 3, ("a", "b"))
    store.save_lichess("Alice", [], Span(1, 3))
    assert store.lichess_span("alice") == Span(1, 3, ())
