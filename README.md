# Analisador de Xadrez

Você cola o PGN de uma partida (exportado do chess.com ou Lichess), e o serviço mostra o tabuleiro e avalia cada lance com o Stockfish: avaliação, classificação (melhor, bom, imprecisão, erro, blunder), melhor lance sugerido e precisão de cada jogador.

## Como rodar

1. **Instale o Stockfish**
   - Windows: baixe em https://stockfishchess.org/download/ e anote o caminho do `.exe`.
   - Linux (Debian/Ubuntu): `sudo apt install stockfish`
2. **Crie o ambiente virtual e instale as dependências**
   ```bash
   python -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. **Diga onde está o Stockfish** (pule se `which stockfish` já o encontra)
   ```bash
   export STOCKFISH_PATH=/caminho/para/stockfish     # Windows (PowerShell): $env:STOCKFISH_PATH="C:\caminho\stockfish.exe"
   ```
4. **Suba o servidor**
   ```bash
   uvicorn app.main:app --reload
   ```
5. Abra http://127.0.0.1:8000, cole um PGN e clique em **Analisar**.
   A documentação automática da API fica em http://127.0.0.1:8000/docs.

No chess.com: abra a partida, clique em compartilhar (ícone de seta) e copie o PGN.

## Estrutura

```
app/analysis.py   regra de negócio: lê o PGN, chama o Stockfish, classifica os lances
app/main.py       API FastAPI (POST /api/analyze) e entrega da tela
static/           tela: index.html, app.js, style.css (sem bibliotecas externas)
```

## Para mexer e aprender

- Os limites de imprecisão/erro/blunder estão no topo de `analysis.py`.
- A profundidade (`depth`) controla a qualidade e o tempo: quanto maior, mais lento.
- Os números não vão bater exatamente com os do chess.com, que usa uma versão própria das fórmulas.

## Próximos passos

1. Testes com `pytest` para `win_percent`, `classify` e `move_accuracy`.
2. Salvar partidas e análises (SQLite com SQLAlchemy).
3. Importar partidas direto da API pública do chess.com pelo nome de usuário.
4. Mostrar a seta do melhor lance no tabuleiro e um gráfico de avaliação ao longo da partida.
