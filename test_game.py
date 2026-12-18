"""Comprehensive tests for multi-dataset Bayesian Mind Guess engine, Flask API, and CLI."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import pandas as pd

from game_engine import MindGuessEngine
from terminal_game import run_terminal_game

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


def test_all_sheets_and_all_characters_can_be_guessed():
    """Every character across all 7 Excel sheets must be reachable and guessed."""
    xl = pd.ExcelFile(DATASET_PATH)
    engine = MindGuessEngine(DATASET_PATH)
    assert len(engine.list_datasets()) == 7

    for sheet_name in xl.sheet_names:
        df = xl.parse(sheet_name)
        for _, row in df.iterrows():
            target_name = str(row["Character"]).strip()
            state = engine.start_session(dataset_name=sheet_name)
            sid = state["session_id"]
            asked_ids = set()

            safety = 0
            while state["status"] in {"question", "guess"} and safety < 60:
                safety += 1
                if state["status"] == "question":
                    q = state["question"]
                    assert q["id"] not in asked_ids, f"Repeated {q['id']} for {target_name}"
                    asked_ids.add(q["id"])
                    state = engine.submit_answer(sid, _expected_answer_for_row(row, q))
                elif state["status"] == "guess":
                    if state["guess"]["name"] == target_name:
                        state = engine.confirm_guess(sid, True)
                        break
                    state = engine.confirm_guess(sid, False)

            assert state["status"] == "won", f"Failed for {target_name} in {sheet_name}"
            assert state["guess"]["name"] == target_name


def test_bayesian_fault_tolerance_recovers_from_single_mistake():
    """Even if a user misclicks one answer, Bayesian inference still finds the character."""
    df = pd.read_excel(DATASET_PATH, sheet_name="Superheroes & Villains")
    iron_man = df[df["Character"] == "Iron Man"].iloc[0]
    engine = MindGuessEngine(DATASET_PATH)

    state = engine.start_session(dataset_name="Superheroes & Villains")
    sid = state["session_id"]
    flipped_first = False

    safety = 0
    while state["status"] in {"question", "guess"} and safety < 40:
        safety += 1
        if state["status"] == "question":
            ans = _expected_answer_for_row(iron_man, state["question"])
            if not flipped_first:
                ans = "no" if ans == "yes" else "yes"
                flipped_first = True
            state = engine.submit_answer(sid, ans)
        elif state["status"] == "guess":
            if state["guess"]["name"] == "Iron Man":
                state = engine.confirm_guess(sid, True)
                break
            state = engine.confirm_guess(sid, False)

    assert state["status"] == "won"
    assert state["guess"]["name"] == "Iron Man"


def test_nuanced_five_way_answers_work():
    """Probably Yes, Don't Know, and Probably No update beliefs cleanly."""
    df = pd.read_excel(DATASET_PATH, sheet_name="Anime & Manga")
    goku = df[df["Character"] == "Goku"].iloc[0]
    engine = MindGuessEngine(DATASET_PATH)

    state = engine.start_session(dataset_name="Anime & Manga")
    sid = state["session_id"]
    step = 0
    while state["status"] in {"question", "guess"} and step < 45:
        step += 1
        if state["status"] == "question":
            exact = _expected_answer_for_row(goku, state["question"])
            if step == 1:
                ans = "unknown"
            elif step == 2:
                ans = "probably_yes" if exact == "yes" else "probably_no"
            else:
                ans = exact
            state = engine.submit_answer(sid, ans)
        elif state["status"] == "guess":
            if state["guess"]["name"] == "Goku":
                state = engine.confirm_guess(sid, True)
                break
            state = engine.confirm_guess(sid, False)

    assert state["status"] == "won"
    assert state["guess"]["name"] == "Goku"


def test_no_matching_character_returns_friendly_state():
    """Heavy contradictions or rejecting all candidates leads safely to no_match."""
    engine = MindGuessEngine(DATASET_PATH)
    state = engine.start_session(dataset_name="Video Games")
    sid = state["session_id"]

    safety = 0
    while state["status"] in {"question", "guess"} and safety < 50:
        safety += 1
        if state["status"] == "question":
            state = engine.submit_answer(sid, "no")
        elif state["status"] == "guess":
            state = engine.confirm_guess(sid, False)

    assert state["status"] == "no_match"


def test_custom_multisheet_excel_without_hardcoding(tmp_path: Path):
    """Engine works cleanly on arbitrary Excel sheets with messy spacing and missing values."""
    custom_xlsx = tmp_path / "custom.xlsx"
    sheet1 = pd.DataFrame(
        {
            " Hero_Name ": ["  Alpha Bot ", " Beta Mage ", " Gamma Alien "],
            " Is_Robot ": [" YES ", "no", " No "],
            " Has_Magic ": ["no", " yes ", None],
            " Origin ": [" Lab ", " Tower", "Space "],
        }
    )
    sheet2 = pd.DataFrame(
        {
            " Pet ": ["Rex", "Whiskers"],
            " Barks ": ["yes", "no"],
        }
    )
    with pd.ExcelWriter(custom_xlsx, engine="openpyxl") as writer:
        sheet1.to_excel(writer, sheet_name="SciFi", index=False)
        sheet2.to_excel(writer, sheet_name="Pets", index=False)

    engine = MindGuessEngine(custom_xlsx)
    assert [d["name"] for d in engine.list_datasets()] == ["SciFi", "Pets"]

    state = engine.start_session(dataset_name="Pets")
    sid = state["session_id"]
    state = engine.submit_answer(sid, "yes")
    assert state["status"] == "guess"
    assert state["guess"]["name"] == "Rex"


def test_flask_api_datasets_and_undo():
    """Flask endpoints support multi-dataset listing, starting, nuanced answers, and undo."""
    app = create_app(DATASET_PATH)
    client = app.test_client()

    home = client.get("/")
    assert home.status_code == 200
    assert b"MIND GUESS" in home.data
    assert b"Anime &amp; Manga" in home.data

    ds_resp = client.get("/api/datasets").get_json()
    assert len(ds_resp["datasets"]) == 7

    start = client.post("/api/start", json={"dataset_name": "Anime & Manga"}).get_json()
    assert start["dataset_name"] == "Anime & Manga"
    sid = start["session_id"]
    first_q = start["question"]["id"]

    ans = client.post("/api/answer", json={"session_id": sid, "answer": "probably_yes"}).get_json()
    assert ans["questions_asked"] == 1
    assert ans["can_undo"] is True

    undo = client.post("/api/undo", json={"session_id": sid}).get_json()
    assert undo["questions_asked"] == 0
    assert undo["question"]["id"] == first_q


def test_terminal_game_with_sheet_selection_and_eof(tmp_path: Path):
    """CLI backend supports dataset selection, nuanced input, and clean exit."""
    df = pd.read_excel(DATASET_PATH, sheet_name="Cartoons & Disney")
    doraemon = df[df["Character"] == "Doraemon"].iloc[0]
    outputs: list[str] = []
    tested_invalid = False

    def fake_input(prompt: str) -> str:
        nonlocal tested_invalid
        if "Choose dataset" in prompt:
            return "Cartoons & Disney"
        if "Were you thinking of this character?" in prompt:
            return "yes" if "Doraemon" in "\n".join(outputs[-6:]) else "no"
        if "Play again?" in prompt:
            return "no"
        if "Answer [" in prompt:
            if not tested_invalid:
                tested_invalid = True
                return "invalid_cmd"
            for line in reversed(outputs):
                if line.startswith("[Attribute: ") and line.endswith("]"):
                    col = line[len("[Attribute: ") : -1]
                    q_prompt = outputs[-1]
                    val = str(doraemon[col]).strip().lower()
                    if val in {"yes", "no"}:
                        return val
                    return "yes" if val in q_prompt.lower() else "no"
        return "quit"

    code = run_terminal_game(DATASET_PATH, input_fn=fake_input, output_fn=outputs.append)
    assert code == 0
    joined = "\n".join(outputs)
    assert "Invalid input 'invalid_cmd'" in joined
    assert "Your character is: Doraemon" in joined

    # EOF test
    def eof(_: str) -> str:
        raise EOFError

    assert run_terminal_game(DATASET_PATH, input_fn=eof, output_fn=lambda _: None) == 0
    assert run_terminal_game(tmp_path / "none.xlsx", input_fn=eof, output_fn=lambda _: None) == 1
