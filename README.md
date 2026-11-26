# StockTrain

Analisador e treinador local de xadrez padrão. O Stockfish avalia as partidas, o python-chess valida as posições e o FastAPI serve a interface e a API. Partidas, análises e tentativas ficam em um banco SQLite local.

## Executar no Windows

Requer Python 3.10 ou superior e um [executável do Stockfish](https://stockfishchess.org/download/) compatível com seu computador. Abra o PowerShell na pasta do projeto.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:STOCKFISH_PATH = 'C:\caminho\stockfish.exe'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Abra [StockTrain](http://127.0.0.1:8000). A [documentação da API](http://127.0.0.1:8000/docs) fica disponível durante a execução. No Linux ou macOS, use `python3 -m venv .venv`, `.venv/bin/python` e `export STOCKFISH_PATH=/caminho/stockfish`. Quando `stockfish` estiver no PATH, a variável é opcional.

| Configuração | Padrão | Efeito |
|---|---|---|
| `STOCKFISH_PATH` | Busca no PATH | Caminho do executável |
| `STOCKTRAIN_THREADS` | 2 | Threads do motor, de 1 a 32 |
| `STOCKTRAIN_HASH_MB` | 128 | Memória da tabela hash em MiB, de 16 a 2048 |
| `STOCKTRAIN_DB` | `stocktrain.sqlite3` | Caminho do banco local |
| `STOCKTRAIN_USER_AGENT` | Identificação StockTrain | Permite informar contato para as integrações |

Execute com um processo Uvicorn para manter uma única fila. A fila aceita até oito análises em andamento, contando as que ainda esperam pelo motor. Cancelar interrompe a busca UCI ativa e descarta o resultado parcial.

## Analisar e treinar

1. Cole um PGN ou procure partidas públicas recentes pelo nome de usuário do Chess.com ou do Lichess. Selecione uma partida para preencher o PGN.
2. Escolha profundidade e número de variantes. Com profundidade adaptativa, posições com poucas respostas ou em xeque podem começar dois níveis abaixo. Perdas relevantes, diferença grande entre as primeiras variantes, mates e ofertas de material podem disparar uma nova busca três níveis acima da base.
3. Navegue pelos lances com o teclado, pelos botões ou pelo gráfico. Selecione uma peça e um destino legal para explorar uma linha. Clique em uma variante do motor para reproduzi-la e use **Voltar à partida** para retornar.
4. Em um erro com alternativa calculada, use **Refazer lance**. O treinador aceita mates imediatos e alternativas que atingiram avaliação semelhante à melhor variante calculada. O painel **Evolução do jogador** mostra acertos, erros por tema, posições para refazer e a série de precisão pelo nome gravado no PGN.
5. Reabra análises na seção **Histórico local**. A mesma partida e configuração reutilizam uma análise concluída. Análises com perfis diferentes aparecem separadamente.

A precisão usa perdas em uma escala derivada de centipeões e combina médias ponderada e harmônica. O Stockfish avalia o lance jogado e a alternativa a partir da mesma posição. As classificações preservam os nomes do projeto, inclusive **Capivarada**, e usam limiares próprios. São sensíveis à profundidade e ao número de variantes. A busca usa um teto de 20 segundos por consulta ao motor.

As explicações se limitam a relações verificáveis no tabuleiro e nas variantes calculadas. O treinador procura garfos, cravadas absolutas, espetos, xeques e ataques descobertos, capturas de peças desprotegidas e perdas de mate. Uma linha jogada manualmente no tabuleiro pode ser explorada com lances legais. Sua avaliação pelo motor exige uma nova análise.

A importação consulta partidas públicas, uma requisição por vez. Em caso de HTTP 429, aguarda pelo menos um minuto antes de consultar o mesmo provedor novamente. Consulte a [API pública do Chess.com](https://support.chess.com/en/articles/9650547-what-is-the-pubapi-and-how-do-i-use-it) e as [orientações da API do Lichess](https://lichess.org/page/api-tips).

## Código e testes

- `app/analysis.py`, `engine.py`, `classify.py`, `tactics.py` e `openings.py` concentram a análise de partidas, a comunicação UCI e as regras de xadrez.
- `app/main.py`, `jobs.py`, `storage.py` e `imports.py` concentram API, fila, SQLite e integrações.
- `static/` contém a interface em HTML, CSS e JavaScript, sem dependências externas.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
node --check static/app.js
node --check static/workspace.js
```

Os testes UCI reais usam `STOCKFISH_PATH`. Se o executável estiver ausente do PATH e a variável não estiver definida, essa parte da suíte é pulada.
