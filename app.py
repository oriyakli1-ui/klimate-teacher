"""KLIMATE: your personal opening teacher.

Enter a username -> KLIMATE reads your games and finds your three openings per colour (Stockfish checks your
moves) -> home: today's lesson (due reviews, then one new lesson) and your six openings, each with its mastery bar.
A lesson teaches one opening in a few positions: the idea, your move, why, and how the line goes on.
"""
from __future__ import annotations

import datetime as dt
import html
from typing import Dict, List, Optional

import chess
import chess.svg as chess_svg  # bound directly: on Streamlit Cloud the package attribute can be missing
import pandas as pd
import streamlit as st

import adherence
import background
import drill
import engine
import lesson
import llm
import move_explain
import persist
import repertoire
from data_engine import ChessComAPIError, fetch_games
from ga import flush_ga_events, inject_ga, queue_event
from theme import CYAN, GREEN, MUTED, RED
from uci import UciEngine

PLATFORMS = {"Chess.com": "chesscom", "Lichess": "lichess"}
MONTHS, MAX_GAMES = 12, 1000            # a repertoire needs many games per opening
QUICK_MONTHS, QUICK_MAX = 1, 200        # first answer fast, the rest loads in the background
MAX_ENGINE_JOBS = 2                     # free hosting has little CPU
DEPTH = 14
EPOCH = dt.date(2026, 1, 1)
SESSION_KEYS = ("games_df", "username", "platform", "history_job", "rep_job", "repertoire", "drill_state",
                "drill_restored", "run", "day", "checks")
_VERDICT = {"leak": ("Leaking points", RED), "strong": ("A strength", GREEN), "normal": ("Normal for you", CYAN),
            "watch": ("Below your average", "#F59E0B")}

CSS = f"""
<style>
.block-container {{ max-width: 1040px; padding-top: 2.2rem; }}
.k-head {{ text-align:center; color:#F8FAFC; font-size:2.1rem; font-weight:800; line-height:1.15; margin: 0.2rem 0 0.5rem; }}
.k-head span {{ background: linear-gradient(90deg, {CYAN}, {GREEN}); -webkit-background-clip: text; color: transparent; }}
.k-sub {{ text-align:center; color:{MUTED}; font-size:1.05rem; margin-bottom: 1.6rem; }}
.k-step {{ background:#1E293B; border:1px solid rgba(255,255,255,0.06); border-radius:14px; padding:1.1rem 1.2rem; height:100%; }}
.k-step .n {{ color:{CYAN}; font-weight:800; font-size:0.8rem; letter-spacing:0.14em; }}
.k-step .t {{ color:#F8FAFC; font-weight:700; margin:0.35rem 0 0.3rem; }}
.k-step .x {{ color:#CBD5E1; font-size:0.92rem; line-height:1.45; }}
.k-hero {{ background:linear-gradient(135deg, rgba(6,182,212,0.16), rgba(16,185,129,0.10)); border:1px solid rgba(6,182,212,0.35);
          border-radius:16px; padding:1.2rem 1.3rem; margin:0.4rem 0 0.8rem; }}
.k-kicker {{ color:{CYAN}; font-size:0.75rem; font-weight:800; letter-spacing:0.14em; }}
.k-hero-title {{ color:#F8FAFC; font-size:1.35rem; font-weight:800; margin-top:0.3rem; }}
.k-hero-text {{ color:#CBD5E1; margin-top:0.35rem; line-height:1.5; }}
.k-idea {{ background:#1E293B; border-left:4px solid {CYAN}; border-radius:10px; padding:0.8rem 1rem; color:#F8FAFC; line-height:1.5; margin:0.5rem 0; }}
.k-bar {{ display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid rgba(255,255,255,0.06);
         padding-bottom:0.6rem; margin-bottom:0.8rem; }}
.k-bar .who {{ color:#F8FAFC; font-weight:700; letter-spacing:0.08em; }}
.k-bar .who span {{ color:{CYAN}; }}
.k-bar .meta {{ color:{MUTED}; font-size:0.85rem; }}
.k-op-name {{ color:#F8FAFC; font-weight:700; font-size:1.02rem; }}
.k-op-meta {{ color:{MUTED}; font-size:0.85rem; margin:0.15rem 0 0.4rem; }}
.k-chip {{ font-size:0.75rem; font-weight:700; }}
</style>
"""

STEPS = [
    ("STEP 1", "Reads your games", "Up to a year of your public Chess.com or Lichess games: your three openings as White and as Black."),
    ("STEP 2", "Keeps your moves, fixes the bad ones", "Stockfish checks every move you usually play. Only the moves that cost you points change."),
    ("STEP 3", "Teaches you, a few minutes a day", "Short lessons on your own positions, with reviews spaced so the lines stick."),
]


def _reset() -> None:
    for key in SESSION_KEYS:
        st.session_state.pop(key, None)


def _today() -> int:
    return (dt.date.today() - EPOCH).days


# ------------------------------------------------------------------ engine job
def _engine_fn(eng: UciEngine):
    def analyse(fen: str):
        cp, best = eng.analyse(fen, DEPTH)
        return (None if cp is None else cp / 100.0), best
    return repertoire.cached(analyse)


def run_report(games_df: pd.DataFrame, username: str, path: str, progress=None):
    eng = UciEngine(path)
    try:
        return repertoire.build_report(games_df, username, _engine_fn(eng), progress=progress)
    finally:
        eng.close()


# ------------------------------------------------------------------ landing
def _landing() -> None:
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        st.image("logo.png", width="stretch")
    st.markdown("<div class='k-head'>Your personal<br><span>opening teacher</span></div>"
                "<div class='k-sub'>It learns your openings from your own games, keeps what works, fixes what loses, "
                "and teaches you a few minutes a day. Free.</div>", unsafe_allow_html=True)
    _, col, _ = st.columns([1, 1.6, 1])
    with col:
        plat_label = st.radio("Platform", list(PLATFORMS), horizontal=True, label_visibility="collapsed",
                              index=1 if st.query_params.get("platform") == "lichess" else 0)
        platform = PLATFORMS[plat_label]
        with st.form("load", border=False):
            user = st.text_input(f"{plat_label} username", value=st.query_params.get("user", ""), placeholder="your username")
            go = st.form_submit_button("Meet my teacher", type="primary", width="stretch")
        st.caption("Public games only, nothing is stored on a server. Not affiliated with Chess.com or Lichess.")
    st.write("")
    for c, (n, t, x) in zip(st.columns(3), STEPS):
        c.markdown(f"<div class='k-step'><div class='n'>{n}</div><div class='t'>{t}</div><div class='x'>{x}</div></div>",
                   unsafe_allow_html=True)
    if go and user.strip():
        _load(user.strip(), platform)
    elif go:
        st.warning("Enter a username first.")


def _load(username: str, platform: str) -> None:
    queue_event("analyze_clicked", platform=platform)
    bar = st.progress(0.0, text="Reading your games…")
    tick = lambda done, total: bar.progress(done / max(total, 1), text="Reading your games…")  # noqa: E731
    try:
        games = fetch_games(username, max_games=QUICK_MAX, months=QUICK_MONTHS, progress=tick, platform=platform)
        quick = True
        if games.empty:
            games = fetch_games(username, max_games=MAX_GAMES, months=MONTHS, progress=tick, platform=platform)
            quick = False
    except ChessComAPIError as exc:
        bar.empty()
        st.error(f"Could not read the games of {username}: {exc}")
        return
    bar.empty()
    if games.empty:
        st.warning(f"No public games found for {username} in the last {MONTHS} months.")
        return
    _reset()
    st.session_state.update(games_df=games, username=username, platform=platform)
    st.query_params.update(user=username, platform=platform)
    if quick:
        key = f"history:{platform}:{username.lower()}"
        background.start(key, lambda progress, u=username, p=platform:
                         fetch_games(u, max_games=MAX_GAMES, months=MONTHS, progress=progress, platform=p))
        st.session_state["history_job"] = {"key": key}
    queue_event("analysis_loaded", games_count=int(len(games)))
    st.rerun()


# ------------------------------------------------------------------ background work
def _poll() -> None:
    """Swap in the full history, start the repertoire, and pick up the result when it is ready."""
    username = st.session_state["username"]
    info = st.session_state.get("history_job")
    if info:
        job = background.get(info["key"])
        if job is not None and job.status != "running":
            st.session_state.pop("history_job")
            if job.status == "done" and job.result is not None and not job.result.empty:
                st.session_state["games_df"] = job.result
        elif job is not None:
            return
    if st.session_state.get("repertoire") is None and not st.session_state.get("rep_job"):
        path = engine.find_stockfish()
        if path and background.running("rep:") < MAX_ENGINE_JOBS:
            games = st.session_state["games_df"]
            key = f"rep:{username.lower()}:{len(games)}"
            background.start(key, lambda progress, g=games, u=username, p=path: run_report(g, u, p, progress))
            st.session_state["rep_job"] = {"key": key, "games": len(games)}
    info = st.session_state.get("rep_job")
    if info:
        job = background.get(info["key"])
        if job is not None and job.status != "running":
            st.session_state.pop("rep_job")
            if job.status == "done" and job.result is not None:
                st.session_state["repertoire"] = {"user": username, "games": info["games"], "report": job.result}
                queue_event("repertoire_ready", games=info["games"])
            else:
                st.session_state["repertoire_error"] = True


def _building() -> None:
    _, mid, _ = st.columns([1, 1, 1])
    with mid:
        st.image("logo.png", width="stretch")

    @st.fragment(run_every=2)
    def tick() -> None:
        _poll()
        if st.session_state.get("repertoire") is not None or st.session_state.get("repertoire_error"):
            st.rerun(scope="app")
        games = st.session_state["games_df"]
        hist, rep = st.session_state.get("history_job"), st.session_state.get("rep_job")
        st.markdown("### ⏳ Your teacher is reading your games")
        if hist:
            job = background.get(hist["key"])
            done = f" ({job.done}/{job.total} months)" if job is not None and job.total else ""
            st.progress(0.25, text=f"Step 1 of 2 · reading up to a year of games{done}")
        elif rep:
            job = background.get(rep["key"])
            frac = (job.done / job.total) if job is not None and job.total else 0.0
            st.progress(0.5 + 0.5 * frac, text=f"Step 2 of 2 · Stockfish is checking your openings in {len(games)} games")
        elif not engine.find_stockfish():
            st.error("The chess engine (Stockfish) is not available here. Set STOCKFISH_PATH to run locally.")
        else:
            st.progress(0.5, text="Waiting for a free engine (the server is busy), starting in a moment…")
        st.caption("This takes 20-60 seconds the first time. Keep this tab open.")
    tick()


# ------------------------------------------------------------------ progress (browser + address)
def _state() -> drill.State:
    state = st.session_state.get("drill_state")
    if state is None:
        state = st.session_state["drill_state"] = drill.decode(st.query_params.get("rp", ""))
    return state


def _restore() -> None:
    """Once per page run: pick up progress saved in this browser (the component answers on a later run)."""
    if _state() or st.session_state.get("drill_restored"):
        return
    saved = persist.load(st.session_state["username"])
    if saved:
        st.session_state["drill_restored"] = True
        _save(drill.decode(saved))


def _save(state: drill.State) -> None:
    st.session_state["drill_state"] = state
    st.query_params["rp"] = drill.encode(state)


def _day() -> Dict:
    day = st.session_state.get("day")
    if not day or day["day"] != _today():
        day = st.session_state["day"] = {"day": _today(), "reviews": 0, "lesson_done": False}
    return day


# ------------------------------------------------------------------ boards
def _svg(fen: str, colour: str, arrows=(), lastmove=None, size: int = 360) -> None:
    svg = chess_svg.board(board=chess.Board(fen), arrows=list(arrows), lastmove=lastmove, size=size,
                          orientation=chess.WHITE if colour == "white" else chess.BLACK)
    st.markdown(f"<div style='display:flex;justify-content:center'>{svg}</div>", unsafe_allow_html=True)


def _last_move(path: List[str]):
    if not path:
        return None
    board = chess.Board()
    for san in path[:-1]:
        board.push_san(san)
    return board.parse_san(path[-1])


def _arrow(fen: str, san: str, colour: str):
    mv = chess.Board(fen).parse_san(san)
    return chess_svg.Arrow(mv.from_square, mv.to_square, color=colour)


# ------------------------------------------------------------------ home
def _header() -> None:
    username, games = st.session_state["username"], st.session_state["games_df"]
    plat = "Chess.com" if st.session_state["platform"] == "chesscom" else "Lichess"
    left, right = st.columns([3, 1])
    left.markdown(f"<div class='k-bar'><div class='who'>KLIMATE <span>| {html.escape(username.upper())}</span></div>"
                  f"<div class='meta'>Your opening teacher · {len(games)} games · {plat}</div></div>",
                  unsafe_allow_html=True)
    if right.button("↺ Another player", width="stretch"):
        _reset()
        st.query_params.clear()
        st.rerun()


def _start(ids: List[str], mode: str, lesson_key: Optional[str] = None, lesson_from: Optional[int] = None) -> None:
    st.session_state["run"] = {"ids": ids, "mode": mode, "lesson_key": lesson_key, "lesson_from": lesson_from,
                               "i": 0, "right": 0, "checked": None, "intro_done": lesson_key is None, "missed": []}
    queue_event("lesson_started", mode=mode, positions=len(ids))
    st.rerun()


def _home(report, cards: List[drill.Card], ops: List[lesson.Opening]) -> None:
    state, day = _state(), _day()
    reviews, key, new = lesson.today(cards, state, _today(), day["reviews"], day["lesson_done"])
    by_key = {o.key: o for o in ops}

    # today's lesson
    if reviews or new:
        op = by_key.get(key) if key else None
        parts: List[str] = []
        if reviews:
            parts.append(f"{len(reviews)} review{'s' if len(reviews) != 1 else ''} from earlier lessons")
        if op:
            parts.append(f"a new lesson on <b>{html.escape(op.name)}</b> as {op.colour.title()} ({len(new)} positions)")
        st.markdown(f"<div class='k-hero'><div class='k-kicker'>TODAY'S LESSON · ABOUT {max(2, (len(reviews) + len(new)) // 2)} MINUTES</div>"
                    f"<div class='k-hero-title'>{_cap(' + '.join(parts))}</div>"
                    + (f"<div class='k-hero-text'>{html.escape(op.idea)}</div>" if op else "")
                    + "</div>", unsafe_allow_html=True)
        if st.button("Start today's lesson ▶", type="primary", width="stretch"):
            ids = [c.id for c in reviews] + [c.id for c in new]
            _start(ids, "daily", key if new else None, len(reviews) if new else None)
    else:
        st.markdown("<div class='k-hero'><div class='k-kicker'>TODAY'S LESSON</div>"
                    "<div class='k-hero-title'>Done for today ✅</div>"
                    "<div class='k-hero-text'>Short daily lessons are what make lines stick. Come back tomorrow, "
                    "or pick any opening below to practise it now.</div></div>", unsafe_allow_html=True)

    # the six openings
    st.markdown("#### Your openings")
    st.caption("Read from your own games. Your sound moves are kept; only the moves that cost you points change.")
    col_w, col_b = st.columns(2)
    for col, colour, title in ((col_w, "white", "♔ As White"), (col_b, "black", "♚ As Black")):
        with col:
            st.markdown(f"**{title}**")
            mine = [o for o in ops if o.colour == colour]
            if not mine:
                st.caption(f"Not enough games as {colour} yet.")
            for i, op in enumerate(mine):
                _opening_card(op, cards, state, f"{colour}_{i}")

    _latest(report, cards)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _opening_card(op: lesson.Opening, cards: List[drill.Card], state: drill.State, key: str) -> None:
    label, colour_hex = _VERDICT[op.verdict]
    n = sum(1 for c in cards if c.opening == op.key)
    pct = lesson.progress(op.key, cards, state)
    with st.container(border=True):
        st.markdown(f"<div class='k-op-name'>{html.escape(op.name)}</div>"
                    f"<div class='k-op-meta'>{html.escape(op.moves)} · {op.games} games · score {op.score:.0%} · "
                    f"<span class='k-chip' style='color:{colour_hex}'>{label}</span>"
                    + (" · 🩹 has a fix" if op.has_fix else "") + "</div>", unsafe_allow_html=True)
        st.progress(pct, text=f"Mastery {pct:.0%} · {n} positions")
        if n and st.button("Learn this opening ▶", key=f"learn_{key}", width="stretch"):
            ids = [c.id for c in lesson.steps(op.key, cards, state, _today())]
            _start(ids, "opening", op.key, 0)


def _refresh_latest() -> None:
    u, p = st.session_state["username"], st.session_state["platform"]
    fresh = fetch_games(u, max_games=QUICK_MAX, months=QUICK_MONTHS, platform=p)
    if fresh.empty:
        return
    merged = pd.concat([fresh, st.session_state["games_df"]], ignore_index=True)
    key = "url" if "url" in merged.columns else None
    st.session_state["games_df"] = merged.drop_duplicates(subset=[key] if key else None, keep="first")


def _latest(report, cards: List[drill.Card]) -> None:
    checks = _checks(report)
    s = adherence.summary(checks)
    st.markdown("#### Your latest games")
    if not s["inside"]:
        st.caption("None of your last 20 games reached these openings.")
    else:
        st.markdown(f"In your last 20 games you stayed on your lines in **{s['followed']} of {s['inside']}** games "
                    f"that reached them" + (f", and repeated an old mistake **{s['old_mistake']}** times." if s["old_mistake"] else "."))
        misses = [c for c in checks if c.status in ("left", "old_mistake")]
        known = {c.id for c in cards}
        ids = [i for i in adherence.card_ids(misses) if i in known]
        with st.expander(f"Where you left your lines ({len(misses)})", expanded=False):
            for c in misses[:8]:
                when = pd.Timestamp(c.when).strftime("%d %b") if c.when is not None and not pd.isna(c.when) else ""
                link = f" · [game]({c.url})" if str(c.url).startswith("http") else ""
                st.markdown(f"**{when}** · {c.colour.title()} · {html.escape(c.opening)}  \n"
                            f"{html.escape(adherence.sentence(c))}{link}")
        if ids and st.button(f"🎯 Practise {'this position' if len(ids) == 1 else f'these {len(ids)} positions'} now",
                             key="practise_misses"):
            _start(ids, "games")
    if st.button("⟳ Check my newest games", help="Loads your games of the last month and checks them again"):
        with st.spinner("Loading your newest games…"):
            _refresh_latest()
        st.rerun()


# ------------------------------------------------------------------ lesson
def _intro(op: lesson.Opening, n: int) -> None:
    run = st.session_state["run"]
    st.markdown(f"<div class='k-kicker'>NEW LESSON · AS {op.colour.upper()}</div>", unsafe_allow_html=True)
    st.markdown(f"## {html.escape(op.name)}")
    c1, c2 = st.columns([1, 1.1])
    with c1:
        board = chess.Board()
        for san in op.path:
            board.push_san(san)
        _svg(board.fen(), op.colour, lastmove=_last_move(op.path), size=320)
    with c2:
        side = "White" if op.colour == "white" else "Black"
        st.markdown(f"You reached this position in **{op.games} games** as {side} "
                    f"({op.share:.0%} of them) and scored **{op.score:.0%}** (your {side} average {op.baseline:.0%}).")
        st.markdown(f"<div class='k-idea'><b>The idea.</b> {html.escape(op.idea)}</div>", unsafe_allow_html=True)
        st.markdown(f"**Your line:** `{repertoire.move_text(op.line)}`")
        st.caption("Your own moves where they are sound, the fix where not, and your opponents' most common replies.")
        if st.button(f"Start the lesson ▶ ({n} positions)", type="primary", width="stretch"):
            run["intro_done"] = True
            st.rerun()


def _coach(card: drill.Card) -> None:
    """Optional AI rephrasing of the checked facts; hidden when it names a move we did not give it."""
    key = f"coach_{card.id}"
    if key not in st.session_state:
        if st.button("🤖 Explain it like a coach", key=f"{key}_btn"):
            prompt, allowed = drill.ai_request(card)
            with st.spinner("Asking the coach…"):
                answer = llm.safe_generate(prompt, 200)
            if answer in (llm.UNAVAILABLE_MESSAGE, llm.LIMIT_MESSAGE):
                st.toast(answer)
                return
            st.session_state[key] = ("ok", answer) if move_explain.verified(answer, allowed) else (
                "info", "The coach named a move we could not verify, so its answer is hidden.")
            st.rerun()
        return
    kind, text = st.session_state[key]
    if kind == "ok":
        st.info("🤖 " + text)
    else:
        st.caption(text)


def _step(card: drill.Card, op: Optional[lesson.Opening], cards: List[drill.Card]) -> None:
    run = st.session_state["run"]
    state, today = _state(), _today()
    ids, i = run["ids"], run["i"]
    in_lesson = run["lesson_from"] is not None and i >= run["lesson_from"]
    if in_lesson:
        k, total = i - run["lesson_from"] + 1, len(ids) - run["lesson_from"]
        where = f"Lesson · {op.name if op else card.opening} · position {k} of {total}"
    elif run["mode"] == "games":
        where = f"From your latest games · position {i + 1} of {len(ids)}"
    else:
        where = f"Review · {i + 1} of {run['lesson_from'] if run['lesson_from'] is not None else len(ids)}"
    st.progress(i / len(ids), text=where)
    checked = run["checked"]
    side = "White" if card.colour == "white" else "Black"
    c1, c2 = st.columns([1.15, 1])
    with c2:
        st.markdown(f"**{html.escape(card.opening)}**")
        st.caption(f"After {repertoire.move_text(card.path)}" + ("  ·  🩹 the fix" if card.kind == "fix" else ""))
        if not checked:
            st.markdown(f"#### You are {side}. What do you play?")
            if card.kind == "fix":
                st.caption("Careful: your usual move here costs points." if card.old_move
                           else "Careful: you switch between moves here. Learn the one to keep.")
            cols = st.columns(2)
            for j, san in enumerate(drill.choices(card)):
                if cols[j % 2].button(san, key=f"pick_{card.id}_{san}", width="stretch"):
                    seen = card.id in state
                    correct = san == card.answer
                    _save(drill.grade(state, card, correct, today))
                    if seen and not in_lesson:
                        _day()["reviews"] += 1
                    run["right"] += int(correct)
                    if not correct:
                        run["missed"].append(card.id)
                    run["checked"] = san
                    queue_event("lesson_answer", correct=correct, kind=card.kind)
                    st.rerun()
        else:
            if checked == card.answer:
                st.success(f"✅ Right: {card.answer}.")
            elif card.old_move and checked == card.old_move:
                st.error(f"❌ {checked} is your old move here, the one that cost points. Play {card.answer}.")
            else:
                st.error(f"❌ Here you play {card.answer}.")
            st.markdown(f"**Why.** {card.why}")
            more = lesson.continuation(card, op.line if op else [])
            if more:
                st.markdown(f"**The line goes on:** `{lesson.continuation_text(card, more)}`")
            _coach(card)
            last = i + 1 >= len(ids)
            if st.button("Finish ▶" if last else "Next ▶", type="primary", key=f"next_{card.id}", width="stretch"):
                run["checked"] = None
                run["i"] += 1
                if run["mode"] == "daily" and run["lesson_from"] is not None and run["i"] >= len(ids):
                    _day()["lesson_done"] = True
                st.rerun()
    with c1:
        arrows = []
        if checked:
            arrows.append(_arrow(card.fen, card.answer, "#22C55Ecc"))
            if checked != card.answer:
                arrows.append(_arrow(card.fen, checked, "#EF4444cc"))
        _svg(card.fen, card.colour, arrows, _last_move(card.path))
    if st.button("✕ Stop and go home", key="stop_run"):
        st.session_state.pop("run", None)
        st.rerun()


def _summary(report, cards: List[drill.Card], ops: List[lesson.Opening]) -> None:
    run = st.session_state["run"]
    state = _state()
    n, right = len(run["ids"]), run["right"]
    st.markdown("<div class='k-kicker'>LESSON DONE</div>", unsafe_allow_html=True)
    st.markdown(f"## {right} of {n} right {'🎉' if right == n else ''}")
    if run["missed"]:
        k = len(run["missed"])
        st.caption(f"The {'position' if k == 1 else f'{k} positions'} you missed come{'s' if k == 1 else ''} back later "
                   "today and again tomorrow, until they stick.")
    else:
        st.caption("Each position comes back in a few days (1, 3, 7, 16, 35 days) so it moves to long-term memory.")
    by_id = {c.id: c for c in cards}
    touched = list(dict.fromkeys(by_id[i].opening for i in run["ids"] if i in by_id))
    for key in touched:
        op = next((o for o in ops if o.key == key), None)
        if op:
            pct = lesson.progress(key, cards, state)
            st.progress(pct, text=f"{op.name} ({op.colour.title()}) · mastery {pct:.0%}")
    s = adherence.summary(_checks(report))
    if s["inside"]:
        st.markdown(f"In your last 20 games you stayed on your lines in **{s['followed']} of {s['inside']}** games that "
                    "reached them. Play your next games and check again: that number is what this is for.")
    c1, c2 = st.columns(2)
    if c1.button("Back home", type="primary", width="stretch"):
        st.session_state.pop("run", None)
        st.rerun()
    nxt = lesson.next_lesson(cards, state)
    if nxt and c2.button("One more lesson ▶", width="stretch"):
        ids = [c.id for c in lesson.steps(nxt, cards, state, _today())]
        _start(ids, "opening", nxt, 0)
    if not run.get("logged"):
        run["logged"] = True
        queue_event("lesson_done", right=right, positions=n)


def _lesson(report, cards: List[drill.Card], ops: List[lesson.Opening]) -> None:
    run = st.session_state["run"]
    by_id = {c.id: c for c in cards}
    run["ids"] = [i for i in run["ids"] if i in by_id]
    if run["i"] >= len(run["ids"]):
        _summary(report, cards, ops)
        return
    card = by_id[run["ids"][run["i"]]]
    op = next((o for o in ops if o.key == card.opening), None)
    if run["lesson_key"] and run["lesson_from"] is not None and run["i"] == run["lesson_from"] and not run["intro_done"]:
        lop = next((o for o in ops if o.key == run["lesson_key"]), None)
        if lop:
            _intro(lop, len(run["ids"]) - run["lesson_from"])
            return
    _step(card, op, cards)


def _derived(report):
    """Cards and openings, built once per repertoire (every click reruns the page)."""
    store = st.session_state["repertoire"]
    if "cards" not in store:
        store["cards"], store["ops"] = drill.build_cards(report), lesson.openings(report)
    return store["cards"], store["ops"]


def _checks(report) -> List[adherence.Check]:
    """The latest games checked against the repertoire, once per loaded game set."""
    games = st.session_state["games_df"]
    cache = st.session_state.get("checks")
    if not cache or cache[0] != len(games):
        cache = st.session_state["checks"] = (len(games), adherence.check_games(games, st.session_state["username"], report, last=20))
    return cache[1]


def _tool() -> None:
    _header()
    report = st.session_state["repertoire"]["report"]
    if not report["white"] and not report["black"]:
        st.warning("Not enough games in any opening yet. Play a few more games and load again.")
        return
    cards, ops = _derived(report)
    _restore()
    state = _state()
    if state:
        persist.save(st.session_state["username"], drill.encode(state))   # survives without a bookmark, in this browser
    if st.session_state.get("run"):
        _lesson(report, cards, ops)
    else:
        _home(report, cards, ops)


def main() -> None:
    st.set_page_config(page_title="KLIMATE · Your Opening Teacher", page_icon="icon.png", layout="wide",
                       menu_items={"About": "KLIMATE is your personal opening teacher: it reads your own public "
                                            "Chess.com or Lichess games, fixes the moves that cost you points and "
                                            "teaches you your openings a few minutes a day. Free."})
    inject_ga()
    flush_ga_events()
    st.markdown(CSS, unsafe_allow_html=True)
    if "games_df" not in st.session_state:
        _landing()
    elif st.session_state.pop("repertoire_error", False):
        st.error("Something went wrong while reading your openings. Please try again.")
        if st.button("Try again"):
            st.session_state.pop("repertoire", None)
            st.rerun()
    elif st.session_state.get("repertoire") is None:
        _building()
    else:
        _tool()
    flush_ga_events()


if __name__ == "__main__":
    main()
