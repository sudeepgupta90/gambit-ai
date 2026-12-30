from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest
from test_report import fact, facts

from gambit_ai.focus import Change, Chosen, Focus
from gambit_ai.progress import first_day, recent_focuses, render_progress
from gambit_ai.tactics import Cause

NOW = datetime(2026, 12, 31, 12).astimezone()
TODAY = NOW.date()
FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
CHANGE = Change(FEN, "a4", "Nf3", "1. e4 e5")
TACTIC, WINS = Focus("mistake", "allowed_tactic"), Focus("wins")


def played(days_ago, *causes, theirs=(), moves=10, number=0, **overrides):
    """A game with one mistake for each of these causes among this many moves."""
    def side(keys):
        return [fact(loss=20.0, cause=Cause(key)) for key in keys] + [fact()] * (moves - len(keys))

    end_time = int((NOW - timedelta(days=days_ago)).timestamp())
    return facts(*side(causes), opponent=side(theirs), number=number, end_time=end_time, **overrides)


def spread(count, first, last, *causes, every=1, **overrides):
    """Games from `first` to `last` days ago, one in `every` with these causes."""
    step = (first - last) / count
    return [played(first - step * n, *(causes if n % every == 0 else ()), number=n, **overrides) for n in range(count)]


def chosen(focus, days_ago):
    return Chosen(focus, TODAY - timedelta(days=days_ago))


def shown(games, *history, days=180, notices=(), time_class="all", now=NOW):
    return render_progress(games, history, days, list(notices), "Alice", time_class, now)


def worked_on(text):
    return text.split("## What you worked on")[1].split("\n## ")[0]


def compared(text):
    return text.split("## The last ")[1]


def row(text, name):
    [line] = [line for line in text.splitlines() if line.startswith(f"| {name}")]
    return [cell.strip() for cell in line.strip("|").split("|")]


HALVES = spread(100, 179, 91, "allowed_tactic") + spread(100, 89, 1)  # one in every game, then none
STEADY = spread(100, 179, 91, "allowed_tactic") + spread(100, 89, 1, "allowed_tactic")


def test_a_clear_drop_is_called_shrinking_with_its_caution():
    text = worked_on(shown(HALVES, chosen(TACTIC, 90)))
    assert "### See what your opponent threatens before you move." in text
    assert "Your latest focus, first chosen on 2 Oct 2026." in text
    assert "**Shrinking.**" in text and "chosen when the number was high" in text


def test_a_clear_rise_is_called_growing():
    games = spread(100, 179, 91, "allowed_tactic", every=2) + spread(100, 89, 1, *["allowed_tactic"] * 2)
    text = worked_on(shown(games, chosen(TACTIC, 90)))
    assert "**Growing.**" in text and "number was high" not in text


def test_a_change_that_luck_explains_is_not_a_failure():
    text = worked_on(shown(STEADY, chosen(TACTIC, 90)))
    assert "**No clear change yet.**" in text and "does not mean that your practice did not work" in text


def test_the_numbers_come_with_the_games_and_the_opponents():
    games = spread(3, 100, 91, "allowed_tactic", theirs=["allowed_tactic"] * 2) + spread(2, 80, 1, moves=20)
    text = worked_on(shown(games, chosen(TACTIC, 90)))
    assert row(text, "The 180 days before") == ["The 180 days before", "3", "10.00", "20.00"]
    assert row(text, "Since then") == ["Since then", "2", "0.00", "0.00"]


def test_before_is_the_180_days_before_the_first_day():
    day = [(91, 1), (90, 0), (270, 1), (271, 0)]  # days ago, and whether it counts as before
    for days_ago, before in day:
        text = worked_on(shown([played(days_ago)], chosen(TACTIC, 90)))
        assert row(text, "The 180 days before")[1] == str(before)
        assert row(text, "Since then")[1] == str(int(days_ago == 90))


def test_too_few_games_say_how_many_and_how_long():
    games = spread(100, 180, 31, "allowed_tactic", every=2) + spread(20, 30, 1)
    text = worked_on(shown(games, chosen(TACTIC, 30)))
    assert "**Too early to tell.**" in text and "Shrinking" not in text
    assert "A drop by half needs about 80 games to show, and you have played 20 since then." in text
    assert "At your pace, that is about 13 more weeks." in text  # 120 games in 180 days


def test_the_wait_is_never_a_false_precision():
    games = spread(100, 180, 8, "allowed_tactic", every=2)
    later = NOW + timedelta(days=150)  # when only a few of these games are recent
    assert "At your pace, that is more than a year." in worked_on(shown(games, chosen(TACTIC, 0), now=later))
    text = worked_on(shown(games, chosen(TACTIC, 0)))
    assert "you have played 0 since then" in text
    assert row(text, "Since then") == ["Since then", "0", "–", "–"]


def test_the_wait_ends_with_the_last_game_needed():
    before = spread(100, 179, 91, "allowed_tactic", every=2)
    text = worked_on(shown([*before, *spread(79, 89, 1)], chosen(TACTIC, 90)))
    assert "about 80 games to show, and you have played 79 since then. At your pace, that is about 1 more week." in text
    assert "**Shrinking.**" in worked_on(shown([*before, *spread(80, 89, 1)], chosen(TACTIC, 90)))


def test_the_pace_of_a_player_who_has_just_begun_or_stopped():
    text = worked_on(shown(spread(20, 1.5, 0.6, "allowed_tactic", every=2) * 4, chosen(TACTIC, 0)))
    assert "about 2 more weeks" in text  # 80 games in two days do not make 280 a week
    text = worked_on(shown(spread(100, 279, 191, "allowed_tactic", every=2), chosen(TACTIC, 185)))
    assert "you have played 0 since then." in text and "pace" not in text


def test_a_rare_mistake_cannot_be_judged():
    text = worked_on(shown(spread(100, 179, 91, "allowed_tactic", every=25), chosen(TACTIC, 90)))
    assert "**This cannot be judged.**" in text and "week" not in text


def chance(found, kind="fork"):
    return fact(chance=kind, loss=0.0 if found else 20.0, cause=None if found else Cause("missed_tactic"))


def with_chances(games, *found):
    """Add these chances to each game, each as another best move so that they stay apart."""
    extra = [replace(chance(hit), best_uci=f"a1a{n}") for n, hit in enumerate(found, start=2)]
    return [replace(game, moves=game.moves + extra) for game in games]


MISSED = Focus("mistake", "missed_tactic")


def test_missed_chances_also_show_the_share_found():
    games = with_chances(HALVES[:100], False, True, False) + with_chances(HALVES[100:], True, True, False)
    text = worked_on(shown(games, chosen(MISSED, 90)))
    assert row(text, "The 180 days before")[4:] == ["100 of 300 (33%)", "0 of 0"]
    assert row(text, "Since then")[4:] == ["200 of 300 (67%)", "0 of 0"]
    assert "**Shrinking.**" in text


def test_fewer_misses_from_fewer_chances_are_no_progress():
    games = with_chances(HALVES[:100], False, False, True, True) + with_chances(HALVES[100:], False, True)
    text = worked_on(shown(games, chosen(MISSED, 90)))
    assert "**No clear change yet.**" in text and "Shrinking" not in text
    assert "you may just have had fewer chances" in text
    assert row(compared(shown(games)), "Missed a tactic")[-1] == "no clear change yet"


def test_more_misses_from_more_chances_are_no_setback():
    games = with_chances(HALVES[:100], False, True) + with_chances(HALVES[100:], False, False, True, True)
    text = worked_on(shown(games, chosen(MISSED, 90)))
    assert "**No clear change yet.**" in text and "you may just have had more chances" in text


def test_a_share_of_few_chances_proves_nothing():
    games = with_chances(HALVES[:100], False, False) + with_chances(HALVES[100:119], True) + HALVES[119:]
    text = worked_on(shown(games, chosen(MISSED, 90)))
    assert "**No clear change yet.**" in text and "too few clear chances" in text


def test_wins_given_away_count_only_winning_positions():
    def won(days_ago, result, number):
        game = played(days_ago, number=number, player_result=result)
        return replace(game, moves=[replace(move, win_before=90.0) for move in game.moves])

    before = [won(170 - n / 2, "resigned" if n % 4 else "win", n) for n in range(100)]
    since = [won(80 - n / 2, "win" if n % 4 else "resigned", n) for n in range(100)]
    text = worked_on(shown(before + since + spread(7, 60, 50), chosen(WINS, 90)))
    assert "### Turn winning positions into wins." in text
    assert row(text, "The 180 days before") == ["The 180 days before", "100", "75 of 100 (75%)", "0 of 0"]
    assert row(text, "Since then") == ["Since then", "107", "25 of 100 (25%)", "0 of 0"]
    assert "**Shrinking.**" in text


def test_a_draw_does_not_count_as_won_for_either_side():
    drawn = played(100, player_result="agreed")
    winning = [replace(move, win_before=90.0) for move in drawn.moves]
    lost = played(100, player_result="resigned")
    games = [replace(drawn, moves=winning, opponent_moves=winning), replace(lost, opponent_moves=winning)]
    assert row(worked_on(shown(games, chosen(WINS, 90))), "The 180 days before")[2:] == ["1 of 1", "1 of 2"]


def at_position(days_ago, *moves, number=1):
    game = played(days_ago, number=number)
    return replace(game, moves=game.moves + [fact(fen=FEN.replace("0 2", "3 9"), played=move) for move in moves])


def test_an_opening_move_is_counted_and_not_judged():
    games = [at_position(100, "a4"), at_position(99, "a4", "a4"), at_position(98, "Nf3"), at_position(5, "Nf3")]
    text = worked_on(shown([*games, *HALVES], chosen(Focus("opening", change=CHANGE), 90)))
    assert "### Play Nf3 instead of a4 in [the position after 1. e4 e5](https://lichess.org/editor/" in text
    assert "In the 180 days before, you reached this position in 3 games and played a4 in 2 of them." in text
    assert "Since then you reached it in 1 game and played a4 in 0." in text
    assert "**" not in text and "| " not in text


def test_an_opening_position_not_reached_since():
    text = worked_on(shown([at_position(100, "a4")], chosen(Focus("opening", change=CHANGE), 90)))
    assert "Since then you have not reached it." in text


def test_the_latest_focus_comes_first_and_two_earlier_ones_follow():
    history = [
        chosen(Focus("mistake", "missed_break"), 60), chosen(TACTIC, 50), chosen(WINS, 40), chosen(MISSED, 30),
        chosen(TACTIC, 20),
    ]
    assert recent_focuses(history) == [chosen(TACTIC, 50), chosen(MISSED, 30), chosen(WINS, 40)]
    text = worked_on(shown(HALVES, *history))
    assert text.count("### ") == 3 and text.count("Your latest focus") == 1 and text.count("An earlier focus") == 2


def test_the_same_focus_is_known_by_what_it_measures():
    # The cause behind the wins given away, and the way to reach a position, change with new games.
    history = [
        chosen(WINS, 50), chosen(Focus("opening", change=CHANGE), 40), chosen(Focus("wins", "hanging"), 30),
        chosen(Focus("opening", change=Change(FEN.replace("0 2", "4 9"), "a4", "Nf3", "1. e4 Nc6")), 20),
    ]
    assert [focus.started for focus in recent_focuses(history)] == [TODAY - timedelta(days=40), TODAY - timedelta(days=50)]
    other = Focus("opening", change=replace(CHANGE, played="h4"))
    assert len(recent_focuses([history[1], chosen(other, 20)])) == 2


def test_the_first_day_that_is_needed():
    assert first_day([], 180, TODAY) == TODAY - timedelta(days=180)
    assert first_day([chosen(TACTIC, 90)], 30, TODAY) == TODAY - timedelta(days=270)
    assert first_day([chosen(TACTIC, 0)], 365, TODAY) == TODAY - timedelta(days=365)


def test_without_a_plan_the_page_says_how_to_get_one():
    text = shown(HALVES)
    assert "`gambit plan`" in worked_on(text) and "## The last 90 days against the 90 days before" in text


def test_the_halves_are_compared():
    text = compared(shown(HALVES))
    heading = ["", "Before (100 games)", "Now (100 games)", "Opponents before", "Opponents now", "Change"]
    assert [cell.strip() for cell in text.splitlines()[4].strip("|").split("|")] == heading
    assert row(text, "Allowed a tactic") == ["Allowed a tactic", "10.00", "0.00", "0.00", "0.00", "**shrinking**"]
    assert row(text, "Left material hanging")[-1] == "cannot be judged"
    assert row(text, "Score") == ["Score", "100%", "100%", "0%", "0%", "no clear change yet"]
    assert "luck alone would hardly ever explain: accuracy (better), allowed a tactic (shrinking)." in text


def test_halves_that_differ_by_luck():
    text = compared(shown(STEADY))
    assert "No change is clear enough to call real." in text and "**" not in text


def test_score_and_accuracy_get_better_or_worse():
    worse = [played(80 - n / 2, number=n, player_result="resigned") for n in range(100)]
    worse = [replace(g, moves=[replace(m, loss=9.0) for m in g.moves]) for g in worse]
    text = compared(shown(HALVES[:100] + worse))
    assert row(text, "Score")[-1] == row(text, "Accuracy")[-1] == "**worse**"
    better = [replace(game, game=replace(game.game, end_time=game.game.end_time + 90 * 86400)) for game in HALVES[:100]]
    earlier = [replace(game, game=replace(game.game, end_time=game.game.end_time - 90 * 86400)) for game in worse]
    text = compared(shown(earlier + better))
    assert row(text, "Score")[-1] == row(text, "Accuracy")[-1] == "**better**"


def test_accuracy_leaves_out_the_moves_everyone_knows():
    game = played(100)  # the first 5 half-moves have an opening name
    game = replace(game, moves=[fact(ply=4, loss=50.0), fact()], opponent_moves=[fact(ply=3, loss=50.0), fact(loss=5.0)])
    assert row(compared(shown([game, played(5)])), "Accuracy")[1:5] == ["100.0", "100.0", "80.8", "100.0"]


def test_one_change_among_ten_must_be_clearer_than_a_change_in_the_focus():
    def games(first, last, count, won, slips):
        return [
            played(first - (first - last) * n / count, *["allowed_tactic"] * (n < slips), number=n,
                   player_result="win" if n < won else "resigned")
            for n in range(count)
        ]

    slips = games(179, 91, 100, 50, 60) + games(89, 1, 100, 50, 40)
    assert "**Shrinking.**" in worked_on(shown(slips, chosen(TACTIC, 90)))
    assert row(compared(shown(slips)), "Allowed a tactic")[-1] == "no clear change yet"
    results = games(179, 91, 60, 30, 0) + games(89, 1, 60, 45, 0)  # luck does this once in 200 to 400 times
    assert row(compared(shown(results)), "Score")[-1] == "no clear change yet"


@pytest.mark.parametrize("before, since", [(29, 60), (60, 29)])
def test_the_score_needs_thirty_games_in_both_halves(before, since):
    text = compared(shown(spread(before, 179, 91) + spread(since, 89, 1, player_result="resigned")))
    assert row(text, "Score")[-1] == row(text, "Accuracy")[-1] == "too early to tell"


def test_a_few_games_prove_nothing():
    losses = [played(80 - n, number=n, player_result="resigned") for n in range(20)]
    text = compared(shown(spread(20, 170, 100) + losses))
    assert (text.count("too early to tell |"), text.count("cannot be judged |")) == (2, 8)
    assert "With this few games, it is too early to tell." in text


def test_a_game_belongs_to_one_half():
    text = compared(shown([played(181), played(179), played(91), played(89)]))
    assert "| Before (2 games) | Now (1 game) |" in text
    assert "## The last 3.5 days against the 3.5 days before" in shown(HALVES, days=7)


def test_an_empty_half_cannot_be_compared():
    text = compared(shown([played(5)]))
    assert "|" not in text
    assert "There is 1 game in the last 90 days and there are 0 in the 90 days before, so there is nothing to compare." in text


def test_an_empty_newer_half_cannot_be_compared():
    text = compared(shown([played(100)]))
    assert "There are 0 games in the last 90 days and there is 1 in the 90 days before" in text


def test_no_games_at_all():
    text = shown([], chosen(TACTIC, 30), notices=["Chess.com did not answer."], time_class="blitz")
    assert "**Note:** Chess.com did not answer." in text
    assert "There are no blitz games from the last 180 days." in text


def test_plain_words():
    text = shown(HALVES, chosen(TACTIC, 90), chosen(WINS, 60)).lower()
    assert not [word for word in ("significan", "p-value", "permutation", "random", "sample", "none") if word in text.replace("none of", "")]


@pytest.mark.parametrize("zone", [timezone(timedelta(hours=14)), timezone(timedelta(hours=-11))])
def test_the_result_does_not_depend_on_the_zone_of_now(zone):
    assert shown(HALVES, chosen(TACTIC, 90), now=NOW.astimezone(zone)) == shown(HALVES, chosen(TACTIC, 90))


def test_a_large_change_that_is_too_early_to_call_is_not_blamed_on_luck():
    games = spread(170, 179, 91, "hanging", every=3) + spread(20, 89, 1, *["hanging"] * 2)
    text = compared(shown(games))
    assert row(text, "Left material hanging")[-1] == "too early to tell"
    assert "luck could explain" not in text


def test_a_mistake_that_is_too_rare_is_not_called_too_early():
    text = compared(shown(spread(100, 179, 91, "allowed_tactic") + spread(100, 89, 1, "allowed_tactic")))
    assert row(text, "Left material hanging")[-1] == "cannot be judged"
    assert "A longer `--days` can help." in text


def test_a_time_class_without_a_plan_is_named():
    text = shown(STEADY, time_class="rapid")
    assert "You have no focus for rapid games yet. `gambit plan --time-class rapid` gives you" in text
