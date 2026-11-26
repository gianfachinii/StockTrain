"""Persistência local das partidas, análises e tentativas."""

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import chess.pgn

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY, pgn TEXT NOT NULL, headers TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analyses (
    id TEXT PRIMARY KEY, game_id TEXT NOT NULL REFERENCES games(id),
    result TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS analyses_game ON analyses(game_id);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY, analysis_id TEXT NOT NULL REFERENCES analyses(id),
    ply INTEGER NOT NULL, player TEXT NOT NULL, move TEXT NOT NULL, correct INTEGER NOT NULL,
    theme TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS attempts_player ON attempts(player COLLATE NOCASE, id);
"""


def game_record(game: chess.pgn.Game) -> tuple[str, str, str]:
    pgn = game.accept(chess.pgn.StringExporter(headers=True, variations=False, comments=False))
    identity = [game.board().fen(), [move.uci() for move in game.mainline_moves()],
                {key: game.headers.get(key) for key in ("White", "Black", "Date", "Result", "Site", "Round")}]
    return digest(identity), pgn, json.dumps(dict(game.headers), ensure_ascii=False, sort_keys=True)


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class Storage:
    def __init__(self, path: Path | None = None):
        self.path = path or Path(os.getenv("STOCKTRAIN_DB", "stocktrain.sqlite3"))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    def save(self, key, game, result):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO games VALUES (?, ?, ?)", game)
            db.execute("INSERT OR IGNORE INTO analyses(id, game_id, result) VALUES (?, ?, ?)",
                       (key, game[0], json.dumps(result, ensure_ascii=False)))

    def result(self, key):
        with self.connect() as db:
            row = db.execute("SELECT result FROM analyses WHERE id=?", (key,)).fetchone()
        return json.loads(row["result"]) if row else None

    def contains(self, key):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM analyses WHERE id=?", (key,)).fetchone() is not None

    def history(self, offset=0):
        with self.connect() as db:
            rows = db.execute("""
                SELECT a.id, a.created, g.headers FROM analyses a JOIN games g ON g.id = a.game_id
                ORDER BY a.rowid DESC LIMIT 25 OFFSET ?""", (offset,)).fetchall()
        return [{**dict(row), "headers": json.loads(row["headers"])} for row in rows]

    def attempt(self, key, ply, player, move, correct, theme):
        with self.connect() as db:
            db.execute("""INSERT INTO attempts(analysis_id, ply, player, move, correct, theme)
                          VALUES (?, ?, ?, ?, ?, ?)""", (key, ply, player, move, int(correct), theme))

    def dashboard(self, player):
        with self.connect() as db:
            themes = db.execute("""
                SELECT theme, count(*) AS attempts, sum(correct) AS correct FROM attempts
                WHERE player=? COLLATE NOCASE GROUP BY theme ORDER BY count(*) - sum(correct) DESC
            """, (player,)).fetchall()
            series = db.execute("""
                SELECT created, correct FROM attempts WHERE player=? COLLATE NOCASE
                ORDER BY id DESC LIMIT 100
            """, (player,)).fetchall()
            games = db.execute("""
                SELECT a.id, a.created, g.headers, json_extract(a.result, '$.summary') AS summary
                FROM analyses a JOIN games g ON g.id=a.game_id
                WHERE a.rowid = (SELECT max(recent.rowid) FROM analyses recent WHERE recent.game_id = a.game_id)
                  AND (json_extract(g.headers, '$.White')=? COLLATE NOCASE
                       OR json_extract(g.headers, '$.Black')=? COLLATE NOCASE)
                ORDER BY a.rowid DESC LIMIT 30
            """, (player, player)).fetchall()
            exercises = []
            for game in games:
                if len(exercises) >= 20:
                    break
                rows = db.execute("""
                    SELECT json_extract(m.value, '$.ply') AS ply,
                           json_extract(m.value, '$.number') AS number
                    FROM analyses a, json_each(a.result, '$.moves') m
                    WHERE a.id=? AND json_extract(m.value, '$.best_uci') IS NOT NULL
                      AND json_extract(m.value, '$.label') IN ('inaccuracy', 'mistake', 'miss', 'blunder')
                      AND json_extract(?, CASE json_extract(m.value, '$.color')
                          WHEN 'white' THEN '$.White' ELSE '$.Black' END)=? COLLATE NOCASE
                    ORDER BY json_extract(m.value, '$.loss') DESC LIMIT ?
                """, (game["id"], game["headers"], player, 20 - len(exercises))).fetchall()
                for row in rows:
                    exercises.append({**dict(row), "id": game["id"], "headers": json.loads(game["headers"])})
        accuracy = []
        for game in reversed(games):
            for color in ("white", "black"):
                if json.loads(game["headers"]).get(color.title(), "").casefold() == player.casefold():
                    accuracy.append({"created": game["created"], "value": json.loads(game["summary"])[color]["accuracy"]})
        return {"themes": [dict(row) for row in themes], "attempts": [dict(row) for row in reversed(series)],
                "accuracy": accuracy, "exercises": exercises}
