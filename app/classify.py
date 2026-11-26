"""Regras de classificação dos lances e cálculo de precisão.

Este arquivo NÃO depende do python-chess: recebe só números (chance de vitória,
valores de material...). Por isso é fácil de testar e de ajustar.

Os limites de perda por classificação seguem os que o chess.com publica para o
modelo de "pontos esperados" (excelente até 2%, bom até 5%, imprecisão até 10%,
erro até 20%, acima disso é blunder). Brilhante e Ótimo não têm regra pública,
então aqui estão versões aproximadas (veja is_brilliant e is_great).
A fórmula de precisão é a do Lichess, que é aberta.
"""

from __future__ import annotations

import math

# --- Nomes internos das classificações (a tela traduz para o português) ---
BRILLIANT = "brilliant"      # Brilhante  !!
GREAT = "great"              # Ótimo      !
BEST = "best"                # Melhor
EXCELLENT = "excellent"      # Excelente
GOOD = "good"                # Bom
BOOK = "book"                # Teoria (lance de livro de aberturas)
INACCURACY = "inaccuracy"    # Imprecisão ?!
MISTAKE = "mistake"          # Erro       ?
MISS = "miss"                # Chance perdida
BLUNDER = "blunder"          # Capivarada ??

LABEL_ORDER = [
    BRILLIANT, GREAT, BEST, EXCELLENT, GOOD, BOOK,
    INACCURACY, MISTAKE, MISS, BLUNDER,
]

# --- Limites (em pontos percentuais de chance de vitória perdidos) ---
BEST_TOLERANCE = 0.3     # perdeu menos que isso: conta como "melhor"
EXCELLENT_MAX = 2.0
GOOD_MAX = 5.0
INACCURACY_MAX = 10.0
MISTAKE_MAX = 20.0       # a partir daqui é blunder

# Ótimo: a melhor jogada era bem melhor que a segunda opção
GREAT_GAP = 12.0         # diferença mínima de chance de vitória entre 1ª e 2ª linha
GREAT_MIN_WIN = 25.0     # não vale "ótimo" em posição já perdida
GREAT_MAX_WIN = 97.0     # nem em posição já ganha

# Brilhante: sacrifício de material que continua sendo (quase) o melhor lance
BRILLIANT_MIN_SACRIFICE = 2   # pontos de material (3 = uma peça menor)
BRILLIANT_MAX_LOSS = 2.0
BRILLIANT_MIN_WIN_AFTER = 40.0
BRILLIANT_MAX_WIN_BEFORE = 90.0   # se já estava ganhando, só vale se era lance único

# Chance perdida: o adversário errou e você não aproveitou
MISS_MIN_LOSS = 8.0
MISS_MAX_WIN_AFTER = 70.0


def win_percent(cp: float) -> float:
    """Converte centipeões (visão de quem joga) em chance de vitória, de 0 a 100."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * max(-10000, min(10000, cp)))) - 1)


def move_accuracy(loss: float) -> float:
    """Precisão de um lance (0 a 100) a partir da perda de chance de vitória."""
    loss = max(0.0, loss)
    acc = 103.1668 * math.exp(-0.04354 * loss) - 3.1669 + 1  # +1 = bônus de incerteza
    return max(0.0, min(100.0, acc))


def is_great(*, played_best: bool, win_best: float, win_second: float | None) -> bool:
    """Ótimo: jogou o melhor lance e a segunda melhor opção era bem pior."""
    if not played_best or win_second is None:
        return False
    if not (GREAT_MIN_WIN <= win_best <= GREAT_MAX_WIN):
        return False
    return (win_best - win_second) >= GREAT_GAP


def is_brilliant(*, loss: float, sacrifice: float, win_before: float,
                 win_after: float, gap: float = 0.0) -> bool:
    """Brilhante: sacrificou material de verdade e o lance continua sendo ótimo.

    `sacrifice` = material que a peça sacrificada perde líquido (ver analysis.py).
    `gap` = vantagem do melhor lance sobre a 2ª opção (para posições já ganhas).
    """
    if sacrifice < BRILLIANT_MIN_SACRIFICE:
        return False
    if loss > BRILLIANT_MAX_LOSS:
        return False
    if win_after < BRILLIANT_MIN_WIN_AFTER:
        return False
    if win_before >= BRILLIANT_MAX_WIN_BEFORE and gap < GREAT_GAP:
        return False
    return True


def classify_move(*, loss: float, played_best: bool, in_book: bool = False,
                  brilliant: bool = False, great: bool = False,
                  prev_opponent_label: str | None = None,
                  win_after: float = 50.0, win_best: float = 100.0,
                  missed_mate: bool = False) -> str:
    """Escolhe a classificação final de um lance (a ordem das regras importa)."""
    if missed_mate:
        return MISS
    if in_book:
        return BOOK
    if brilliant:
        return BRILLIANT
    if great:
        return GREAT
    if played_best or loss < BEST_TOLERANCE:
        return BEST
    if loss < EXCELLENT_MAX:
        return EXCELLENT
    if loss < GOOD_MAX:
        return GOOD
    if loss >= MISTAKE_MAX:
        return BLUNDER
    # chance perdida: o adversário errou e você deixou a vantagem escapar
    if (prev_opponent_label in (MISTAKE, MISS, BLUNDER) and win_best >= 70
            and loss >= MISS_MIN_LOSS and win_after < MISS_MAX_WIN_AFTER):
        return MISS
    if loss < INACCURACY_MAX:
        return INACCURACY
    return MISTAKE


def _stdev(values: list[float]) -> float:
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


def game_accuracy(white_win_pcts: list[float], first_color: str = "white", *,
                  losses: list[float] | None = None) -> dict:
    """Precisão de cada jogador na partida (método do Lichess).

    `white_win_pcts` tem n+1 valores: a posição inicial e a posição depois de
    cada um dos n lances (sempre a chance de vitória das BRANCAS).
    Lances em momentos instáveis da partida pesam mais na média.
    """
    pcts = white_win_pcts
    n = len(pcts) - 1
    if n < 1:
        return {"white": None, "black": None}

    window = min(len(pcts), max(2, min(8, n // 10)))
    windows = [pcts[:window]] * max(0, window - 2)
    windows += [pcts[i:i + window] for i in range(len(pcts) - window + 1)]
    weights = [min(12.0, max(0.5, _stdev(w))) for w in windows]

    other = "black" if first_color == "white" else "white"
    accs: dict[str, list[tuple[float, float]]] = {"white": [], "black": []}
    for i in range(n):
        color = first_color if i % 2 == 0 else other
        before, after = pcts[i], pcts[i + 1]
        if color == "black":
            before, after = 100 - before, 100 - after
        accs[color].append((move_accuracy(losses[i] if losses is not None else before - after), weights[i]))

    result = {}
    for color, pares in accs.items():
        if not pares:
            result[color] = None
            continue
        weighted = sum(a * w for a, w in pares) / sum(w for _, w in pares)
        harmonic = len(pares) / sum(1 / max(a, 1.0) for a, _ in pares)
        result[color] = round((weighted + harmonic) / 2, 1)
    return result
