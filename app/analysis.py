"""Núcleo da análise: lê um PGN e avalia cada lance com o Stockfish.

Passo a passo:
1. Percorre a partida lance a lance (python-chess) e guarda cada posição.
2. Pede ao Stockfish a avaliação de cada posição (as 2 melhores linhas).
3. Compara a avaliação ANTES e DEPOIS de cada lance: a queda na chance de
   vitória de quem jogou diz o quão ruim foi o lance.
4. Detecta sacrifícios (para "Brilhante"), lances únicos (para "Ótimo") e lances
   de teoria (livro de aberturas).
5. As regras de classificação ficam em classify.py.
"""

from __future__ import annotations

import io
import os
import shutil
from dataclasses import dataclass, field
from typing import Callable, Optional

import chess
import chess.engine
import chess.pgn

from . import classify as cl
from .openings import load_book, opening_from_headers

MATE_SCORE = 10000   # valor (em centipeões) usado para representar "mate"
MAX_PLIES = 400      # limite de lances por partida, para não travar o servidor
MULTIPV = 2          # quantas linhas o Stockfish calcula (precisamos da 2ª p/ "Ótimo")
PV_PLIES = 5         # quantos lances da linha sugerida mostramos

# Cabeçalhos do PGN que a tela usa
HEADER_KEYS = ("White", "Black", "WhiteElo", "BlackElo", "Result", "Date",
               "Event", "TimeControl", "Termination", "ECO")

ProgressCallback = Callable[[int, int], None]


class AnalysisError(Exception):
    """Erro "esperado" (PGN inválido, engine não encontrada...).

    A API converte isso em uma resposta HTTP 400 com a mensagem.
    """


# ---------------------------------------------------------------------------
# Material e troca de peças (SEE = static exchange evaluation)
# ---------------------------------------------------------------------------

PIECE_VALUE = {
    chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0,
}
# Ordem para escolher quem captura primeiro: sempre a peça de menor valor.
CAPTURE_ORDER = {
    chess.PAWN: 1, chess.KNIGHT: 2, chess.BISHOP: 3,
    chess.ROOK: 4, chess.QUEEN: 5, chess.KING: 6,
}


def _see(board: chess.Board, square: int, by_color: bool) -> int:
    """Quanto material `by_color` ganha, no máximo, capturando na casa `square`.

    Simula a sequência de capturas e recapturas naquela casa, sempre com a peça
    de menor valor, e cada lado para quando não compensa continuar.
    Retorna 0 se não há captura vantajosa.
    """
    target = board.piece_at(square)
    if target is None or target.color == by_color:
        return 0
    attackers = board.attackers(by_color, square)
    if not attackers:
        return 0

    from_square = min(attackers, key=lambda s: CAPTURE_ORDER[board.piece_type_at(s)])
    attacker = board.piece_at(from_square)

    after = board.copy(stack=False)
    after.remove_piece_at(from_square)
    after.set_piece_at(square, attacker)

    # O rei não pode capturar uma peça que continua protegida.
    if attacker.piece_type == chess.KING and after.attackers(not by_color, square):
        return 0

    gain = PIECE_VALUE[target.piece_type] - _see(after, square, not by_color)
    return max(0, gain)


def _captured_value(board: chess.Board, move: chess.Move) -> int:
    """Valor da peça capturada por `move` (calculado ANTES de jogar o lance)."""
    if board.is_en_passant(move):
        return PIECE_VALUE[chess.PAWN]
    victim = board.piece_at(move.to_square)
    return PIECE_VALUE[victim.piece_type] if victim else 0


def _sacrifice_value(before: chess.Board, move: chess.Move, after: chess.Board) -> int:
    """Material que o lance entrega de graça (0 se não houve sacrifício).

    Olha as peças de quem jogou que ficaram ameaçadas DEPOIS do lance e que não
    estavam ameaçadas antes. O valor é o que o adversário ganharia capturando
    (já contando as recapturas) menos o que o próprio lance capturou.
    """
    if after.is_checkmate():
        return 0
    mover = before.turn
    opponent = not mover
    captured = _captured_value(before, move)

    worst = 0
    for square in chess.scan_forward(after.occupied_co[mover]):
        piece = after.piece_at(square)
        if piece is None or piece.piece_type == chess.KING:
            continue
        loss_after = _see(after, square, opponent)
        if loss_after <= 0:
            continue
        if square == move.to_square:
            exposed = loss_after  # a peça que se mexeu: não estava ali antes
        else:
            exposed = loss_after - _see(before, square, opponent)
        worst = max(worst, exposed)
    return max(0, worst - captured)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

@dataclass
class Evaluation:
    """Avaliação de UMA posição, sempre do ponto de vista das brancas."""

    cp: int                           # centipeões (positivo = brancas melhor)
    mate: Optional[int]               # lances até o mate (positivo = brancas dão mate)
    best_uci: Optional[str] = None    # melhor lance da engine (ex.: "e2e4")
    best_san: Optional[str] = None    # o mesmo lance em notação normal (ex.: "e4")
    pv_san: list[str] = field(default_factory=list)  # linha sugerida pela engine
    second_cp: Optional[int] = None   # avaliação da 2ª melhor linha (p/ "Ótimo")
    drawn: bool = False               # partida terminou empatada nesta posição

    @property
    def white_win_pct(self) -> float:
        return cl.win_percent(self.cp)

    @property
    def text(self) -> str:
        if self.drawn:
            return "½-½"
        if self.mate is not None:
            if self.mate == 0:  # xeque-mate já aconteceu no tabuleiro
                return "1-0" if self.cp > 0 else "0-1"
            return f"M{self.mate}" if self.mate > 0 else f"-M{abs(self.mate)}"
        return f"{self.cp / 100:+.2f}"


def _pv_to_san(board: chess.Board, pv: list[chess.Move], limit: int) -> list[str]:
    temp = board.copy(stack=False)
    out: list[str] = []
    for move in pv[:limit]:
        out.append(temp.san(move))
        temp.push(move)
    return out


def _evaluate(engine: chess.engine.SimpleEngine, board: chess.Board,
              limit: chess.engine.Limit) -> Evaluation:
    """Pede à engine a avaliação da posição atual do tabuleiro."""
    if board.is_game_over():
        outcome = board.outcome()
        if outcome is None or outcome.winner is None:  # empate
            return Evaluation(0, None, drawn=True)
        cp = MATE_SCORE if outcome.winner == chess.WHITE else -MATE_SCORE
        return Evaluation(cp, 0)

    infos = engine.analyse(board, limit, multipv=MULTIPV)
    if isinstance(infos, dict):
        infos = [infos]
    main = infos[0]
    score = main["score"].white()  # sempre do ponto de vista das brancas
    pv = list(main.get("pv") or [])
    second_cp = None
    if len(infos) > 1:
        second_cp = infos[1]["score"].white().score(mate_score=MATE_SCORE)

    return Evaluation(
        cp=score.score(mate_score=MATE_SCORE),
        mate=score.mate(),
        best_uci=pv[0].uci() if pv else None,
        best_san=board.san(pv[0]) if pv else None,
        pv_san=_pv_to_san(board, pv, PV_PLIES),
        second_cp=second_cp,
    )


def _open_engine(engine_path: Optional[str]) -> chess.engine.SimpleEngine:
    path = engine_path or os.environ.get("STOCKFISH_PATH") or shutil.which("stockfish")
    if not path:
        raise AnalysisError(
            "Stockfish não encontrado. Instale-o ou defina a variável STOCKFISH_PATH."
        )
    try:
        engine = chess.engine.SimpleEngine.popen_uci(path)
    except (OSError, chess.engine.EngineError) as erro:
        raise AnalysisError(f"Não consegui iniciar o Stockfish em '{path}': {erro}")

    # Usa mais de um núcleo do processador, se a engine aceitar essas opções.
    try:
        engine.configure({"Threads": max(1, min(4, os.cpu_count() or 1)), "Hash": 128})
    except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
        pass
    return engine


# ---------------------------------------------------------------------------
# Leitura do PGN
# ---------------------------------------------------------------------------

def read_game(pgn_text: str) -> tuple[chess.pgn.Game, list[chess.Move]]:
    """Lê o PGN e devolve a partida e a lista de lances da linha principal."""
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        raise AnalysisError("Não consegui ler esse PGN.")
    moves = list(game.mainline_moves())
    if not moves:
        raise AnalysisError("Essa partida não tem nenhum lance (ou o PGN está inválido).")
    if len(moves) > MAX_PLIES:
        raise AnalysisError(f"Partida muito longa (máximo de {MAX_PLIES} lances).")
    return game, moves


def count_plies(pgn_text: str) -> int:
    """Quantos lances (de cada lado, somados) a partida tem. Valida o PGN."""
    return len(read_game(pgn_text)[1])


def _safe_book() -> dict:
    try:
        return load_book()
    except Exception:  # o livro é um extra: se falhar, segue sem teoria
        return {}


# ---------------------------------------------------------------------------
# Análise completa
# ---------------------------------------------------------------------------

def analyze_pgn(pgn_text: str, depth: int = 14, engine_path: Optional[str] = None,
                progress: Optional[ProgressCallback] = None) -> dict:
    """Analisa uma partida inteira e devolve um dicionário pronto para virar JSON."""
    game, moves = read_game(pgn_text)
    total = len(moves) + 1  # uma avaliação por posição (inicial + depois de cada lance)

    def report(done: int) -> None:
        if progress:
            progress(done, total)

    limit = chess.engine.Limit(depth=depth)
    board = game.board()
    start_fen = board.fen()
    first_color = "white" if board.turn == chess.WHITE else "black"
    book = _safe_book()
    in_book = True

    played: list[dict] = []        # dados de cada lance jogado
    evals: list[Evaluation] = []   # evals[i] = posição ANTES do lance i; o último = posição final

    with _open_engine(engine_path) as engine:
        evals.append(_evaluate(engine, board, limit))
        report(1)
        for idx, move in enumerate(moves):
            before_board = board.copy(stack=False)
            color = "white" if board.turn == chess.WHITE else "black"
            number = board.fullmove_number
            san = board.san(move)  # precisa ser calculado ANTES de jogar o lance
            board.push(move)

            key = board.epd()
            in_book = in_book and key in book  # só é teoria enquanto não sair do livro
            played.append({
                "color": color, "number": number, "san": san,
                "uci": move.uci(), "fen": board.fen(),
                "book": in_book,
                "opening": book.get(key) if in_book else None,
                "sacrifice": 0 if in_book else _sacrifice_value(before_board, move, board),
            })
            evals.append(_evaluate(engine, board, limit))
            report(idx + 2)

    # --- Compara "antes" e "depois" de cada lance ---
    counts = {c: {nome: 0 for nome in cl.LABEL_ORDER} for c in ("white", "black")}
    last_label = {"white": None, "black": None}
    result_moves = []

    for i, lance in enumerate(played):
        before, after = evals[i], evals[i + 1]
        color = lance["color"]
        sign = 1 if color == "white" else -1  # vira para o ponto de vista de quem jogou

        win_before = cl.win_percent(sign * before.cp)
        win_after = cl.win_percent(sign * after.cp)
        loss = max(0.0, win_before - win_after)
        played_best = lance["uci"] == before.best_uci

        win_second = None
        if before.second_cp is not None:
            win_second = cl.win_percent(sign * before.second_cp)
        gap = (win_before - win_second) if win_second is not None else 0.0

        label = cl.classify_move(
            loss=loss,
            played_best=played_best,
            in_book=lance["book"],
            brilliant=cl.is_brilliant(
                loss=loss, sacrifice=lance["sacrifice"],
                win_before=win_before, win_after=win_after, gap=gap,
            ) and not lance["book"],
            great=cl.is_great(
                played_best=played_best, win_best=win_before, win_second=win_second,
            ),
            prev_opponent_label=last_label["black" if color == "white" else "white"],
            win_after=win_after,
        )
        last_label[color] = label
        counts[color][label] += 1

        result_moves.append({
            "ply": i + 1,
            "number": lance["number"],
            "color": color,
            "san": lance["san"],
            "uci": lance["uci"],
            "fen": lance["fen"],
            "eval_text": after.text,
            "white_win_pct": round(after.white_win_pct, 1),
            "label": label,
            "loss": round(loss, 1),
            # só sugerimos outra jogada quando não foi a que a engine preferia
            "best_uci": None if played_best else before.best_uci,
            "best_san": None if played_best else before.best_san,
            "best_line": [] if played_best else before.pv_san,
            "opening": lance["opening"],
        })

    accuracy = cl.game_accuracy([e.white_win_pct for e in evals], first_color)
    summary = {c: {"accuracy": accuracy[c], "counts": counts[c]} for c in ("white", "black")}

    headers = {k: game.headers[k] for k in HEADER_KEYS if k in game.headers}
    opening = next((m["opening"] for m in reversed(result_moves) if m["opening"]), None)
    opening = opening or opening_from_headers(dict(game.headers))

    warnings = []
    if game.errors:
        warnings.append("O PGN tem um lance inválido; analisei só até onde ele era válido.")

    return {
        "headers": headers,
        "opening": opening,
        "start_fen": start_fen,
        "start_eval": {
            "eval_text": evals[0].text,
            "white_win_pct": round(evals[0].white_win_pct, 1),
        },
        "moves": result_moves,
        "summary": summary,
        "warnings": warnings,
    }
