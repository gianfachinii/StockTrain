"""Importação serial das APIs públicas de partidas."""

import io
import json
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import chess.pgn

from .analysis import AnalysisError, read_game

LOCK = Lock()
COOLDOWN = {}
CACHE = {}


class ProviderError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def _retry_delay(value: str) -> float:
    if value.isdigit():
        return max(60, int(value))
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return max(60, (date - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return 60


def _fetch(source, url, accept):
    if time.monotonic() < COOLDOWN.get(source, 0):
        raise ProviderError("Limite de requisições atingido. Tente novamente mais tarde.", 429)
    request = Request(url, headers={"Accept": accept, "User-Agent": os.getenv(
        "STOCKTRAIN_USER_AGENT", "StockTrain/1.0 (local chess analysis)")})
    try:
        with urlopen(request, timeout=12) as response:
            data = response.read(8_000_001)
            if len(data) > 8_000_000:
                raise ProviderError("A resposta do provedor excede o tamanho máximo.")
            return data.decode("utf-8")
    except HTTPError as exc:
        if exc.code == 429:
            retry = exc.headers.get("Retry-After", "")
            COOLDOWN[source] = time.monotonic() + _retry_delay(retry)
            raise ProviderError("Limite de requisições atingido. Tente novamente mais tarde.", 429) from exc
        if exc.code == 404:
            raise ProviderError("Usuário ou arquivo de partidas não encontrado.", 404) from exc
        raise ProviderError("O provedor recusou a consulta.") from exc
    except (URLError, TimeoutError, UnicodeError) as exc:
        raise ProviderError("Falha ao consultar o provedor.") from exc


def recent_games(source, username):
    if source not in {"lichess", "chesscom"} or not re.fullmatch(r"[A-Za-z0-9_-]{2,32}", username):
        raise ProviderError("Plataforma ou nome de usuário inválido.", 400)
    username = username.lower()
    cache_key = source, username
    if not LOCK.acquire(blocking=False):
        raise ProviderError("Uma importação está em andamento. Tente novamente em instantes.", 503)
    try:
        cached = CACHE.get(cache_key)
        if cached and time.monotonic() - cached[0] < 120:
            return cached[1]
        games = []
        if source == "lichess":
            body = _fetch(source, f"https://lichess.org/api/games/user/{username}?max=20&variant=standard&clocks=false",
                          "application/x-chess-pgn")
            stream = io.StringIO(body)
            while len(games) < 20 and (game := chess.pgn.read_game(stream)) is not None:
                if not game.errors:
                    _append(games, str(game))
        else:
            base = f"https://api.chess.com/pub/player/{username}/games"
            archives = json.loads(_fetch(source, base + "/archives", "application/json"))["archives"]
            for archive in reversed(archives[-3:]):
                month = archive.rsplit("/", 2)[-2:]
                if len(month) != 2 or not re.fullmatch(r"\d{4}/\d{2}", "/".join(month)):
                    continue
                batch = json.loads(_fetch(source, base + "/" + "/".join(month), "application/json"))
                for game in sorted(batch["games"], key=lambda item: item.get("end_time", 0), reverse=True):
                    if game.get("rules") == "chess" and game.get("pgn"):
                        _append(games, game["pgn"])
                    if len(games) >= 20:
                        break
                if len(games) >= 20:
                    break
        if len(CACHE) >= 32:
            CACHE.pop(next(iter(CACHE)))
        CACHE[cache_key] = time.monotonic(), games
        return games
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderError("O provedor retornou dados inválidos.") from exc
    finally:
        LOCK.release()


def _append(games, pgn):
    try:
        game, _ = read_game(pgn)
    except AnalysisError:
        return
    games.append({"pgn": pgn, "headers": dict(game.headers)})
