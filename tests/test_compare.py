import random

from gambit_ai.compare import games_needed, moved, rate

ONE, NONE = (1, 10), (0, 10)  # games of ten moves, with one mistake and with none


def test_the_rate_weighs_games_by_their_moves():
    assert rate([(1, 10), (2, 50)]) == 0.05
    assert rate([]) is None and rate([(0, 0)]) is None


def test_a_large_change_is_told_from_luck():
    assert moved([ONE] * 40, [NONE] * 40, 0.005) == -1
    assert moved([NONE] * 40, [ONE] * 40, 0.005) == 1
    assert moved([ONE] * 200, [NONE] * 20, 0.005) == -1
    assert moved([NONE] * 20, [ONE] * 200, 0.005) == 1


def test_no_change_and_a_small_change_are_not_claimed():
    assert moved([ONE, NONE] * 20, [NONE, ONE] * 20, 0.005) == 0
    assert moved([ONE, NONE] * 20, [ONE, NONE, NONE] * 13, 0.005) == 0


def test_many_mistakes_in_one_game_are_no_change():
    assert moved([(30, 40)] + [(0, 40)] * 39, [(0, 40)] * 40, 0.005) == 0


def test_the_limit_is_the_share_of_shuffles_that_change_as_much():
    # Only 1 of the 252 ways to split ten games gives this result.
    assert moved([ONE] * 5, [NONE] * 5, 0.006) == -1
    assert moved([ONE] * 5, [NONE] * 5, 0.0025) == 0


def test_only_shuffles_in_the_same_direction_count():
    # One rare game: every split puts it on one of two sides, so half of them match.
    assert moved([ONE] + [NONE] * 9, [NONE] * 10, 0.6) == -1
    assert moved([ONE] + [NONE] * 9, [NONE] * 10, 0.4) == 0


def test_the_same_games_give_the_same_answer_in_any_order():
    before = [(3, 10), (2, 10), (1, 10), (1, 20), (2, 30), (1, 40)]
    since = [(0, 10), (1, 10), (0, 20), (0, 30), (1, 40), (0, 50)]
    answers = set()
    for seed in range(20):
        random.Random(seed).shuffle(before)
        random.Random(seed).shuffle(since)
        answers.add(moved(before, since, 0.02))  # close to the limit
    assert len(answers) == 1


def test_a_shuffle_that_changes_as_much_counts_despite_rounding():
    before = [(0.2, 3), (0.2, 1), (0.2, 3), (0.7, 3)]
    assert moved(before, [(0.7, 3), (0.7, 3), (0.1, 1), (0.7, 3)], 0.1) == 0


def test_nothing_to_compare_is_no_change():
    for before, since in (([], [ONE]), ([ONE], []), ([(0, 0)], [ONE]), ([ONE] * 9, [(0, 0)] * 9)):
        assert moved(before, since, 0.5) == 0
    # Most shuffles leave one side with nothing to count.
    assert moved([ONE] + [(0, 0)] * 9, [NONE] + [(0, 0)] * 9, 0.1) == 0


def test_the_games_needed_to_see_a_drop_by_half():
    often = games_needed([(1, 30), (0, 30)] * 100, 0.005)
    assert often % 10 == 0 and 60 <= often <= 150
    assert games_needed([(1, 30), (0, 30)] * 100, 0.0025) > often  # a stricter limit
    assert games_needed([(1, 30), (0, 30)] * 40, 0.005) > often  # less to compare with
    assert games_needed([(1, 30)] + [(0, 30)] * 3, 0.005) is None
    assert games_needed([(5, 30)] + [(0, 30)] * 9, 0.005) is None  # few games hold all the cases


def test_games_without_a_case_or_without_moves_need_no_number():
    assert games_needed([], 0.005) is None
    assert games_needed([(0, 30)] * 50, 0.005) is None
    assert games_needed([(0, 0)] * 50, 0.005) is None
