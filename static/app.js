(() => {
  const screens = {
    welcome: document.getElementById("screenWelcome"),
    question: document.getElementById("screenQuestion"),
    guess: document.getElementById("screenGuess"),
    won: document.getElementById("screenWon"),
    no_match: document.getElementById("screenNoMatch"),
  };

  const els = {
    btnStart: document.getElementById("btnStart"),
    qNumberBadge: document.getElementById("qNumberBadge"),
    remainingBadge: document.getElementById("remainingBadge"),
    progressTrack: document.getElementById("progressTrack"),
    progressFill: document.getElementById("progressFill"),
    questionCenter: document.getElementById("questionCenter"),
    attributePill: document.getElementById("attributePill"),
    questionText: document.getElementById("questionText"),
    btnYes: document.getElementById("btnYes"),
    btnNo: document.getElementById("btnNo"),
    btnUndoQuestion: document.getElementById("btnUndoQuestion"),
    btnRestartFromQ: document.getElementById("btnRestartFromQ"),
    guessName: document.getElementById("guessName"),
    similarNote: document.getElementById("similarNote"),
    guessTraits: document.getElementById("guessTraits"),
    btnConfirmYes: document.getElementById("btnConfirmYes"),
    btnConfirmNo: document.getElementById("btnConfirmNo"),
    btnUndoGuess: document.getElementById("btnUndoGuess"),
    wonCharacter: document.getElementById("wonCharacter"),
    wonStats: document.getElementById("wonStats"),
    wonHistoryList: document.getElementById("wonHistoryList"),
    btnPlayAgainWon: document.getElementById("btnPlayAgainWon"),
    noMatchHistoryWrap: document.getElementById("noMatchHistoryWrap"),
    noMatchHistoryList: document.getElementById("noMatchHistoryList"),
    btnUndoNoMatch: document.getElementById("btnUndoNoMatch"),
    btnPlayAgainNoMatch: document.getElementById("btnPlayAgainNoMatch"),
    errorToast: document.getElementById("errorToast"),
  };

  let sessionId = null;
  let currentStatus = "welcome";
  let isBusy = false;

  function showError(message) {
    els.errorToast.textContent = message;
    els.errorToast.hidden = false;
  }

  function clearError() {
    els.errorToast.hidden = true;
    els.errorToast.textContent = "";
  }

  function setBusy(busy) {
    isBusy = busy;
    const interactive = [
      els.btnStart,
      els.btnYes,
      els.btnNo,
      els.btnConfirmYes,
      els.btnConfirmNo,
      els.btnPlayAgainWon,
      els.btnPlayAgainNoMatch,
      els.btnUndoNoMatch,
    ];
    interactive.forEach((btn) => {
      if (btn) btn.disabled = busy;
    });
  }

  function showScreen(name) {
    Object.entries(screens).forEach(([key, node]) => {
      node.hidden = key !== name;
    });
  }

  function renderHistoryList(listEl, log) {
    listEl.innerHTML = "";
    log.forEach((item) => {
      const li = document.createElement("li");
      const qSpan = document.createElement("span");
      qSpan.textContent = item.question;
      const aSpan = document.createElement("span");
      aSpan.className = `ans-tag ${item.answer.toLowerCase()}`;
      aSpan.textContent = item.answer;
      li.append(qSpan, aSpan);
      listEl.appendChild(li);
    });
  }

  function renderState(state) {
    clearError();
    sessionId = state.session_id;
    currentStatus = state.status;

    if (state.status === "question" && state.question) {
      showScreen("question");
      els.qNumberBadge.textContent = `Question ${state.question_number}`;
      const noun = state.remaining_count === 1 ? "possibility" : "possibilities";
      els.remainingBadge.textContent = `${state.remaining_count} ${noun} left`;
      els.progressFill.style.width = `${state.progress_percent}%`;
      els.progressTrack.setAttribute("aria-valuenow", String(state.progress_percent));

      // Retrigger subtle swap animation
      els.questionCenter.classList.remove("question-swap");
      void els.questionCenter.offsetWidth;
      els.questionCenter.classList.add("question-swap");

      els.attributePill.textContent = `Attribute: ${state.question.column.replace(/_/g, " ")}`;
      els.questionText.textContent = state.question.prompt;
      els.btnUndoQuestion.disabled = !state.can_undo;
      return;
    }

    if (state.status === "guess" && state.guess) {
      showScreen("guess");
      els.guessName.textContent = state.guess.name;

      const sim = state.guess.similar_remaining_count || 0;
      if (sim > 0) {
        els.similarNote.textContent = `${sim} other character${sim === 1 ? "" : "s"} in the dataset share these exact traits.`;
        els.similarNote.hidden = false;
      } else {
        els.similarNote.hidden = true;
      }

      els.guessTraits.innerHTML = "";
      Object.entries(state.guess.attributes).forEach(([col, val]) => {
        const pill = document.createElement("span");
        pill.className = "trait-pill";
        const strong = document.createElement("strong");
        strong.textContent = `${col.replace(/_/g, " ")}: `;
        pill.append(strong, document.createTextNode(val));
        els.guessTraits.appendChild(pill);
      });
      els.btnUndoGuess.disabled = !state.can_undo;
      return;
    }

    if (state.status === "won" && state.guess) {
      showScreen("won");
      els.wonCharacter.textContent = state.guess.name;
      const qCount = state.questions_asked;
      els.wonStats.textContent = `Guessed in ${qCount} question${qCount === 1 ? "" : "s"}!`;
      renderHistoryList(els.wonHistoryList, state.answered_log || []);
      return;
    }

    if (state.status === "no_match") {
      showScreen("no_match");
      const log = state.answered_log || [];
      els.noMatchHistoryWrap.hidden = log.length === 0;
      renderHistoryList(els.noMatchHistoryList, log);
      els.btnUndoNoMatch.disabled = !state.can_undo;
    }
  }

  async function apiPost(url, body) {
    setBusy(true);
    try {
      const resp = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.error || "Something went wrong.");
      }
      renderState(data);
    } catch (err) {
      showError(err.message || "Network error while communicating with server.");
    } finally {
      setBusy(false);
    }
  }

  function startGame() {
    if (isBusy) return;
    apiPost("/api/start", {});
  }

  function answerQuestion(answer) {
    if (isBusy || !sessionId || currentStatus !== "question") return;
    apiPost("/api/answer", { session_id: sessionId, answer });
  }

  function confirmGuess(correct) {
    if (isBusy || !sessionId || currentStatus !== "guess") return;
    apiPost("/api/confirm", { session_id: sessionId, correct });
  }

  function undoLast() {
    if (isBusy || !sessionId) return;
    apiPost("/api/undo", { session_id: sessionId });
  }

  els.btnStart.addEventListener("click", startGame);
  els.btnYes.addEventListener("click", () => answerQuestion("yes"));
  els.btnNo.addEventListener("click", () => answerQuestion("no"));
  els.btnUndoQuestion.addEventListener("click", undoLast);
  els.btnRestartFromQ.addEventListener("click", startGame);

  els.btnConfirmYes.addEventListener("click", () => confirmGuess(true));
  els.btnConfirmNo.addEventListener("click", () => confirmGuess(false));
  els.btnUndoGuess.addEventListener("click", undoLast);

  els.btnPlayAgainWon.addEventListener("click", startGame);
  els.btnPlayAgainNoMatch.addEventListener("click", startGame);
  els.btnUndoNoMatch.addEventListener("click", undoLast);

  // Keyboard shortcuts for fast gameplay
  document.addEventListener("keydown", (event) => {
    if (isBusy) return;
    const key = event.key.toLowerCase();
    if (currentStatus === "question") {
      if (key === "y") answerQuestion("yes");
      else if (key === "n") answerQuestion("no");
      else if (key === "backspace") undoLast();
    } else if (currentStatus === "guess") {
      if (key === "y") confirmGuess(true);
      else if (key === "n") confirmGuess(false);
    }
  });
})();
