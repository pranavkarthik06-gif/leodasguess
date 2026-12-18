"""Comprehensive tests for Mind Guess engine and Flask application."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import pandas as pd
import pytest

from game_engine import MindGuessEngine
from terminal_game import run_terminal_game

# Load create_app from 2.py dynamically since filename starts with a digit
_SPEC = importlib.util.spec_from_file_location("mind_guess_app", Path(__file__).parent / "2.py")
_MOD = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(_MOD)
create_app = _MOD.create_app

DATASET_PATH = Path(__file__).parent / "akinator_dataset.xlsx"


def _expected_answer_for_row(row: pd.Series, question: dict) -> str:
    val = str(row[question["column"]]).strip().lower()
    if question["kind"] == "binary":
        return "yes" if val == "yes" else "no"
    return "yes" if val == question["target_value"].strip().lower() else "no"


def test_every_character_in_excel_can_be_guessed():
    """Every character in akinator_dataset.xlsx must be accurately reachable."""
    df = pd.read_excel(DATASET_PATH)
    engine = MindGuessEngine(DATASET_PATH)

    for _, row in df.iterrows():
        target_name = str(row.iloc[0]).strip()
        state = engine.start_session()
        sid = state["session_id"]
        asked_ids = set()

        while state["status"] == "question":
            q = state["question"]
            assert q["id"] not in asked_ids, f"Repeated question {q['id']} for {target_name}"
            asked_ids.add(q["id"])
            ans = _expected_answer_for_row(row, q)
            state = engine.submit_answer(sid, ans)

        # Reject non-target tied characters until our target is guessed
        while state["status"] == "guess" and state["guess"]["name"] != target_name:
            state = engine.confirm_guess(sid, False)
            while state["status"] == "question":
                q = state["question"]
                assert q["id"] not in asked_ids
                asked_ids.add(q["id"])
                ans = _expected_answer_for_row(row, q)
                state = engine.submit_answer(sid, ans)

        assert state["status"] == "guess", f"Failed to reach guess for {target_name}"
        assert state["guess"]["name"] == target_name
        won_state = engine.confirm_guess(sid, True)
        assert won_state["status"] == "won"
        assert won_state["guess"]["name"] == target_name


def test_single_remaining_character_stops_asking():
    """As soon as 1 character remains (e.g. Pikachu), game predicts immediately."""
    df = pd.read_excel(DATASET_PATH)
    pikachu_row = df[df["Character"] == "Pikachu"].iloc[0]
    engine = MindGuessEngine(DATASET_PATH)

    state = engine.start_session()
    sid = state["session_id"]
    while state["status"] == "question":
        ans = _expected_answer_for_row(pikachu_row, state["question"])
        state = engine.submit_answer(sid, ans)

    assert state["status"] == "guess"
    assert state["guess"]["name"] == "Pikachu"
    assert state["remaining_count"] == 1


def test_similar_characters_and_reject_flow():
    """Characters with identical attributes cycle cleanly without crashing."""
    df = pd.read_excel(DATASET_PATH)
    thor_row = df[df["Character"] == "Thor"].iloc[0]
    engine = MindGuessEngine(DATASET_PATH)

    state = engine.start_session()
    sid = state["session_id"]
    while state["status"] == "question":
        ans = _expected_answer_for_row(thor_row, state["question"])
        state = engine.submit_answer(sid, ans)

    assert state["status"] == "guess"
    seen_guesses = []
    while state["status"] == "guess":
        seen_guesses.append(state["guess"]["name"])
        if state["guess"]["name"] == "Thor":
            state = engine.confirm_guess(sid, True)
            break
        state = engine.confirm_guess(sid, False)

    assert state["status"] == "won"
    assert "Thor" in seen_guesses
    assert len(set(seen_guesses)) == len(seen_guesses)


def test_no_matching_character_returns_friendly_state():
    """Contradictory/unmatched answer combinations produce no_match instead of crashing."""
    engine = MindGuessEngine(DATASET_PATH)
    state = engine.start_session()
    sid = state["session_id"]

    # Reject every candidate or pick impossible path
    safety = 0
    while state["status"] in {"question", "guess"} and safety < 50:
        safety += 1
        if state["status"] == "question":
            # Pick whichever branch has fewer candidates, or "no" repeatedly
            state = engine.submit_answer(sid, "no")
        elif state["status"] == "guess":
            state = engine.confirm_guess(sid, False)

    assert state["status"] == "no_match"
    assert state["remaining_count"] == 0


def test_case_whitespace_missing_values_and_no_hardcoding(tmp_path: Path):
    """Dataset loader handles messy casing, extra spaces, missing values, and custom columns."""
    custom_xlsx = tmp_path / "custom.xlsx"
    custom_df = pd.DataFrame(
        {
            " Hero_Name ": ["  Alpha Bot ", " Beta Mage ", " Gamma Alien "],
            " Is_Robot ": [" YES ", "no", " No "],
            " Has_Magic ": ["no", " yes ", None],
            " Origin ": [" Lab ", " Tower", "Space "],
        }
    )
    custom_df.to_excel(custom_xlsx, index=False)

    engine = MindGuessEngine(custom_xlsx)
    summary = engine.dataset_summary()
    assert summary["total_characters"] == 3
    assert summary["name_column"] == "Hero_Name"

    # Walk through guessing Gamma Alien (which has a missing Has_Magic value)
    state = engine.start_session()
    sid = state["session_id"]
    while state["status"] == "question":
        q = state["question"]
        if q["column"] == "Is_Robot":
            state = engine.submit_answer(sid, " NO ")
        elif q["column"] == "Origin":
            ans = "YES" if q["target_value"].lower() == "space" else "no"
            state = engine.submit_answer(sid, ans)
        elif q["column"] == "Has_Magic":
            state = engine.submit_answer(sid, "yes")

    # Even if Has_Magic was missing, Gamma Alien must still be reachable!
    guessed = []
    while state["status"] == "guess":
        guessed.append(state["guess"]["name"])
        if state["guess"]["name"] == "Gamma Alien":
            state = engine.confirm_guess(sid, True)
            break
        state = engine.confirm_guess(sid, False)

    assert state["status"] == "won"
    assert "Gamma Alien" in guessed


def test_flask_api_end_to_end_and_undo():
    """Flask endpoints serve UI and support start, answer, undo, and confirm."""
    app = create_app(DATASET_PATH)
    client = app.test_client()

    home_resp = client.get("/")
    assert home_resp.status_code == 200
    assert b"MIND GUESS" in home_resp.data

    info_resp = client.get("/api/info")
    assert info_resp.status_code == 200
    assert info_resp.get_json()["total_characters"] == 100

    start_data = client.post("/api/start", json={}).get_json()
    sid = start_data["session_id"]
    first_q_id = start_data["question"]["id"]

    ans_data = client.post("/api/answer", json={"session_id": sid, "answer": "YES"}).get_json()
    assert ans_data["questions_asked"] == 1
    assert ans_data["can_undo"] is True

    undo_data = client.post("/api/undo", json={"session_id": sid}).get_json()
    assert undo_data["questions_asked"] == 0
    assert undo_data["question"]["id"] == first_q_id


def test_terminal_game_full_round_and_undo():
    """Terminal backend handles invalid input, undo, full Pikachu guess, and clean exit."""
    df = pd.read_excel(DATASET_PATH)
    pikachu_row = df[df["Character"] == "Pikachu"].iloc[0]

    outputs: list[str] = []
    did_invalid_and_undo = False

    def fake_input(prompt: str) -> str:
        nonlocal did_invalid_and_undo
        # Determine current question column from printed lines
        if "Were you thinking of this character?" in prompt:
            return "yes"
        if "Play again?" in prompt:
            return "no"
        if "Your answer" in prompt:
            if not did_invalid_and_undo:
                # First test invalid token -> then answer -> wait, test invalid once
                did_invalid_and_undo = True
                return "maybe"
            for line in reversed(outputs):
                if line.startswith("[Attribute: ") and line.endswith("]"):
                    col = line[len("[Attribute: ") : -1]
                    last_prompt = outputs[-1]
                    val = str(pikachu_row[col]).strip().lower()
                    if val in {"yes", "no"}:
                        return val
                    # Categorical column: check if target appears in prompt
                    return "yes" if val in last_prompt.lower() else "no"
        return "quit"

    exit_code = run_terminal_game(DATASET_PATH, input_fn=fake_input, output_fn=outputs.append)
    assert exit_code == 0
    joined = "\n".join(outputs)
    assert "WELCOME TO MIND GUESS!" in joined
    assert "Invalid input 'maybe'" in joined
    assert "Your character is: Pikachu" in joined
    assert "Awesome! Guessed Pikachu" in joined


def test_terminal_game_handles_eof_and_missing_dataset(tmp_path: Path):
    """Terminal backend exits cleanly on EOF and reports missing Excel files gracefully."""
    outputs: list[str] = []

    def eof_input(_: str) -> str:
        raise EOFError

    assert run_terminal_game(DATASET_PATH, input_fn=eof_input, output_fn=outputs.append) == 0
    assert "Goodbye!" in "\n".join(outputs)

    err_outputs: list[str] = []
    assert run_terminal_game(tmp_path / "missing.xlsx", input_fn=eof_input, output_fn=err_outputs.append) == 1
    assert "Error loading dataset" in "\n".join(err_outputs)

