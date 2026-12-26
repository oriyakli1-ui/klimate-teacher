"""The teacher's plan: openings, lessons and today's session (pure, tested).

An *opening* is one repertoire situation (three per colour, from the player's own games). A *lesson* teaches one
opening in a few positions: the fix first (the move that cost points), then the player's line in move order.
*Today's session* is the due reviews (spaced repetition, see drill.py) followed by one new lesson: the opening
with the most valuable thing still to learn.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import chess

import drill
import move_explain
import repertoire

LESSON_SIZE = 5          # positions per lesson (a lesson takes a few minutes)
CONTINUATION = 3         # plies of the line shown after each answer


@dataclass
class Opening:
    key: str             # same label as drill.Card.opening
    colour: str
    name: str
    moves: str           # e.g. "1.d4 e5"
    games: int
    score: float
    baseline: float
    share: float
    verdict: str
    idea: str            # the one-sentence lesson goal
    line: List[str]      # recommended line (SAN from the start)
    has_fix: bool
    path: List[str]      # the moves that define the opening (its first position)


def _move_no(ply: int) -> str:
    return f"{ply // 2 + 1}{'.' if ply % 2 == 0 else '...'}"


def _habit(sit: repertoire.Situation) -> str:
    """A sentence about the first unsound habit the line replaces, or ''."""
    replaced = getattr(sit, "replaced", {}) or {}
    board = chess.Board()
    for i, san in enumerate(sit.recommended):
        if board.fen() in replaced and i >= len(sit.path):
            old, loss = replaced[board.fen()]
            return (f" Also: after {repertoire.move_text(sit.recommended[:i])} you usually play {old}, which gives away "
                    f"about {loss:.1f} pawns; you will learn {_move_no(i)}{san} instead.")
        board.push_san(san)
    return ""


def idea(sit: repertoire.Situation) -> str:
    """What the lesson is about, in one to three plain sentences."""
    return _idea(sit) + _habit(sit)


def _idea(sit: repertoire.Situation) -> str:
    where = repertoire.move_text(sit.path)
    errors = [f for f in sit.fixes if f.kind == "error" and f.best_move]
    if errors:
        f = errors[0]
        cost = f" ({f.cost})" if f.cost else ""
        return (f"After {repertoire.move_text(f.path)} you usually play {_move_no(len(f.path))}{f.your_move}, and it "
                f"costs you{cost}. Learn {f.best_move} instead; the rest of your moves stay.")
    settle = [f for f in sit.fixes if f.kind == "inconsistent" and f.best_move]
    if settle:
        f = settle[0]
        return (f"After {repertoire.move_text(f.path)} you switch between several moves. Settle on "
                f"{_move_no(len(f.path))}{f.best_move} and learn the line that follows.")
    plans = [f for f in sit.fixes if f.kind == "plan"]
    if plans:
        return (f"Your first moves after {where} are sound, but your score drops after "
                f"{repertoire.move_text(plans[0].path)}. Learn the line well so you reach the middlegame with time to think.")
    return f"Your moves after {where} are sound. Learn the line by heart so you play it fast and save your clock."


def openings(report: Dict[str, List[repertoire.Situation]]) -> List[Opening]:
    out = []
    for colour in ("white", "black"):
        for sit in report.get(colour, []):
            key = f"{repertoire.move_text(sit.path)} · {sit.name}"
            out.append(Opening(key, colour, sit.name, repertoire.move_text(sit.path), sit.games, sit.score,
                               sit.baseline, sit.share, sit.verdict, idea(sit), list(sit.recommended),
                               any(f.kind == "error" and f.best_move for f in sit.fixes), list(sit.path)))
    return out


# ------------------------------------------------------------------ lessons
def _teach_order(card: drill.Card) -> Tuple[int, int]:
    """Fixes first, then the line in move order (a lesson reads like the game)."""
    return (0 if card.kind == "fix" else 1, len(card.path))


def steps(key: str, cards: List[drill.Card], state: drill.State, today: int, n: int = LESSON_SIZE) -> List[drill.Card]:
    """Positions for a lesson on one opening: due ones, then new ones, then the weakest learned ones."""
    pool = [c for c in cards if c.opening == key]
    due = sorted((c for c in pool if drill.is_due(state.get(c.id), today)), key=lambda c: (state[c.id][0], _teach_order(c)))
    new = sorted((c for c in pool if c.id not in state), key=_teach_order)
    rest = sorted((c for c in pool if c.id in state and not drill.is_due(state[c.id], today)),
                  key=lambda c: (state[c.id][0], _teach_order(c)))
    return (due + new + rest)[:n]


def continuation(card: drill.Card, line: List[str], plies: int = CONTINUATION) -> List[str]:
    """How the line goes on after the answer (from the recommended line, else the known reply)."""
    prefix = list(card.path) + [card.answer]
    if line[: len(prefix)] == prefix:
        return line[len(prefix): len(prefix) + plies]
    return [card.reply] if card.reply else []


def continuation_text(card: drill.Card, moves: List[str]) -> str:
    """'4...Nc6 5.Nf3 Qe7' style text for the moves after the answer."""
    if not moves:
        return ""
    board = chess.Board(card.fen)
    board.push_san(card.answer)
    return move_explain.line_text(board.fullmove_number, board.turn == chess.WHITE, moves)


def progress(key: str, cards: List[drill.Card], state: drill.State) -> float:
    """0..1 mastery of an opening: each position counts up to the 'learned' box."""
    pool = [c for c in cards if c.opening == key]
    if not pool:
        return 0.0
    top = drill.MASTERED_BOX
    return sum(min(state[c.id][0], top) if c.id in state else 0 for c in pool) / (top * len(pool))


def next_lesson(cards: List[drill.Card], state: drill.State, skip: Tuple[str, ...] = ()) -> Optional[str]:
    """The opening to teach next: finish one already started, else the one with the most valuable new position."""
    fresh = [c for c in cards if c.id not in state and c.opening not in skip]
    if not fresh:
        return None
    started = {c.opening for c in cards if c.id in state}
    return max(fresh, key=lambda c: (c.opening in started, c.priority)).opening


def today(cards: List[drill.Card], state: drill.State, day: int, reviews_done: int = 0,
          lesson_done: bool = False) -> Tuple[List[drill.Card], Optional[str], List[drill.Card]]:
    """Today's session: (due reviews, opening of the new lesson or None, its new positions)."""
    due = [c for c in cards if drill.is_due(state.get(c.id), day)]
    due.sort(key=lambda c: (state[c.id][0], -c.priority))
    reviews = due[: max(0, drill.DAILY_REVIEWS - reviews_done)]
    if lesson_done:
        return reviews, None, []
    key = next_lesson(cards, state)
    if key is None:
        return reviews, None, []
    new = sorted((c for c in cards if c.opening == key and c.id not in state), key=_teach_order)
    return reviews, key, new[: min(LESSON_SIZE, drill.DAILY_NEW)]
