"""Testes das regras de classificação. Rode com:  python -m pytest

Não precisam de Stockfish nem de python-chess.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import classify as cl  # noqa: E402
from app.openings import opening_from_headers  # noqa: E402


def test_win_percent_basico():
    assert abs(cl.win_percent(0) - 50) < 1e-9
    assert cl.win_percent(300) > 70
    assert cl.win_percent(-300) < 30
    assert cl.win_percent(10000) > 99.9          # mate
    assert abs(cl.win_percent(150) + cl.win_percent(-150) - 100) < 1e-9  # simétrica


def test_precisao_do_lance():
    assert cl.move_accuracy(0) == 100
    assert cl.move_accuracy(-5) == 100            # lance "melhor que o melhor" não passa de 100
    assert cl.move_accuracy(5) > cl.move_accuracy(20) > cl.move_accuracy(50)
    assert cl.move_accuracy(100) >= 0


def test_classificacao_por_perda():
    c = lambda loss, **kw: cl.classify_move(loss=loss, played_best=False, **kw)
    assert c(0.1) == cl.BEST
    assert c(1) == cl.EXCELLENT
    assert c(3) == cl.GOOD
    assert c(7) == cl.INACCURACY
    assert c(15) == cl.MISTAKE
    assert c(25) == cl.BLUNDER


def test_melhor_lance_da_engine_e_sempre_melhor():
    assert cl.classify_move(loss=0, played_best=True) == cl.BEST


def test_teoria_tem_prioridade():
    assert cl.classify_move(loss=30, played_best=False, in_book=True) == cl.BOOK


def test_brilhante_e_otimo_tem_prioridade_sobre_melhor():
    assert cl.classify_move(loss=0, played_best=True, brilliant=True) == cl.BRILLIANT
    assert cl.classify_move(loss=0, played_best=True, great=True) == cl.GREAT
    assert cl.classify_move(loss=0, played_best=True, brilliant=True, great=True) == cl.BRILLIANT


def test_chance_perdida():
    # adversário errou, você deixou a vantagem escapar
    r = cl.classify_move(loss=12, played_best=False, prev_opponent_label=cl.BLUNDER,
                         win_after=55)
    assert r == cl.MISS
    # sem erro do adversário é um erro comum
    assert cl.classify_move(loss=12, played_best=False, prev_opponent_label=cl.GOOD,
                            win_after=55) == cl.MISTAKE
    # continua ganhando com folga: não é "chance perdida"
    assert cl.classify_move(loss=12, played_best=False, prev_opponent_label=cl.BLUNDER,
                            win_after=90) == cl.MISTAKE
    # perdeu tanto que é blunder mesmo
    assert cl.classify_move(loss=40, played_best=False, prev_opponent_label=cl.BLUNDER,
                            win_after=20) == cl.BLUNDER


def test_otimo_exige_lance_unico():
    assert cl.is_great(played_best=True, win_best=60, win_second=40)
    assert not cl.is_great(played_best=True, win_best=60, win_second=55)   # havia alternativa boa
    assert not cl.is_great(played_best=False, win_best=60, win_second=10)  # não jogou o melhor
    assert not cl.is_great(played_best=True, win_best=60, win_second=None)  # só 1 lance legal
    assert not cl.is_great(played_best=True, win_best=99, win_second=50)   # já estava ganho
    assert not cl.is_great(played_best=True, win_best=10, win_second=0)    # já estava perdido


def test_brilhante_exige_sacrificio_real():
    ok = dict(loss=0.5, sacrifice=3, win_before=55, win_after=60)
    assert cl.is_brilliant(**ok)
    assert not cl.is_brilliant(**{**ok, "sacrifice": 1})          # só um peão
    assert not cl.is_brilliant(**{**ok, "loss": 6})                # sacrifício ruim
    assert not cl.is_brilliant(**{**ok, "win_after": 20})          # ficou perdido
    assert not cl.is_brilliant(**{**ok, "win_before": 97})         # já estava ganhando
    assert cl.is_brilliant(**{**ok, "win_before": 97, "gap": 30})  # mas era o único lance


def test_precisao_da_partida():
    # partida perfeita: avaliação estável
    perfeita = [50.0] * 21
    r = cl.game_accuracy(perfeita)
    assert r["white"] == 100 and r["black"] == 100

    # brancas dão uma capivarada no lance 3 (índice 2) e o jogo desaba
    pcts = [50, 51, 50, 15, 14, 14, 13, 13, 12, 12, 12]
    r = cl.game_accuracy([float(p) for p in pcts])
    assert r["white"] < r["black"]
    assert r["white"] < 80

    # sem lances
    assert cl.game_accuracy([50.0]) == {"white": None, "black": None}


def test_precisao_quando_pretas_comecam():
    pcts = [50.0, 50.0, 50.0, 50.0]
    r = cl.game_accuracy(pcts, first_color="black")
    assert r["white"] == 100 and r["black"] == 100


def test_nome_da_abertura_pelos_cabecalhos():
    assert opening_from_headers({"Opening": "Italian Game"}) == "Italian Game"
    url = "https://www.chess.com/openings/Sicilian-Defense-Open-Najdorf-Variation-6.Be3-e5"
    assert opening_from_headers({"ECOUrl": url}) == "Sicilian Defense Open Najdorf Variation"
    assert opening_from_headers({"ECOUrl": "https://www.chess.com/openings/Italian-Game..."}) \
        == "Italian Game"
    assert opening_from_headers({}) is None


def test_todas_as_classificacoes_estao_na_lista():
    for nome in ("BRILLIANT", "GREAT", "BEST", "EXCELLENT", "GOOD", "BOOK",
                 "INACCURACY", "MISTAKE", "MISS", "BLUNDER"):
        assert getattr(cl, nome) in cl.LABEL_ORDER
    assert len(cl.LABEL_ORDER) == len(set(cl.LABEL_ORDER)) == 10
