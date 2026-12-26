import chess

import drill
import lesson
import repertoire
from tests.test_drill import _report


def _cards():
    return drill.build_cards(_report())


def test_openings_carry_card_keys_and_an_idea():
    ops = lesson.openings(_report())
    keys = {c.opening for c in _cards()}
    assert [o.colour for o in ops] == ["white", "black"]
    assert {o.key for o in ops} == keys
    englund, caro = ops
    assert englund.has_fix and "c4" in englund.idea and "dxe5" in englund.idea
    assert not caro.has_fix and "sound" in caro.idea


def test_idea_for_inconsistent_and_plan_only():
    plan = repertoire.Fix("plan", ["e4", "c6", "d4"], "", 10, 0.2, "", 0.0, "", 0.0)
    sit = repertoire.Situation("black", ["e4"], "Caro-Kann", 50, 0.4, 0.5, -1, 0.3, "watch", [], [plan], [])
    assert "score drops" in lesson.idea(sit)
    inc = repertoire.Fix("inconsistent", ["e4"], "", 10, 0.5, "c6", 0.4, "c6", 0.0)
    sit.fixes = [inc]
    assert "Settle on 1...c6" in lesson.idea(sit)


def test_lesson_steps_fix_first_then_line_order_and_size():
    cards = _cards()
    key = next(c.opening for c in cards if c.colour == "white")
    st = lesson.steps(key, cards, {}, 100)
    assert 0 < len(st) <= lesson.LESSON_SIZE
    assert st[0].kind == "fix"
    assert [len(c.path) for c in st[1:]] == sorted(len(c.path) for c in st[1:])
    assert all(c.opening == key for c in st)


def test_lesson_steps_due_first_then_new_then_weakest():
    cards = _cards()
    key = next(c.opening for c in cards if c.colour == "black")
    pool = [c for c in cards if c.opening == key]
    state = {pool[-1].id: (0, 99)}                 # due again today
    st = lesson.steps(key, cards, state, 100)
    assert st[0].id == pool[-1].id
    learned = {c.id: (3, 100) for c in pool}       # everything learned: still a lesson (practice)
    assert len(lesson.steps(key, cards, learned, 100)) == min(len(pool), lesson.LESSON_SIZE)


def test_continuation_follows_recommended_line():
    cards = _cards()
    ops = {o.key: o for o in lesson.openings(_report())}
    fix = next(c for c in cards if c.kind == "fix")
    moves = lesson.continuation(fix, ops[fix.opening].line)
    assert moves == ["Nc6", "Nf3", "Qe7"]
    assert lesson.continuation_text(fix, moves) == "2...Nc6 3.Nf3 Qe7"
    off = drill.Card("x", "white", fix.opening, ["e4"], chess.Board().fen(), "e4", "", "line", "", 0, reply="e5")
    assert lesson.continuation(off, ops[fix.opening].line) == ["e5"]


def test_progress_counts_boxes_up_to_learned():
    cards = _cards()
    key = cards[0].opening
    pool = [c for c in cards if c.opening == key]
    assert lesson.progress(key, cards, {}) == 0.0
    assert lesson.progress(key, cards, {c.id: (5, 1) for c in pool}) == 1.0
    half = lesson.progress(key, cards, {pool[0].id: (3, 1)})
    assert 0 < half < 1
    assert lesson.progress("nope", cards, {}) == 0.0


def test_today_reviews_then_next_lesson_with_fix_first():
    cards = _cards()
    reviews, key, new = lesson.today(cards, {}, 100)
    assert reviews == [] and key is not None
    assert new and new[0].kind == "fix" and len(new) <= drill.DAILY_NEW
    started = {c.id: (0, 99) for c in new}          # yesterday's lesson, all missed: due today
    reviews, key2, new2 = lesson.today(cards, started, 100)
    assert {c.id for c in reviews} == set(started)
    assert all(c.id not in started for c in new2)
    _, key3, new3 = lesson.today(cards, started, 100, lesson_done=True)
    assert key3 is None and new3 == []
    everything = {c.id: (3, 100) for c in cards}
    assert lesson.today(cards, everything, 100) == ([], None, [])


def test_next_lesson_finishes_a_started_opening_first():
    cards = _cards()
    black = next(c for c in cards if c.colour == "black")
    assert lesson.next_lesson(cards, {}) != black.opening          # the fix (White) is worth more at the start
    assert lesson.next_lesson(cards, {black.id: (1, 100)}) == black.opening


def test_idea_mentions_a_replaced_habit():
    rep = _report()
    sit = rep["black"][0]
    board = chess.Board()
    for san in ["e4", "c6", "d4", "d5"]:
        board.push_san(san)
    sit.replaced = {board.fen(): ("Nf6", 0.9)}
    text = lesson.idea(sit)
    assert "you usually play Nf6" in text and "3.e5" in text and "0.9 pawns" in text
