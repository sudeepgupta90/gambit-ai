# gambit-ai

A personal chess coach that finds the recurring weaknesses in your own games and helps you fix them.

> **Status:** early development. The approach has been prototyped, but there is no usable code here yet.

## The idea

1. Pull your recent games from Chess.com. Lichess support will follow.
2. Analyse them on your own computer with Stockfish.
3. Find the patterns that repeat across games, such as missed pawn breaks, recurring tactical oversights or
   opening lines that keep going wrong.
4. Turn each pattern into something to study: a line, an opening, puzzles or model games.

Stockfish and plain code work out the facts. Claude explains them, and does not judge positions itself.


## Inspiration

This project borrows ideas from:

- [m-allakov/chess-coach](https://github.com/m-allakov/chess-coach): two-pass Stockfish analysis, and separating
  computed facts from the coach's wording
- [parkseokjune/chess-coach-mcp](https://github.com/parkseokjune/chess-coach-mcp): drills built from your own mistakes
- [Lichess](https://lichess.org/page/accuracy): grading moves by lost win chance

It relies on [Stockfish](https://stockfishchess.org/) and [python-chess](https://github.com/niklasf/python-chess).

## License

[GPL-3.0](LICENSE).

This project is not affiliated with or endorsed by Chess.com or Lichess.
