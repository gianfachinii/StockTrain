"use strict";
// Tela do analisador: envia o PGN, acompanha o progresso e mostra a partida lance a lance.

// ============================================================
// Classificações (nomes, cores e ícones). Para renomear algo,
// mude só o campo "name" aqui.
// ============================================================
const LABELS = {
  brilliant:  { name: "Brilhante",      color: "#26c2b5", glyph: "!!",    title: "é um lance brilhante",  sub: "Um sacrifício que a engine aprova." },
  great:      { name: "Ótimo",          color: "#5b8fd9", glyph: "!",     title: "é um ótimo lance",      sub: "A alternativa era bem pior." },
  best:       { name: "Melhor",         color: "#7cb342", glyph: "star",  title: "é o melhor lance",      sub: "É o lance preferido da engine." },
  excellent:  { name: "Excelente",      color: "#8bc34a", glyph: "thumb", title: "é um lance excelente",  sub: "Quase tão bom quanto o melhor." },
  good:       { name: "Bom",            color: "#96af8b", glyph: "check", title: "é um bom lance",        sub: "Mantém a posição sem grandes danos." },
  book:       { name: "Teoria",         color: "#a88865", glyph: "book",  title: "é um lance de teoria",  sub: "" },
  inaccuracy: { name: "Imprecisão",     color: "#f7c631", glyph: "?!",    title: "é uma imprecisão",      sub: "Poderia ter sido mais preciso." },
  mistake:    { name: "Erro",           color: "#e58f2a", glyph: "?",     title: "é um erro",             sub: "Piorou bastante a posição." },
  miss:       { name: "Chance perdida", color: "#dc5b4d", glyph: "x",     title: "perdeu uma chance",     sub: "O adversário errou, mas a vantagem escapou." },
  blunder:    { name: "Capivarada",     color: "#ca3431", glyph: "??",    title: "é uma capivarada!",     sub: "Um erro grave que muda o rumo da partida." },
};
const LABEL_ORDER = ["brilliant", "great", "best", "excellent", "good", "book",
                     "inaccuracy", "mistake", "miss", "blunder"];
const GRAPH_MARKERS = new Set(["brilliant", "great", "mistake", "miss", "blunder"]);

// "︎" força o símbolo em texto (sem isso o peão pode virar emoji em alguns sistemas)
const GLYPH = { K: "♚︎", Q: "♛︎", R: "♜︎", B: "♝︎", N: "♞︎", P: "♟︎" };
const PIECE_VALUE = { P: 1, N: 3, B: 3, R: 5, Q: 9 };


const EXAMPLE_PGN = `[Event "Opera Game"]
[Site "Paris FRA"]
[Date "1858.??.??"]
[White "Paul Morphy"]
[Black "Duque de Brunswick e Conde Isouard"]
[Result "1-0"]

1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7
8. Nc3 c6 9. Bg5 b5 10. Nxb5 cxb5 11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7
14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+ Nxb8 17. Rd8# 1-0`;

// ============================================================
// Estado e utilidades
// ============================================================
let data = null;      // resposta da API
let current = 0;      // lance atual (0 = posição inicial)
let flipped = false;  // tabuleiro girado?
let playTimer = null;
let activeJob = null;
let analysisId = null;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ============================================================
// Ícones das classificações (SVG)
// ============================================================
function starPoints(cx, cy, outer, inner) {
  const pts = [];
  for (let i = 0; i < 10; i++) {
    const r = i % 2 === 0 ? outer : inner;
    const a = -Math.PI / 2 + (i * Math.PI) / 5;
    pts.push(`${(cx + r * Math.cos(a)).toFixed(2)},${(cy + r * Math.sin(a)).toFixed(2)}`);
  }
  return pts.join(" ");
}

function glyphSvg(g) {
  const text = (t, size) =>
    `<text x="12" y="${(12 + size * 0.36).toFixed(1)}" text-anchor="middle" font-size="${size}" ` +
    `font-weight="800" fill="#fff" font-family="Arial, Helvetica, sans-serif">${t}</text>`;
  switch (g) {
    case "!!": return text("!!", 15);
    case "!":  return text("!", 18);
    case "?!": return text("?!", 14);
    case "?":  return text("?", 18);
    case "??": return text("??", 15);
    case "star":
      return `<polygon points="${starPoints(12, 12.6, 7.6, 3.3)}" fill="#fff"/>`;
    case "check":
      return `<path d="M6.6 12.6l3.7 3.7 7.1-7.9" fill="none" stroke="#fff" stroke-width="2.6" ` +
             `stroke-linecap="round" stroke-linejoin="round"/>`;
    case "thumb":
      return `<g transform="translate(5 4.6) scale(0.62)"><path fill="#fff" d="M1 21h4V9H1v12zm22-11c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z"/></g>`;
    case "book":
      return `<path fill="#fff" d="M12 8c-1.9-1.5-4.8-1.9-7-1.2v10.4c2.2-.7 5.1-.3 7 1.2z"/>` +
             `<path fill="#fff" d="M12 8c1.9-1.5 4.8-1.9 7-1.2v10.4c-2.2-.7-5.1-.3-7 1.2z" opacity="0.8"/>`;
    case "x":
      return `<path d="M8 8l8 8M16 8l-8 8" stroke="#fff" stroke-width="2.8" stroke-linecap="round"/>`;
    default: return "";
  }
}

function badgeSvg(key) {
  const L = LABELS[key];
  if (!L) return "";
  return `<svg class="badge-svg" viewBox="0 0 24 24" aria-hidden="true">` +
         `<circle cx="12" cy="12" r="12" fill="${L.color}"/>${glyphSvg(L.glyph)}</svg>`;
}

// ============================================================
// Chamadas à API
// ============================================================
function errorText(body) {
  if (body && typeof body.detail === "string") return body.detail;
  return "Não consegui processar esse PGN.";
}

function setStatus(msg, isError = false) {
  const el = $("status");
  el.textContent = msg;
  el.classList.toggle("error", isError);
}

function setProgress(done, total) {
  $("progress").hidden = false;
  const pct = total ? Math.min(100, Math.round((done / total) * 100)) : 0;
  $("progress-bar").style.width = pct + "%";
  setStatus(`Analisando posição ${Math.min(done, total)} de ${total}…`);
}

async function waitForJob(jobId) {
  for (;;) {
    await sleep(500);
    const resp = await fetch(`/api/analyze/${jobId}`);
    const job = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(errorText(job));
    setProgress(job.done, job.total);
    if (job.status === "queued") setStatus("Na fila de análise…");
    if (job.status === "cancelled") return null;
    if (job.status === "done") return job.result;
    if (job.status === "error") throw new Error(job.error || "A análise falhou.");
  }
}

async function analyze() {
  const pgn = $("pgn").value.trim();
  if (!pgn) { setStatus("Cole um PGN primeiro.", true); return; }
  try { localStorage.setItem("analisador-pgn", pgn); } catch (e) { /* sem armazenamento: tudo bem */ }

  $("analyze").disabled = true;
  $("example").disabled = true;
  $("progress").hidden = true;
  setStatus("Enviando partida…");
  try {
    const resp = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pgn, depth: Number($("depth").value),
        multipv: Number($("multipv").value), adaptive: $("adaptive").checked }),
    });
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(errorText(body));
    activeJob = body.job_id;
    $("cancel").hidden = false;
    const result = await waitForJob(activeJob);
    if (result) startViewer(result, activeJob);
    else {
      $("progress").hidden = true;
      setStatus("Análise cancelada.");
    }
  } catch (erro) {
    setStatus("Erro: " + erro.message, true);
  } finally {
    $("analyze").disabled = false;
    $("example").disabled = false;
    $("cancel").hidden = true;
    $("cancel").disabled = false;
    activeJob = null;
  }
}

function startViewer(result, id) {
  analysisId = id;
  $("move-filter").value = "";
  stopPlay();
  data = result;
  current = 0;
  setStatus("");
  $("progress").hidden = true;
  $("input-panel").hidden = true;
  $("library").hidden = true;
  $("viewer").hidden = false;
  $("new-analysis").hidden = false;
  renderReport();
  renderMoves();
  renderGraph();
  goTo(0);
}

function backToInput() {
  stopPlay();
  $("viewer").hidden = true;
  $("input-panel").hidden = false;
  $("library").hidden = false;
  loadHistory(true);
  $("new-analysis").hidden = true;
}

// ============================================================
// Estado de cada posição
// ============================================================
function stateAt(ply) {
  if (ply === 0) {
    return {
      ply: 0, fen: data.start_fen, uci: null, label: null, san: null, best_uci: null,
      best_san: null, best_line: [], eval_text: data.start_eval.eval_text,
      white_win_pct: data.start_eval.white_win_pct,
    };
  }
  return data.moves[ply - 1];
}

function openingAt(ply) {
  for (let i = Math.min(ply, data.moves.length) - 1; i >= 0; i--) {
    if (data.moves[i].opening) return data.moves[i].opening;
  }
  return data.opening;
}

// ============================================================
// Tabuleiro
// ============================================================
function parseFen(fen) {
  return fen.split(" ")[0].split("/").map((rank) => {
    const row = [];
    for (const ch of rank) {
      if (/\d/.test(ch)) for (let i = 0; i < Number(ch); i++) row.push(null);
      else row.push(ch);
    }
    return row;
  });
}

function squareToXY(name) {  // "e4" -> {col: 4, row: 4}
  return { col: name.charCodeAt(0) - 97, row: 8 - Number(name[1]) };
}

function renderBoard(st) {
  const grid = parseFen(st.fen);
  const from = st.uci ? squareToXY(st.uci.slice(0, 2)) : null;
  const to = st.uci ? squareToXY(st.uci.slice(2, 4)) : null;
  const L = st.label ? LABELS[st.label] : null;
  const board = $("board");
  board.replaceChildren();

  for (let r = 0; r < 8; r++) {
    for (let c = 0; c < 8; c++) {
      const row = flipped ? 7 - r : r;
      const col = flipped ? 7 - c : c;
      const piece = grid[row][col];

      const sq = document.createElement("button");
      sq.type = "button";
      sq.dataset.square = String.fromCharCode(97 + col) + (8 - row);
      sq.setAttribute("aria-label", sq.dataset.square + (piece ? " " + GLYPH[piece.toUpperCase()] : ""));
      sq.addEventListener("click", () => selectSquare(sq.dataset.square));
      sq.className = "sq " + ((row + col) % 2 === 0 ? "light" : "dark");
      if (from && from.row === row && from.col === col) sq.classList.add("from");
      if (to && to.row === row && to.col === col) {
        sq.classList.add("to");
        if (L) sq.style.setProperty("--tint", L.color + "8c");
      }

      // nome das casas: número da linha na coluna da esquerda, letra da coluna embaixo
      if (c === 0) {
        const rk = document.createElement("span");
        rk.className = "coord rank";
        rk.textContent = String(8 - row);
        sq.append(rk);
      }
      if (r === 7) {
        const fl = document.createElement("span");
        fl.className = "coord file";
        fl.textContent = String.fromCharCode(97 + col);
        sq.append(fl);
      }

      if (piece) {
        const span = document.createElement("span");
        span.className = "piece " + (piece === piece.toUpperCase() ? "w" : "b");
        span.textContent = GLYPH[piece.toUpperCase()];
        sq.append(span);
      }

      if (to && to.row === row && to.col === col && st.label) {
        const badge = document.createElement("div");
        badge.className = "badge";
        badge.title = LABELS[st.label].name;
        badge.innerHTML = badgeSvg(st.label);
        sq.append(badge);
      }
      board.append(sq);
    }
  }
}

function squareCenter(name) {
  const { col, row } = squareToXY(name);
  return { x: (flipped ? 7 - col : col) + 0.5, y: (flipped ? 7 - row : row) + 0.5 };
}

function renderArrow(st) {
  const svg = $("arrows");
  svg.innerHTML = "";
  if (!$("show-arrow").checked || !st.best_uci) return;
  const a = squareCenter(st.best_uci.slice(0, 2));
  const b = squareCenter(st.best_uci.slice(2, 4));
  const dx = b.x - a.x, dy = b.y - a.y;
  const len = Math.hypot(dx, dy);
  if (!len) return;
  const ux = dx / len, uy = dy / len;
  const head = 0.44, halfW = 0.25;
  const tip = { x: b.x - ux * 0.08, y: b.y - uy * 0.08 };
  const base = { x: tip.x - ux * head, y: tip.y - uy * head };
  const px = -uy, py = ux;
  const color = "#68d6c4";
  svg.innerHTML =
    `<g opacity="0.88" fill="${color}" stroke="${color}">` +
    `<line x1="${(a.x + ux * 0.12).toFixed(3)}" y1="${(a.y + uy * 0.12).toFixed(3)}" ` +
    `x2="${base.x.toFixed(3)}" y2="${base.y.toFixed(3)}" stroke-width="0.17" stroke-linecap="round"/>` +
    `<polygon stroke="none" points="${tip.x.toFixed(3)},${tip.y.toFixed(3)} ` +
    `${(base.x + px * halfW).toFixed(3)},${(base.y + py * halfW).toFixed(3)} ` +
    `${(base.x - px * halfW).toFixed(3)},${(base.y - py * halfW).toFixed(3)}"/></g>`;
}

// ============================================================
// Jogadores (nome, peças capturadas, vantagem de material)
// ============================================================
function materialInfo(fen) {
  let diff = 0;
  for (const ch of fen.split(" ")[0]) {
    const up = ch.toUpperCase();
    if (!(up in PIECE_VALUE) || !/[a-zA-Z]/.test(ch)) continue;
    const side = ch === up ? "w" : "b";
    diff += (side === "w" ? 1 : -1) * PIECE_VALUE[up];
  }
  return diff;
}

function playerBarHtml(side, st) {  // side: "w" | "b"
  const h = data.headers;
  const name = side === "w" ? h.White : h.Black;
  const elo = side === "w" ? h.WhiteElo : h.BlackElo;
  const diff = materialInfo(st.fen);
  const pieces = st.captured?.[side === "w" ? "white" : "black"] || [];
  const captured = ["Q", "R", "B", "N", "P"].flatMap(type => pieces.filter(p => p === type)).map(p => GLYPH[p]).join("");
  const adv = side === "w" ? diff : -diff;
  return `<div class="pname"><span class="swatch ${side}"></span>` +
         `<span class="n">${esc(name || "?")}</span>` +
         (elo && elo !== "?" ? `<span class="elo">(${esc(elo)})</span>` : "") + `</div>` +
         `<div class="captured">${captured}${adv > 0 ? `<span class="adv">+${adv}</span>` : ""}</div>`;
}

function renderPlayers(st) {
  const top = flipped ? "w" : "b";
  const bottom = flipped ? "b" : "w";
  $("player-top").innerHTML = playerBarHtml(top, st);
  $("player-bottom").innerHTML = playerBarHtml(bottom, st);
}

// ============================================================
// Painéis: resumo, comentário, lances, gráfico
// ============================================================
function renderReport() {
  const h = data.headers;
  const parts = [];
  if (h.Result) parts.push(`Resultado ${esc(h.Result)}`);
  if (h.Date && !h.Date.includes("?")) parts.push(esc(h.Date));
  if (h.TimeControl) parts.push(esc(h.TimeControl));

  const acc = (side, label, name) => {
    const s = data.summary[label];
    return `<div class="acc"><div class="acc-circle ${side}">${s.accuracy ?? "–"}</div>` +
           `<div class="acc-name"><div class="n">${esc(name || "?")}</div><div class="s">Precisão</div></div></div>`;
  };

  let rows = "";
  for (const key of LABEL_ORDER) {
    const w = data.summary.white.counts[key] || 0;
    const b = data.summary.black.counts[key] || 0;
    rows += `<tr class="${w + b === 0 ? "zero" : ""}">` +
            `<td class="lbl"><span class="inline-badge">${badgeSvg(key)}</span>${LABELS[key].name}</td>` +
            `<td class="num">${w}</td><td class="num">${b}</td></tr>`;
  }
  const warnings = (data.warnings || []).map((w) => `<div class="warn">${esc(w)}</div>`).join("");

  $("report").innerHTML =
    `<h3>Resumo da partida</h3>` +
    (parts.length ? `<div class="result-line">${parts.join(" · ")}</div>` : "") +
    `<div class="opening" id="opening-name"></div>` +
    `<div class="acc-row">${acc("w", "white", h.White)}${acc("b", "black", h.Black)}</div>` +
    `<table class="counts"><thead><tr><td></td><td class="num">Brancas</td><td class="num">Pretas</td></tr></thead>` +
    `<tbody>${rows}</tbody></table>${warnings}`;
}

function renderOpening(ply) {
  const name = ply === 0 ? null : openingAt(ply);
  $("opening-name").innerHTML = name ? `Abertura: <b>${esc(name)}</b>` : (ply === 0 ? "" : "&nbsp;");
}

function renderCoach(ply) {
  const box = $("coach");
  if (ply === 0) {
    box.innerHTML =
      `<div class="coach-head"><div><div class="coach-title">Posição inicial</div>` +
      `<div class="coach-sub">Use ▶ ou as setas do teclado para avançar.</div></div></div>`;
    return;
  }
  const m = data.moves[ply - 1];
  const L = LABELS[m.label];
  const prev = ply === 1 ? data.start_eval.eval_text : data.moves[ply - 2].eval_text;
  let sub = L.sub;
  if (m.label === "book") sub = openingAt(ply) || "Posição encontrada no livro local.";
  if (m.missed_mate) sub = "O lance deixou escapar a sequência de mate.";

  let meta = `<div>Avaliação: <b>${esc(prev)}</b> → <b>${esc(m.eval_text)}</b></div>`;
  if (m.loss >= 2) meta += `<div>Perdeu <b>${m.loss}</b> pontos de chance de vitória</div>`;
  if (m.missed_mate) meta += "<div>A melhor variante mantinha um mate forçado.</div>";
  if (m.forced_move) meta += "<div>Havia apenas um lance legal.</div>";
  else if (m.only_move) meta += "<div>A segunda variante teve avaliação bem inferior.</div>";
  if (m.sacrifice) meta += `<div>A resposta do Stockfish aceita uma perda líquida de ${m.sacrifice} em material.</div>`;
  if (m.patterns?.length) meta += `<div>No lance jogado: ${m.patterns.map(esc).join(", ")}</div>`;
  if (m.best_patterns?.length) meta += `<div>Na melhor variante: ${m.best_patterns.map(esc).join(", ")}</div>`;
  if (m.best_san) {
    const linha = (m.best_line || []).length ? ` · linha: ${m.best_line.map(esc).join(" ")}` : "";
    meta += `<div>Melhor era <span class="sug">${esc(m.best_san)}</span>${linha}</div>`;
    if (m.played_line?.length > 1 && m.loss >= 5) {
      meta += `<div>Resposta ao lance jogado: ${m.played_line.slice(1, 5).map(esc).join(" ")}</div>`;
    }
  }

  box.innerHTML =
    `<div class="coach-head"><div class="coach-icon">${badgeSvg(m.label)}</div><div>` +
    `<div class="coach-title">${esc(m.san)} <span style="color:${L.color}">${L.title}</span></div>` +
    `<div class="coach-sub">${esc(sub)}</div></div></div><div class="coach-meta">${meta}</div>`;
}

function moveButton(i) {
  const m = data.moves[i];
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "mv";
  btn.dataset.ply = m.ply;
  btn.title = LABELS[m.label].name;
  btn.innerHTML = `<span class="inline-badge">${badgeSvg(m.label)}</span><span>${esc(m.san)}</span>`;
  btn.addEventListener("click", () => goTo(m.ply));
  return btn;
}

function renderMoves() {
  const list = $("moves");
  list.replaceChildren();
  const moves = data.moves;
  // se a partida começa com as pretas, a primeira linha tem só o lance delas
  let i = 0;
  while (i < moves.length) {
    const li = document.createElement("li");
    const num = document.createElement("span");
    num.className = "num";
    num.textContent = moves[i].number + ".";
    li.append(num);
    if (moves[i].color === "black") {
      li.append(document.createElement("span"), moveButton(i));
      i += 1;
    } else {
      li.append(moveButton(i));
      if (i + 1 < moves.length) li.append(moveButton(i + 1));
      i += 2;
    }
    if ($("move-filter").value) {
      for (const button of li.querySelectorAll(".mv")) {
        button.hidden = data.moves[Number(button.dataset.ply) - 1].label !== $("move-filter").value;
      }
    }
    if (li.querySelector(".mv:not([hidden])")) list.append(li);
  }
}

// ---------- Gráfico de avaliação ----------
const GRAPH_W = 600, GRAPH_H = 110;

function graphX(ply) { return 7 + (ply / data.moves.length) * (GRAPH_W - 14); }
function graphY(pct) { return GRAPH_H - 6 - (pct / 100) * (GRAPH_H - 12); }

function renderGraph() {
  const pcts = [data.start_eval.white_win_pct, ...data.moves.map((m) => m.white_win_pct)];
  const pts = pcts.map((p, i) => `${graphX(i).toFixed(1)},${graphY(p).toFixed(1)}`);
  let dots = "";
  data.moves.forEach((m, i) => {
    if (!GRAPH_MARKERS.has(m.label)) return;
    dots += `<circle cx="${graphX(i + 1).toFixed(1)}" cy="${graphY(m.white_win_pct).toFixed(1)}" ` +
            `r="4" fill="${LABELS[m.label].color}" stroke="#1b1a18" stroke-width="1"/>`;
  });
  $("graph").innerHTML =
    `<rect width="${GRAPH_W}" height="${GRAPH_H}" fill="#403d39"/>` +
    `<polygon points="0,${GRAPH_H} ${pts.join(" ")} ${GRAPH_W},${GRAPH_H}" fill="#f4f3f0"/>` +
    `<polyline points="${pts.join(" ")}" fill="none" stroke="#168675" stroke-width="2"/>` +
    `<line x1="0" x2="${GRAPH_W}" y1="${GRAPH_H / 2}" y2="${GRAPH_H / 2}" stroke="#7d7a74" ` +
    `stroke-width="1" stroke-dasharray="4 4"/>${dots}<g id="graph-cursor"></g>`;
}

function renderGraphCursor(ply) {
  const st = stateAt(ply);
  const x = graphX(ply).toFixed(1);
  $("graph-cursor").innerHTML =
    `<line x1="${x}" x2="${x}" y1="0" y2="${GRAPH_H}" stroke="#81b64c" stroke-width="2"/>` +
    `<circle cx="${x}" cy="${graphY(st.white_win_pct).toFixed(1)}" r="5" fill="#81b64c" stroke="#fff" stroke-width="1.5"/>`;
}

function graphPlyFromEvent(e) {
  const rect = $("graph").getBoundingClientRect();
  const frac = Math.min(1, Math.max(0, ((e.clientX - rect.left) / rect.width * GRAPH_W - 7) / (GRAPH_W - 14)));
  return Math.round(frac * data.moves.length);
}

// ============================================================
// Navegação
// ============================================================
function renderEvalBar(st) {
  const bar = $("evalbar");
  bar.classList.toggle("flipped", flipped);
  $("evalbar-white").style.height = st.white_win_pct + "%";
  const label = $("evalbar-label");
  // "+2.35" vira "+2.3" para caber na barra estreita
  label.textContent = /^[+-]\d+\.\d\d$/.test(st.eval_text) ? st.eval_text.slice(0, -1) : st.eval_text;
  label.className = st.white_win_pct >= 50 ? "on-white" : "on-black";
}

function goTo(ply) {
  if (!data) return;
  current = Math.max(0, Math.min(data.moves.length, ply));
  const st = stateAt(current);
  renderBoard(st);
  resetWorkspace();
  renderPlayers(st);
  renderEvalBar(st);
  renderCoach(current);
  renderOpening(current);
  renderGraphCursor(current);

  const list = $("moves");
  list.querySelectorAll(".mv").forEach(button => {
    const active = Number(button.dataset.ply) === current;
    button.classList.toggle("current", active);
    if (active) button.setAttribute("aria-current", "step");
    else button.removeAttribute("aria-current");
  });
  const active = list.querySelector(".mv.current");
  if (active) {  // rola só a lista de lances, sem mexer na página
    const top = active.offsetTop - list.offsetTop;
    if (top < list.scrollTop || top + active.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = top - list.clientHeight / 2;
    }
  }
}

function stopPlay() {
  if (playTimer) clearInterval(playTimer);
  playTimer = null;
  $("play").textContent = "▶ Reproduzir";
}

function togglePlay() {
  if (!data) return;
  if (playTimer) { stopPlay(); return; }
  if (current >= data.moves.length) goTo(0);
  $("play").textContent = "⏸ Pausar";
  playTimer = setInterval(() => {
    if (current >= data.moves.length) { stopPlay(); return; }
    goTo(current + 1);
  }, 1000);
}

// ============================================================
// Eventos
// ============================================================
$("analyze").addEventListener("click", analyze);
$("example").addEventListener("click", () => { $("pgn").value = EXAMPLE_PGN; setStatus(""); });
$("new-analysis").addEventListener("click", backToInput);
$("first").addEventListener("click", () => { stopPlay(); goTo(0); });
$("prev").addEventListener("click", () => { stopPlay(); goTo(current - 1); });
$("next").addEventListener("click", () => { stopPlay(); goTo(current + 1); });
$("last").addEventListener("click", () => { stopPlay(); goTo(data ? data.moves.length : 0); });
$("play").addEventListener("click", togglePlay);
$("flip").addEventListener("click", () => { flipped = !flipped; goTo(current); });
$("show-arrow").addEventListener("change", renderPositionArrow);

let dragging = false;
$("graph").addEventListener("pointerdown", (e) => {
  if (!data) return;
  dragging = true;
  $("graph").setPointerCapture(e.pointerId);
  stopPlay();
  goTo(graphPlyFromEvent(e));
});
$("graph").addEventListener("pointermove", (e) => { if (dragging && data) goTo(graphPlyFromEvent(e)); });
$("graph").addEventListener("pointerup", () => { dragging = false; });
$("graph").addEventListener("pointercancel", () => { dragging = false; });

document.addEventListener("keydown", (e) => {
  const tag = e.target.tagName;
  if (!data || $("viewer").hidden || tag === "TEXTAREA" || tag === "SELECT" || tag === "INPUT") return;
  if (e.key === "ArrowLeft") { stopPlay(); goTo(current - 1); e.preventDefault(); }
  else if (e.key === "ArrowRight") { stopPlay(); goTo(current + 1); e.preventDefault(); }
  else if (e.key === "Home") { stopPlay(); goTo(0); e.preventDefault(); }
  else if (e.key === "End") { stopPlay(); goTo(data.moves.length); e.preventDefault(); }
  else if (e.key === " " && tag !== "BUTTON") { togglePlay(); e.preventDefault(); }
  else if (e.key === "f" || e.key === "F") { flipped = !flipped; goTo(current); }
});

// lembra o último PGN colado
try {
  const salvo = localStorage.getItem("analisador-pgn");
  if (salvo) $("pgn").value = salvo;
} catch (e) { /* sem armazenamento: tudo bem */ }
