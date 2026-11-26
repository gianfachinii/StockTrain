"""Leitura de PGN, avaliação de posições e classificação de lances."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from threading import Event
from typing import Callable, TypedDict

import chess
import chess.engine
import chess.pgn

from . import classify as cl
from .engine import AnalysisError, Cancelled, EngineSettings, search
from .openings import load_book, opening_from_headers
from .tactics import patterns, sacrifice

MATE_SCORE = 10000
MAX_PLIES = 400
PV_PLIES = 8
HEADER_KEYS = ("White", "Black", "WhiteElo", "BlackElo", "Result", "Date",
               "Event", "TimeControl", "Termination", "ECO")


PGN_TOKEN = re.compile(
    r'^\[[A-Za-z0-9_]+\s+"(?:\\.|[^"\\])*"\s*\][ \t]*$|^%[^\n]*|;[^\n]*|\{[^}]*\}'
    r'|\s+|\d+\.{1,3}|1/2-1/2|1-0|0-1|\*|[()]|\$\d+|[!?+#]+|e\.p\.'
    r'|(?:O-O(?:-O)?|0-0(?:-0)?|[NBKRQP]?[a-h]?[1-8]?[-x]?[a-h][1-8](?:=?[NBRQnbrq])?)',
    re.MULTILINE,
)


def _validate_tokens(pgn: str) -> None:
    index = 0
    nesting = 0
    ended = False
    while index < len(pgn):
        match = PGN_TOKEN.match(pgn, index)
        if match is None:
            raise AnalysisError("PGN contém um símbolo de lance inválido.")
        token = match[0]
        index = match.end()
        if token.isspace() or token.startswith(("{", ";", "%")):
            continue
        if ended:
            raise AnalysisError("Envie apenas uma partida por análise.")
        if token == "(":
            nesting += 1
        elif token == ")":
            nesting -= 1
            if nesting < 0:
                raise AnalysisError("PGN contém uma variante inválida.")
        elif not nesting and token in {"1-0", "0-1", "1/2-1/2", "*"}:
            ended = True
    if nesting:
        raise AnalysisError("PGN contém uma variante não fechada.")


def read_game(pgn_text: str) -> tuple[chess.pgn.Game, list[chess.Move]]:
    if len(pgn_text) > 200_000:
        raise AnalysisError("PGN excede o tamanho máximo.")
    pgn_text = pgn_text.lstrip("\ufeff").replace("\r\n", "\n").strip()
    _validate_tokens(pgn_text)
    stream = io.StringIO(pgn_text)
    try:
        game = chess.pgn.read_game(stream)
        if game is None or game.errors:
            raise AnalysisError("PGN inválido. Confira os cabeçalhos e a notação dos lances.")
    except (ValueError, IndexError) as exc:
        raise AnalysisError("PGN inválido.") from exc
    if stream.read().strip():
        raise AnalysisError("Envie apenas uma partida por análise.")
    board = game.board()
    if type(board) is not chess.Board or board.chess960 or not board.is_valid():
        raise AnalysisError("A posição inicial precisa ser válida no xadrez padrão.")
    moves = list(game.mainline_moves())
    if any(not move for move in moves):
        raise AnalysisError("PGN contém lance nulo.")
    if not 1 <= len(moves) <= MAX_PLIES:
        raise AnalysisError(f"O PGN precisa conter de 1 a {MAX_PLIES} meios-lances.")
    return game, moves


def count_plies(pgn_text: str) -> int:
    return len(read_game(pgn_text)[1])


class Variation(TypedDict):
    uci: list[str]
    san: str
    moves: list[str]


@dataclass
class Evaluation:
    cp: int
    mate: int | None
    variants: list[Variation] = field(default_factory=list)
    depth: int = 0
    drawn: bool = False

    @property
    def white_win_pct(self) -> float:
        if self.mate is not None:
            return 100.0 if self.cp > 0 else 0.0
        return cl.win_percent(self.cp)

    @property
    def text(self) -> str:
        if self.drawn:
            return "½-½"
        if self.mate == 0:
            return "1-0" if self.cp > 0 else "0-1"
        if self.mate is not None:
            return f"M{self.mate}" if self.mate > 0 else f"-M{abs(self.mate)}"
        return f"{self.cp / 100:+.2f}"


def _evaluate(engine: chess.engine.SimpleEngine, board: chess.Board, depth: int,
              multipv: int, cancel: Event | None,
              root_moves: list[chess.Move] | None = None) -> list[Evaluation]:
    outcome = board.outcome()
    if outcome:
        if outcome.winner is None:
            return [Evaluation(0, None, drawn=True)]
        return [Evaluation(MATE_SCORE if outcome.winner else -MATE_SCORE, 0)]
    infos = search(engine, board, depth, multipv, cancel, root_moves)
    if not infos:
        raise AnalysisError("O Stockfish não retornou uma variante válida.")
    evaluations = []
    for info in infos:
        score = info["score"].white()
        pv = info["pv"][:PV_PLIES]
        san = board.variation_san(pv)
        evaluations.append(Evaluation(
            score.score(mate_score=MATE_SCORE), score.mate(),
            [{"uci": [move.uci() for move in pv], "san": san,
              "moves": _san_moves(board, pv)}],
            info.get("depth", 0),
        ))
    return evaluations


def _san_moves(board: chess.Board, pv: list[chess.Move]) -> list[str]:
    position = board.copy(stack=False)
    moves = []
    for move in pv:
        moves.append(position.san(move))
        position.push(move)
    return moves


def _win(evaluation: Evaluation, turn: chess.Color) -> float:
    return evaluation.white_win_pct if turn else 100 - evaluation.white_win_pct


def _played_line(engine: chess.engine.SimpleEngine, board: chess.Board, move: chess.Move,
                 lines: list[Evaluation], cancel: Event | None) -> Evaluation:
    for line in lines:
        if line.variants[0]["uci"][0] == move.uci():
            return line
    return _evaluate(engine, board, lines[0].depth, 1, cancel, [move])[0]


def _position(engine: chess.engine.SimpleEngine, board: chess.Board, move: chess.Move,
              depth: int, multipv: int, adaptive: bool,
              cancel: Event | None) -> tuple[list[Evaluation], Evaluation, int]:
    legal = board.legal_moves.count()
    target = max(6, depth - 2) if adaptive and (board.is_check() or legal <= 3) else depth
    count = min(legal, max(2, multipv))
    lines = _evaluate(engine, board, target, count, cancel)
    played = _played_line(engine, board, move, lines, cancel)
    win = _win(lines[0], board.turn)
    loss = win - _win(played, board.turn)
    gap = win - _win(lines[1], board.turn) if len(lines) > 1 else 0
    offer = sacrifice(board, move, next(iter(played.variants[0]["uci"][1:2]), None))
    critical = loss >= 5 or gap >= 8 or lines[0].mate is not None or offer >= 2
    if adaptive and critical:
        target = depth + 3
        lines = _evaluate(engine, board, target, count, cancel)
        played = _played_line(engine, board, move, lines, cancel)
        offer = sacrifice(board, move, next(iter(played.variants[0]["uci"][1:2]), None))
    return lines, played, offer


def analyze_pgn(pgn_text: str, depth: int = 14, engine_path: str | None = None,
                progress: Callable[[int, int], None] | None = None, *,
                multipv: int = 2, adaptive: bool = True, cancel: Event | None = None,
                settings: EngineSettings | None = None) -> dict:
    game, moves = read_game(pgn_text)
    board = game.board()
    start_fen = board.fen()
    first_color = "white" if board.turn else "black"
    book = load_book()
    in_book = True
    previous_label = None
    result_moves = []
    captured: dict[str, list[str]] = {"white": [], "black": []}
    losses = []
    evaluations = []
    counts = {c: dict.fromkeys(cl.LABEL_ORDER, 0) for c in ("white", "black")}
    with (settings or EngineSettings.from_environment(engine_path)).open() as engine:
        for i, move in enumerate(moves, 1):
            if cancel and cancel.is_set():
                raise Cancelled()
            if board.is_game_over():
                raise AnalysisError("O PGN contém lances depois do fim da partida.")
            lines, played, offer = _position(engine, board, move, depth, multipv, adaptive, cancel)
            best = lines[0]
            evaluations.append(best)
            variation = best.variants[0]
            turn = board.turn
            color = "white" if turn else "black"
            number = board.fullmove_number
            san = board.san(move)
            best_move = board.parse_uci(variation["uci"][0])
            best_san = board.san(best_move)
            win_before, win_after = _win(best, turn), _win(played, turn)
            loss = max(0.0, win_before - win_after)
            losses.append(loss)
            played_best = move == best_move
            second = _win(lines[1], turn) if len(lines) > 1 else None
            gap = win_before - second if second is not None else 0
            forced = board.legal_moves.count() == 1
            only_move = cl.is_great(played_best=True, win_best=win_before, win_second=second)
            only_move |= second is not None and win_before == 100 and win_before - second >= cl.GREAT_GAP
            exercise_moves = [
                line.variants[0]["uci"][0] for line in lines
                if win_before - _win(line, turn) <= 2
                and (best.mate is None or win_before != 100 or _win(line, turn) == 100)
            ]
            missed_mate = best.mate is not None and win_before == 100 and win_after < 100
            confirmed = min(best.depth, played.depth) >= 10
            best_patterns = patterns(board, best_move, variation["uci"][1:]) if not played_best else []
            played_patterns = patterns(board, move, played.variants[0]["uci"][1:])
            victim = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
            if victim and board.is_capture(move):
                captured[color].append(chess.piece_symbol(victim).upper())
            board.push(move)
            opening = book.get(board.epd())
            in_book = in_book and board.epd() in book
            label = cl.classify_move(
                loss=loss, played_best=played_best, in_book=in_book and loss < 5 and not missed_mate,
                brilliant=confirmed and offer >= 2 and (played_best or loss <= 0.5) and
                cl.is_brilliant(loss=loss, sacrifice=offer, win_before=win_before, win_after=win_after, gap=gap),
                great=confirmed and played_best and only_move,
                prev_opponent_label=previous_label, win_after=win_after,
                win_best=win_before, missed_mate=missed_mate,
            )
            previous_label = label
            counts[color][label] += 1
            result_moves.append({
                "ply": i, "number": number, "color": color, "san": san, "uci": move.uci(),
                "fen": board.fen(), "label": label, "loss": round(loss, 1),
                "captured": {side: pieces.copy() for side, pieces in captured.items()},
                "best_uci": None if played_best else best_move.uci(),
                "best_san": None if played_best else best_san,
                "best_line": [] if played_best else variation["moves"],
                "variants": [{**line.variants[0], "eval_text": line.text, "depth": line.depth}
                             for line in lines[:multipv]],
                "opening": opening if in_book else None,
                "missed_mate": missed_mate, "only_move": confirmed and only_move,
                "forced_move": forced, "exercise_moves": exercise_moves,
                "patterns": played_patterns, "best_patterns": best_patterns,
                "sacrifice": offer if label == cl.BRILLIANT else 0,
                "played_line": played.variants[0]["moves"],
            })
            if progress:
                progress(i, len(moves) + 1)
        evaluations.append(_evaluate(engine, board, depth, 1, cancel)[0])
    if progress:
        progress(len(moves) + 1, len(moves) + 1)

    for row, after in zip(result_moves, evaluations[1:]):
        row.update(eval_text=after.text, white_win_pct=round(after.white_win_pct, 1))
    accuracy = cl.game_accuracy([ev.white_win_pct for ev in evaluations], first_color, losses=losses)
    headers = {key: game.headers[key] for key in HEADER_KEYS if key in game.headers}
    opening = next((row["opening"] for row in reversed(result_moves) if row["opening"]), None)
    return {
        "headers": headers, "opening": opening or opening_from_headers(dict(game.headers)),
        "start_fen": start_fen, "start_eval": {
            "eval_text": evaluations[0].text, "white_win_pct": round(evaluations[0].white_win_pct, 1),
        },
        "moves": result_moves, "warnings": [],
        "summary": {c: {"accuracy": accuracy[c], "counts": counts[c]} for c in counts},
    }
