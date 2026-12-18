(() => {
  // Subtle starfield background
  const canvas = document.getElementById("starfieldCanvas");
  if (canvas && canvas.getContext) {
    const ctx = canvas.getContext("2d");
    const stars = Array.from({ length: 65 }, () => ({
      x: Math.random(),
      y: Math.random(),
      r: Math.random() * 1.4 + 0.4,
      v: Math.random() * 0.00018 + 0.00005,
      a: Math.random() * 0.55 + 0.25,
    }));

    function resize() {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    }
    window.addEventListener("resize", resize);
    resize();

    function draw() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      for (const s of stars) {
        s.y -= s.v;
        if (s.y < 0) {
          s.y = 1;
          s.x = Math.random();
        }
        ctx.fillStyle = `rgba(186, 230, 253, ${s.a})`;
        ctx.beginPath();
        ctx.arc(s.x * canvas.width, s.y * canvas.height, s.r, 0, Math.PI * 2);
        ctx.fill();
      }
      requestAnimationFrame(draw);
    }
    requestAnimationFrame(draw);
  }

  const GAUGE_CIRCUMFERENCE = 2 * Math.PI * 27;

  const screens = {
    welcome: document.getElementById("screenWelcome"),
    question: document.getElementById("screenQuestion"),
    guess: document.getElementById("screenGuess"),
    won: document.getElementById("screenWon"),
    no_match: document.getElementById("screenNoMatch"),
  };

  const els = {
    brandHome: document.getElementById("brandHome"),
    hudDatasetLabel: document.getElementById("hudDatasetLabel"),
    hudCharCount: document.getElementById("hudCharCount"),
    realmGrid: document.getElementById("realmGrid"),
    btnStart: document.getElementById("btnStart"),
    gaugeArc: document.getElementById("gaugeArc"),
    confidencePct: document.getElementById("confidencePct"),
    qNumberBadge: document.getElementById("qNumberBadge"),
    remainingBadge: document.getElementById("remainingBadge"),
    progressTrack: document.getElementById("progressTrack"),
    progressFill: document.getElementById("progressFill"),
    reasoningText: document.getElementById("reasoningText"),
    questionCenter: document.getElementById("questionCenter"),
    attributePill: document.getElementById("attributePill"),
    questionText: document.getElementById("questionText"),
    btnYes: document.getElementById("btnYes"),
    btnProbYes: document.getElementById("btnProbYes"),
    btnUnknown: document.getElementById("btnUnknown"),
    btnProbNo: document.getElementById("btnProbNo"),
    btnNo: document.getElementById("btnNo"),
    btnUndoQuestion: document.getElementById("btnUndoQuestion"),
    btnRestartFromQ: document.getElementById("btnRestartFromQ"),
    btnSwitchRealm: document.getElementById("btnSwitchRealm"),
    guessConfidenceChip: document.getElementById("guessConfidenceChip"),
    guessName: document.getElementById("guessName"),
    similarNote: document.getElementById("similarNote"),
    guessTraits: document.getElementById("guessTraits"),
    btnConfirmYes: document.getElementById("btnConfirmYes"),
    btnConfirmNo: document.getElementById("btnConfirmNo"),
    btnUndoGuess: document.getElementById("btnUndoGuess"),
    wonCharacter: document.getElementById("wonCharacter"),
    wonStats: document.getElementById("wonStats"),
    runnersUpBox: document.getElementById("runnersUpBox"),
    runnersChips: document.getElementById("runnersChips"),
    wonHistoryList: document.getElementById("wonHistoryList"),
    btnPlayAgainWon: document.getElementById("btnPlayAgainWon"),
    btnSwitchRealmWon: document.getElementById("btnSwitchRealmWon"),
    noMatchHistoryWrap: document.getElementById("noMatchHistoryWrap"),
    noMatchHistoryList: document.getElementById("noMatchHistoryList"),
    btnUndoNoMatch: document.getElementById("btnUndoNoMatch"),
    btnPlayAgainNoMatch: document.getElementById("btnPlayAgainNoMatch"),
    btnSwitchRealmNoMatch: document.getElementById("btnSwitchRealmNoMatch"),
    errorToast: document.getElementById("errorToast"),
  };

  let sessionId = null;
  let currentStatus = "welcome";
  let isBusy = false;

  const firstRealmBtn = els.realmGrid?.querySelector(".realm-card.selected");
  let selectedDataset = firstRealmBtn ? firstRealmBtn.dataset.dataset : null;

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
    const buttons = [
      els.btnStart,
      els.btnYes,
      els.btnProbYes,
      els.btnUnknown,
      els.btnProbNo,
      els.btnNo,
      els.btnConfirmYes,
      els.btnConfirmNo,
      els.btnPlayAgainWon,
      els.btnPlayAgainNoMatch,
      els.btnUndoNoMatch,
    ];
    buttons.forEach((btn) => {
      if (btn) btn.disabled = busy;
    });
  }

  function showScreen(name) {
    Object.entries(screens).forEach(([key, node]) => {
      node.hidden = key !== name;
    });
  }

  function returnToWelcome() {
    clearError();
    currentStatus = "welcome";
    showScreen("welcome");
  }

  function updateGauge(percent) {
    const pct = Math.max(0, Math.min(100, percent || 0));
    els.confidencePct.textContent = `${pct}%`;
    const offset = GAUGE_CIRCUMFERENCE * (1 - pct / 100);
    els.gaugeArc.style.strokeDashoffset = String(offset);
    if (pct >= 70) {
      els.gaugeArc.style.stroke = "#10b981";
    } else if (pct >= 35) {
      els.gaugeArc.style.stroke = "#f59e0b";
    } else {
      els.gaugeArc.style.stroke = "#22d3ee";
    }
  }

  function renderHistoryList(listEl, log) {
    listEl.innerHTML = "";
    log.forEach((item) => {
      const li = document.createElement("li");
      const qSpan = document.createElement("span");
      qSpan.textContent = item.question;
      const aSpan = document.createElement("span");
      const cls = item.answer.toLowerCase().replace(/\s+/g, "_");
      aSpan.className = `ans-tag ${cls}`;
      aSpan.textContent = item.answer;
      li.append(qSpan, aSpan);
      listEl.appendChild(li);
    });
  }

  function renderState(state) {
    clearError();
    sessionId = state.session_id;
    currentStatus = state.status;
    if (state.dataset_name) {
      els.hudDatasetLabel.textContent = state.dataset_name;
      els.hudCharCount.textContent = `${state.total_characters} Characters`;
    }

    if (state.status === "question" && state.question) {
      showScreen("question");
      updateGauge(state.confidence_percent);
      els.qNumberBadge.textContent = `Question ${state.question_number}`;
      const noun = state.remaining_count === 1 ? "prime suspect" : "prime suspects";
      els.remainingBadge.textContent = `${state.remaining_count} ${noun}`;
      els.progressFill.style.width = `${state.progress_percent}%`;
      els.progressTrack.setAttribute("aria-valuenow", String(state.progress_percent));
      els.reasoningText.textContent = state.reasoning || "Evaluating probabilities...";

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
      els.guessConfidenceChip.textContent = `${state.guess.confidence_percent}% Match Confidence`;

      const sim = state.guess.similar_remaining_count || 0;
      if (sim > 0) {
        els.similarNote.textContent = `${sim} other close candidate${sim === 1 ? "" : "s"} in contention.`;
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
      els.wonStats.textContent = `Guessed in ${qCount} question${qCount === 1 ? "" : "s"} • ${state.guess.confidence_percent}% confidence`;

      const runners = state.guess.runners_up || [];
      if (runners.length > 0) {
        els.runnersChips.innerHTML = "";
        runners.forEach((r) => {
          const chip = document.createElement("span");
          chip.className = "runner-chip";
          chip.textContent = `${r.name} (${r.confidence_percent}%)`;
          els.runnersChips.appendChild(chip);
        });
        els.runnersUpBox.hidden = false;
      } else {
        els.runnersUpBox.hidden = true;
      }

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
    apiPost("/api/start", { dataset_name: selectedDataset });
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

  // Realm selector clicks
  els.realmGrid?.querySelectorAll(".realm-card").forEach((card) => {
    card.addEventListener("click", () => {
      els.realmGrid.querySelectorAll(".realm-card").forEach((c) => c.classList.remove("selected"));
      card.classList.add("selected");
      selectedDataset = card.dataset.dataset;
      els.hudDatasetLabel.textContent = selectedDataset;
      els.hudCharCount.textContent = `${card.dataset.chars} Characters`;
    });
  });

  els.brandHome.addEventListener("click", returnToWelcome);
  els.btnStart.addEventListener("click", startGame);
  els.btnYes.addEventListener("click", () => answerQuestion("yes"));
  els.btnProbYes.addEventListener("click", () => answerQuestion("probably_yes"));
  els.btnUnknown.addEventListener("click", () => answerQuestion("unknown"));
  els.btnProbNo.addEventListener("click", () => answerQuestion("probably_no"));
  els.btnNo.addEventListener("click", () => answerQuestion("no"));
  els.btnUndoQuestion.addEventListener("click", undoLast);
  els.btnRestartFromQ.addEventListener("click", startGame);
  els.btnSwitchRealm.addEventListener("click", returnToWelcome);

  els.btnConfirmYes.addEventListener("click", () => confirmGuess(true));
  els.btnConfirmNo.addEventListener("click", () => confirmGuess(false));
  els.btnUndoGuess.addEventListener("click", undoLast);

  els.btnPlayAgainWon.addEventListener("click", startGame);
  els.btnSwitchRealmWon.addEventListener("click", returnToWelcome);
  els.btnPlayAgainNoMatch.addEventListener("click", startGame);
  els.btnUndoNoMatch.addEventListener("click", undoLast);
  els.btnSwitchRealmNoMatch.addEventListener("click", returnToWelcome);

  // Keyboard shortcuts
  document.addEventListener("keydown", (event) => {
    if (isBusy) return;
    const key = event.key.toLowerCase();
    if (currentStatus === "question") {
      if (key === "1" || key === "y") answerQuestion("yes");
      else if (key === "2") answerQuestion("probably_yes");
      else if (key === "3" || key === "?") answerQuestion("unknown");
      else if (key === "4") answerQuestion("probably_no");
      else if (key === "5" || key === "n") answerQuestion("no");
      else if (key === "backspace") undoLast();
    } else if (currentStatus === "guess") {
      if (key === "y") confirmGuess(true);
      else if (key === "n") confirmGuess(false);
    }
  });
})();
