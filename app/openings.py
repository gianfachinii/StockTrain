"""Livro de aberturas simplificado: reconhece lances de "teoria" e o nome da abertura.

Não é um banco de dados completo como o do chess.com. É uma lista curta das
aberturas mais comuns. Para ampliar, basta acrescentar linhas em LINES:
cada linha é (nome, lances em notação SAN separados por espaço).
Linhas com lance inválido são ignoradas sem quebrar o programa.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Optional

LINES: list[tuple[str, str]] = [
    # --- Primeiros lances ---
    ("Abertura do Peão do Rei", "e4"),
    ("Abertura do Peão da Dama", "d4"),
    ("Abertura Inglesa", "c4"),
    ("Abertura Réti", "Nf3"),
    ("Abertura Bird", "f4"),
    ("Abertura Larsen", "b3"),
    # --- 1.e4 e5 ---
    ("Jogo Aberto", "e4 e5"),
    ("Abertura do Bispo", "e4 e5 Bc4"),
    ("Abertura Vienense", "e4 e5 Nc3"),
    ("Gambito do Rei", "e4 e5 f4"),
    ("Gambito do Rei Aceito", "e4 e5 f4 exf4"),
    ("Gambito do Rei Recusado", "e4 e5 f4 Bc5"),
    ("Abertura Ponziani", "e4 e5 Nf3 Nc6 c3"),
    ("Defesa Philidor", "e4 e5 Nf3 d6"),
    ("Defesa Philidor: Variante Principal", "e4 e5 Nf3 d6 d4 exd4 Nxd4 Nf6 Nc3 Be7"),
    ("Defesa Philidor: Ataque Central", "e4 e5 Nf3 d6 d4"),
    ("Defesa Petrov", "e4 e5 Nf3 Nf6"),
    ("Defesa Petrov: Variante Clássica", "e4 e5 Nf3 Nf6 Nxe5 d6 Nf3 Nxe4 d4 d5"),
    ("Jogo dos Quatro Cavalos", "e4 e5 Nf3 Nc6 Nc3 Nf6"),
    ("Quatro Cavalos: Variante Espanhola", "e4 e5 Nf3 Nc6 Nc3 Nf6 Bb5"),
    ("Jogo Escocês", "e4 e5 Nf3 Nc6 d4"),
    ("Jogo Escocês: Variante Clássica", "e4 e5 Nf3 Nc6 d4 exd4 Nxd4"),
    ("Gambito Escocês", "e4 e5 Nf3 Nc6 d4 exd4 Bc4"),
    ("Abertura Italiana", "e4 e5 Nf3 Nc6 Bc4"),
    ("Jogo Italiano: Giuoco Piano", "e4 e5 Nf3 Nc6 Bc4 Bc5"),
    ("Giuoco Piano: Variante Clássica", "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4+"),
    ("Giuoco Pianissimo", "e4 e5 Nf3 Nc6 Bc4 Bc5 d3 Nf6"),
    ("Gambito Evans", "e4 e5 Nf3 Nc6 Bc4 Bc5 b4 Bxb4 c3"),
    ("Defesa dos Dois Cavalos", "e4 e5 Nf3 Nc6 Bc4 Nf6"),
    ("Dois Cavalos: Ataque Ng5", "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5 Na5"),
    ("Ruy Lopez", "e4 e5 Nf3 Nc6 Bb5"),
    ("Ruy Lopez: Defesa Morphy", "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6"),
    ("Ruy Lopez: Variante Fechada",
     "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O"),
    ("Ruy Lopez: Defesa Berlim", "e4 e5 Nf3 Nc6 Bb5 Nf6"),
    ("Ruy Lopez: Berlim, Muralha",
     "e4 e5 Nf3 Nc6 Bb5 Nf6 O-O Nxe4 d4 Nd6 Bxc6 dxc6 dxe5 Nf5 Qxd8+ Kxd8"),
    ("Ruy Lopez: Variante da Troca", "e4 e5 Nf3 Nc6 Bb5 a6 Bxc6 dxc6"),
    # --- Siciliana ---
    ("Defesa Siciliana", "e4 c5"),
    ("Siciliana: Variante Aberta", "e4 c5 Nf3 d6 d4 cxd4 Nxd4"),
    ("Siciliana: Najdorf", "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6"),
    ("Siciliana: Dragão", "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6"),
    ("Siciliana: Scheveningen", "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 e6"),
    ("Siciliana: Sveshnikov", "e4 c5 Nf3 Nc6 d4 cxd4 Nxd4 Nf6 Nc3 e5"),
    ("Siciliana: Taimanov / Paulsen", "e4 c5 Nf3 e6 d4 cxd4 Nxd4"),
    ("Siciliana: Variante Fechada", "e4 c5 Nc3"),
    ("Siciliana: Alapin", "e4 c5 c3"),
    ("Siciliana: Rossolimo", "e4 c5 Nf3 Nc6 Bb5"),
    ("Siciliana: Variante de Moscou", "e4 c5 Nf3 d6 Bb5+"),
    # --- Francesa, Caro-Kann e outras defesas ---
    ("Defesa Francesa", "e4 e6"),
    ("Francesa: Variante do Avanço", "e4 e6 d4 d5 e5"),
    ("Francesa: Winawer", "e4 e6 d4 d5 Nc3 Bb4"),
    ("Francesa: Tarrasch", "e4 e6 d4 d5 Nd2"),
    ("Francesa: Variante da Troca", "e4 e6 d4 d5 exd5 exd5"),
    ("Francesa: Variante Clássica", "e4 e6 d4 d5 Nc3 Nf6"),
    ("Defesa Caro-Kann", "e4 c6"),
    ("Caro-Kann: Variante do Avanço", "e4 c6 d4 d5 e5"),
    ("Caro-Kann: Variante Clássica", "e4 c6 d4 d5 Nc3 dxe4 Nxe4 Bf5"),
    ("Caro-Kann: Variante da Troca", "e4 c6 d4 d5 exd5 cxd5"),
    ("Caro-Kann: Ataque Panov", "e4 c6 d4 d5 exd5 cxd5 c4"),
    ("Defesa Escandinava", "e4 d5"),
    ("Escandinava: Dama Central", "e4 d5 exd5 Qxd5 Nc3 Qa5"),
    ("Escandinava: Variante Moderna", "e4 d5 exd5 Nf6"),
    ("Defesa Alekhine", "e4 Nf6 e5 Nd5"),
    ("Defesa Pirc", "e4 d6 d4 Nf6 Nc3 g6"),
    ("Defesa Moderna", "e4 g6"),
    # --- 1.d4 ---
    ("Gambito da Dama", "d4 d5 c4"),
    ("Gambito da Dama Aceito", "d4 d5 c4 dxc4"),
    ("Gambito da Dama Recusado", "d4 d5 c4 e6"),
    ("Defesa Eslava", "d4 d5 c4 c6"),
    ("Sistema Londres", "d4 d5 Bf4"),
    ("Sistema Londres", "d4 d5 Nf3 Nf6 Bf4"),
    ("Sistema Londres", "d4 Nf6 Bf4"),
    ("Sistema Colle", "d4 d5 Nf3 Nf6 e3"),
    ("Defesa Índia do Rei", "d4 Nf6 c4 g6"),
    ("Índia do Rei: Variante Clássica",
     "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O Be2 e5"),
    ("Defesa Nimzo-Índia", "d4 Nf6 c4 e6 Nc3 Bb4"),
    ("Defesa Índia da Dama", "d4 Nf6 c4 e6 Nf3 b6"),
    ("Abertura Catalã", "d4 Nf6 c4 e6 g3"),
    ("Defesa Grünfeld", "d4 Nf6 c4 g6 Nc3 d5"),
    ("Defesa Benoni", "d4 Nf6 c4 c5 d5"),
    ("Ataque Trompowsky", "d4 Nf6 Bg5"),
    ("Defesa Holandesa", "d4 f5"),
    # --- Flancos ---
    ("Inglesa: Siciliana Invertida", "c4 e5"),
    ("Inglesa: Variante Simétrica", "c4 c5"),
    ("Réti: Gambito da Dama", "Nf3 d5 c4"),
    ("Réti: Fianchetto", "Nf3 d5 g3"),
]


@lru_cache(maxsize=1)
def load_book() -> dict[str, Optional[str]]:
    """Monta o livro: posição (EPD) -> nome da abertura.

    Cada posição que aparece em alguma linha conta como "teoria". O nome vem
    da linha mais específica que termina nessa posição (ou da anterior).
    """
    import chess  # import aqui dentro: o resto do arquivo não precisa do python-chess

    terminal: dict[str, str] = {}
    walks: list[list[str]] = []
    for name, line in LINES:
        board = chess.Board()
        keys: list[str] = []
        try:
            for san in line.split():
                board.push_san(san)
                keys.append(board.epd())
        except ValueError:  # lance inválido nessa linha: ignora a linha toda
            continue
        terminal.setdefault(keys[-1], name)
        walks.append(keys)

    book: dict[str, Optional[str]] = {}
    for keys in walks:
        carry: Optional[str] = None
        for key in keys:
            carry = terminal.get(key, carry)
            if book.get(key) is None:
                book[key] = carry
    return book


def opening_from_headers(headers: dict) -> Optional[str]:
    """Tenta achar o nome da abertura nos cabeçalhos do PGN (Lichess e chess.com)."""
    nome = (headers.get("Opening") or "").strip()
    if nome and nome != "?":
        return nome
    url = headers.get("ECOUrl") or ""
    if "/openings/" in url:
        slug = url.split("/openings/", 1)[1].split("?", 1)[0].strip("/")
        palavras = []
        for parte in slug.split("-"):
            if re.match(r"^\d+\.", parte):
                break  # daqui em diante são lances (ex.: 6.Be3)
            palavras.append(parte.rstrip("."))
            if parte.endswith("..."):
                break  # o chess.com corta nomes longos com "..."
        if palavras:
            return " ".join(palavras)
    return None
