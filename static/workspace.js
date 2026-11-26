"use strict";

let branch = null;
let exercisePly = null;
let selected = null;
let legalMoves = [];
let revision = 0;
let variantLine = [];
let promotionMoves = [];

async function api(url, method = "GET", payload = null) {
  const response = await fetch(url, {
    method,
    ...(payload && {headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)}),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(errorText(body));
  return body;
}

function positionRequest(fen, uci) {
  return api("/api/position", "POST", {fen, uci});
}

function workingPosition() {
  return branch || stateAt(current);
}

function renderPositionArrow() {
  const uci = exercisePly || branch ? null : data?.moves[current]?.variants?.[0]?.uci[0];
  renderArrow({best_uci: uci});
}

function resetWorkspace() {
  revision++;
  branch = null;
  exercisePly = null;
  selected = null;
  legalMoves = [];
  variantLine = [];
  promotionMoves = [];
  $("board-status").textContent = "";
  $("promotion-picker").hidden = true;
  $("next-variant").hidden = true;
  $("return-line").hidden = true;
  $("coach").hidden = false;
  $("variants").hidden = false;
  $("evalbar").style.visibility = "";
  const move = data.moves[current - 1];
  $("exercise").hidden = !(analysisId && move?.best_uci &&
    ["inaccuracy", "mistake", "miss", "blunder"].includes(move.label));
  renderPositionArrow();
  renderVariants();
}

function renderVariants() {
  const upcoming = data.moves[current];
  const reviewed = data.moves[current - 1];
  const box = $("variants");
  box.replaceChildren();
  const heading = document.createElement("h3");
  heading.textContent = "Variantes do Stockfish";
  box.append(heading);
  for (const [name, row, origin] of [["Da posição atual", upcoming, current],
                                     ["Antes do lance jogado", reviewed, current - 1]]) {
    if (!row?.variants?.length) continue;
    const label = document.createElement("p");
    label.textContent = name;
    box.append(label);
    const list = document.createElement("ol");
    for (const line of row.variants) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.className = "btn ghost line";
      button.textContent = `${line.eval_text} · ${line.san}`;
      button.addEventListener("click", () => {
        stopPlay();
        goTo(origin);
        variantLine = [...line.uci];
        advanceVariant();
      });
      item.append(button);
      list.append(item);
    }
    box.append(list);
  }
}

function markSquares() {
  for (const sq of $("board").querySelectorAll(".sq")) {
    const name = sq.dataset.square;
    sq.classList.toggle("selected", name === selected);
    sq.classList.toggle("legal", Boolean(selected && legalMoves.some(
      move => move.startsWith(selected + name))));
  }
}

async function selectSquare(square) {
  stopPlay();
  const token = ++revision;
  const position = workingPosition();
  $("promotion-picker").hidden = true;
  try {
    if (!selected) {
      const {legal} = await positionRequest(position.fen);
      if (token !== revision) return;
      legalMoves = legal;
    }
    const candidates = selected === null ? [] : legalMoves.filter(move => move.startsWith(selected + square));
    if (candidates.length > 1) {
      promotionMoves = candidates;
      $("promotion").value = "";
      $("promotion-picker").hidden = false;
      $("promotion").focus();
      return;
    }
    if (candidates.length === 1) {
      variantLine = [];
      $("next-variant").hidden = true;
      await playAlternative(candidates[0]);
      return;
    }
    selected = selected !== square && legalMoves.some(move => move.startsWith(square)) ? square : null;
    markSquares();
  } catch (error) {
    if (token === revision) $("board-status").textContent = error.message;
  }
}

async function playAlternative(uci) {
  const token = ++revision;
  const position = workingPosition();
  try {
    if (exercisePly) {
      const attempt = await api(`/api/history/${analysisId}/exercises/${exercisePly}`, "POST", {uci});
      if (token !== revision) return;
      if (!attempt.correct) {
        selected = null;
        markSquares();
        $("board-status").textContent = "Tente de novo. O Stockfish encontrou uma alternativa melhor.";
        return;
      }
      exercisePly = null;
      $("variants").hidden = false;
      $("coach").hidden = false;
      $("evalbar").style.visibility = "";
      $("board-status").textContent = "Correto.";
    }
    const next = await positionRequest(position.fen, uci);
    if (token !== revision) return;
    selected = null;
    legalMoves = next.legal;
    const captured = {
      white: [...(position.captured?.white || [])],
      black: [...(position.captured?.black || [])],
    };
    if (next.captured) captured[next.mover].push(next.captured);
    branch = {fen: next.fen, uci, label: null, captured};
    renderBoard(branch);
    renderPlayers(branch);
    renderPositionArrow();
    $("return-line").hidden = false;
    $("evalbar-label").textContent = "—";
    if ($("board-status").textContent !== "Correto.") $("board-status").textContent = `Variante · ${next.san}`;
  } catch (error) {
    if (token === revision) $("board-status").textContent = error.message;
  }
}

async function advanceVariant() {
  if (!variantLine.length) return;
  const button = $("next-variant");
  button.disabled = true;
  try {
    await playAlternative(variantLine.shift());
    button.hidden = variantLine.length === 0;
  } finally {
    button.disabled = false;
  }
}

const nextVariant = document.createElement("button");
nextVariant.id = "next-variant";
nextVariant.className = "btn ghost";
nextVariant.type = "button";
nextVariant.textContent = "Avançar variante";
nextVariant.hidden = true;
nextVariant.addEventListener("click", advanceVariant);
$("return-line").after(nextVariant);
$("return-line").addEventListener("click", () => goTo(exercisePly || current));
$("exercise").addEventListener("click", () => startExercise(current));

function startExercise(ply) {
  stopPlay();
  goTo(ply - 1);
  exercisePly = ply;
  $("exercise").hidden = true;
  $("return-line").hidden = false;
  $("coach").hidden = true;
  $("variants").hidden = true;
  $("evalbar").style.visibility = "hidden";
  renderPositionArrow();
  $("board-status").textContent = "Encontre uma alternativa melhor para esta posição.";
  $("board").scrollIntoView({block: "nearest"});
}
$("promotion").addEventListener("change", () => {
  const move = promotionMoves.find(candidate => candidate[4] === $("promotion").value);
  if (!move) return;
  $("promotion-picker").hidden = true;
  variantLine = [];
  $("next-variant").hidden = true;
  playAlternative(move);
});

for (const [key, label] of Object.entries(LABELS)) {
  $("move-filter").add(new Option(label.name, key));
}
$("move-filter").addEventListener("change", () => {
  renderMoves();
  $("moves").querySelector(`[data-ply="${current}"]`)?.classList.add("current");
});
$("cancel").addEventListener("click", async () => {
  if (!activeJob) return;
  $("cancel").disabled = true;
  try {
    await api(`/api/analyze/${activeJob}`, "DELETE");
  } catch (error) {
    setStatus(error.message, true);
  }
});

function addGame(list, headers, action, suffix) {
  const entry = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.className = "btn ghost";
  button.textContent = `${headers.White || "?"} × ${headers.Black || "?"} · ${headers.Date || suffix}`;
  button.addEventListener("click", action);
  entry.append(button);
  list.append(entry);
}

let historyOffset = 0;
let historyRevision = 0;
async function loadHistory(reset = false) {
  const token = ++historyRevision;
  if (reset) historyOffset = 0;
  try {
    const rows = await api(`/api/history?offset=${historyOffset}`);
    if (token !== historyRevision) return;
    const list = $("history");
    if (reset) list.replaceChildren();
    if (!rows.length && !historyOffset) list.textContent = "Nenhuma análise salva.";
    for (const row of rows) {
      addGame(list, row.headers, async () => {
        if ($("analyze").disabled) return;
        try {
          const job = await api(`/api/analyze/${row.id}`);
          if (!$("analyze").disabled) startViewer(job.result, row.id);
        } catch (error) { setStatus(error.message, true); }
      }, row.created);
    }
    historyOffset += rows.length;
    $("older").hidden = rows.length < 25;
  } catch (error) {
    if (token === historyRevision) $("history").textContent = error.message;
  }
}
$("older").addEventListener("click", () => loadHistory());
loadHistory(true);

$("import-form").addEventListener("submit", async event => {
  event.preventDefault();
  const status = $("import-status");
  const list = $("import-games");
  const button = event.submitter;
  button.disabled = true;
  list.replaceChildren();
  status.textContent = "Buscando partidas…";
  try {
    const rows = await api(`/api/import/${$("source").value}/${encodeURIComponent($("username").value.trim())}`);
    status.textContent = rows.length ? "Selecione uma partida para preencher o PGN." : "Nenhuma partida encontrada.";
    for (const row of rows) addGame(list, row.headers, () => {
      $("pgn").value = row.pgn;
      $("pgn").focus();
    }, "");
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

$("dashboard-form").addEventListener("submit", async event => {
  event.preventDefault();
  const dashboard = $("dashboard");
  const button = event.submitter;
  button.disabled = true;
  try {
    const result = await api(`/api/dashboard?player=${encodeURIComponent($("player").value.trim())}`);
    const total = result.themes.reduce((sum, row) => sum + row.attempts, 0);
    const correct = result.themes.reduce((sum, row) => sum + row.correct, 0);
    dashboard.innerHTML = `<p>${correct} acertos em ${total} tentativas · ${total - correct} erros</p>`;
    if (result.themes.length) {
      dashboard.insertAdjacentHTML("beforeend", "<h3>Dificuldades por tema</h3><ul>" +
        result.themes.map(row => `<li>${esc(LABELS[row.theme]?.name || row.theme)} · ${row.attempts - row.correct} erros em ${row.attempts} tentativas</li>`).join("") +
        "</ul>");
    }
    if (result.exercises.length) {
      const heading = document.createElement("h3");
      heading.textContent = "Posições para treinar";
      const list = document.createElement("ul");
      list.className = "result-list";
      dashboard.append(heading, list);
      for (const row of result.exercises) {
        const item = document.createElement("li");
        const exercise = document.createElement("button");
        exercise.className = "btn ghost";
        exercise.type = "button";
        exercise.textContent = `${row.headers.White} × ${row.headers.Black} · lance ${row.number}`;
        exercise.addEventListener("click", async () => {
          if ($("analyze").disabled) return;
          exercise.disabled = true;
          try {
            const job = await api(`/api/analyze/${row.id}`);
            if (!$("analyze").disabled) {
              startViewer(job.result, row.id);
              startExercise(row.ply);
            }
          } catch (error) {
            setStatus(error.message, true);
          } finally {
            exercise.disabled = false;
          }
        });
        item.append(exercise);
        list.append(item);
      }
    }
    if (result.attempts.length) {
      const recent = result.attempts.slice(-20);
      const correct = recent.filter(row => row.correct).length;
      dashboard.insertAdjacentHTML("beforeend", `<p>Tentativas recentes · ${correct} de ${recent.length} corretas
        <meter min="0" max="${recent.length}" value="${correct}"></meter></p>`);
    }
    const values = result.accuracy.filter(row => row.value !== null);
    if (values.length) {
      dashboard.insertAdjacentHTML("beforeend", "<h3>Precisão nas análises recentes</h3><ol class=\"accuracy-series\">" +
        values.map(row => `<li><span>${esc(row.created)}</span> <meter min="0" max="100" value="${row.value}"></meter> ${row.value}%</li>`).join("") +
        "</ol>");
    }
  } catch (error) {
    dashboard.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
