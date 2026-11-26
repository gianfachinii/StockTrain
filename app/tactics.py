"""Táticas verificadas por lances legais, trocas e variantes da engine."""

import chess

VALUE = dict(enumerate((0, 1, 3, 3, 5, 9, 0)))


def capture_value(board: chess.Board, move: chess.Move) -> int:
    victim = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
    promotion = VALUE[move.promotion] - 1 if move.promotion else 0
    return VALUE.get(victim, 0) + promotion


def see(board: chess.Board, square: int, color: chess.Color) -> int:
    position = board.copy(stack=False)
    if position.turn != color:
        position.turn = color
        position.ep_square = None
    return _exchange(position, square)


def _exchange(board: chess.Board, square: int) -> int:
    gains = [0]
    for move in list(board.generate_legal_captures(to_mask=chess.BB_SQUARES[square])):
        gain = capture_value(board, move)
        board.push(move)
        try:
            gains.append(gain - _exchange(board, square))
        finally:
            board.pop()
    return max(gains)


def sacrifice(board: chess.Board, move: chess.Move, reply: str | None) -> int:
    if not reply:
        return 0
    after = board.copy(stack=False)
    after.push(move)
    response = after.parse_uci(reply)
    if not after.is_capture(response):
        return 0
    square = response.to_square
    gain = capture_value(after, response)
    after.push(response)
    net = gain - see(after, square, board.turn)
    original = move.from_square if square == move.to_square else square
    return max(0, net - see(board, original, not board.turn) - capture_value(board, move))


def patterns(board: chess.Board, move: chess.Move, continuation: list[str]) -> list[str]:
    after = board.copy(stack=False)
    after.push(move)
    color = board.turn
    attacker = move.to_square
    targets = after.attacks(attacker) & after.occupied_co[not color]
    valuable = {s for s in targets if after.piece_type_at(s) == chess.KING
                or see(after, s, color) >= 3}
    found = []
    if not after.is_pinned(color, attacker) and len(valuable) >= 2:
        found.append("Garfo")
    for square in chess.scan_forward(after.occupied_co[not color]):
        if after.is_pinned(not color, square) and not board.is_pinned(not color, square):
            found.append("Cravada absoluta")
            break
    king = after.king(not color)
    if king is not None and any(s != attacker and s not in board.attackers(color, king)
                                for s in after.attackers(color, king)):
        found.append("Xeque descoberto")
    if len(continuation) >= 2:
        reply = after.parse_uci(continuation[0])
        after.push(reply)
        follow = after.parse_uci(continuation[1])
        if after.is_capture(follow):
            victim = follow.to_square
            revealed = follow.from_square
            if (revealed != attacker and after.piece_type_at(revealed) in (chess.BISHOP, chess.ROOK, chess.QUEEN)
                    and board.piece_at(victim) == after.piece_at(victim)
                    and chess.between(revealed, victim) & chess.BB_SQUARES[move.from_square]
                    and revealed not in board.attackers(color, victim)
                    and capture_value(after, follow) >= 3):
                found.append("Ataque descoberto")
            if (follow.from_square == attacker and king in targets
                    and reply.from_square == king and chess.between(attacker, victim) & chess.BB_SQUARES[king]):
                found.append("Espeto")
            if not after.attackers(not color, victim) and capture_value(after, follow) >= 3:
                found.append("Captura de peça desprotegida")
    return found
