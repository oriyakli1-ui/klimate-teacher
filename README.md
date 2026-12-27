# KLIMATE · Your personal opening teacher

Enter a Chess.com or Lichess username. KLIMATE reads up to a year of your public games, finds your three main
openings as White and as Black, and teaches them to you:

![Home screen](docs/screenshots/1-home.jpg)

- **Your own openings, fixed.** Stockfish checks the moves you usually play. Sound moves stay (nothing to relearn);
  only the moves that cost you points are replaced, and the lesson says why.
- **Today's lesson.** Due reviews first, then one new lesson: one opening, about five positions. Each position:
  the idea, your move (pick it), why it is right and why your old move was punished, and how the line goes on.
- **Your six openings** with a mastery bar each; open any of them for a lesson now.
- **Your latest games** checked against your lines, and the positions where you left them to practise.

Progress is kept in your browser (and in the page address); there are no accounts.

Run locally (needs Stockfish; set `STOCKFISH_PATH`):

```
py -3.13 -m pip install -r requirements.txt
py -3.13 -m streamlit run app.py
py -3.13 -m pytest tests
```

Set `KLIMATE_GA_DISABLED=1` when developing. Stockfish is installed on Streamlit Cloud from `packages.txt`.
The optional AI coach needs `GEMINI_API_KEY` (and optionally `GROQ_API_KEY`) in `.streamlit/secrets.toml`;
its answer is shown only when every move it names was verified.

Code: `lesson.py` (lessons, today's session), `repertoire.py` (openings, fixes, the line to teach), `drill.py`
(positions and spaced repetition), `move_explain.py` (checked explanations), `adherence.py` (latest games),
`app.py` (the page).
