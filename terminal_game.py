"""Dedicated terminal (CLI) backend for Mind Guess using the multi-dataset Bayesian engine."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Callable

from game_engine import MindGuessEngine

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET_PATH = BASE_DIR / "akinator_dataset.xlsx"

YES_INPUTS = {"yes", "y", "yeah", "yep", "true", "1"}
PROB_YES_INPUTS = {"probably_yes", "probably yes", "probably", "py", "2"}
UNKNOWN_INPUTS = {"unknown", "dont_know", "don't know", "dont know", "skip", "unsure", "?", "3"}
PROB_NO_INPUTS = {"probably_no", "probably no", "pn", "4"}
NO_INPUTS = {"no", "n", "nope", "false", "0", "5"}
UNDO_INPUTS = {"undo", "u", "back", "b"}
RESTART_INPUTS = {"restart", "r"}
QUIT_INPUTS = {"quit", "q", "exit"}


def _configure_utf8_stdio() -> None:
    """Ensure Windows terminals never crash on Unicode output."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _render_progress_bar(percent: int, width: int = 22) -> str:
    """Build a clean ASCII progress bar safe on every terminal."""
    clamped = max(0, min(100, percent))
    filled = round((clamped / 100) * width)
    return f"[{'#' * filled}{'-' * (width - filled)}] {clamped}%"


def _prompt_choice(
    prompt: str,
    valid_sets: dict[str, set[str]],
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
) -> str:
    """Read and validate a user command cleanly, returning its canonical action key."""
    while True:
        try:
            raw = input_fn(prompt)
        except EOFError:
            return "quit"
        except KeyboardInterrupt:
            output_fn("")
            return "quit"

        cleaned = raw.strip().lower()
        for action, tokens in valid_sets.items():
            if cleaned in tokens:
                return action

        allowed = ", ".join(action.upper() for action in valid_sets)
        output_fn(f"Invalid input '{raw.strip()}'. Please enter one of: {allowed}.")


def _select_dataset(
    engine: MindGuessEngine,
    requested_dataset: str | None,
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
) -> str | None:
    """Allow the player to choose any Excel worksheet dataset cleanly."""
    datasets = engine.list_datasets()
    if requested_dataset:
        return requested_dataset
    if len(datasets) <= 1:
        return datasets[0]["name"]

    output_fn("\nAvailable Datasets in Excel:")
    for idx, ds in enumerate(datasets, start=1):
        output_fn(
            f"  {idx}. {ds['name']} ({ds['total_characters']} characters, "
            f"{len(ds['attribute_columns'])} attributes)"
        )

    while True:
        try:
            raw = input_fn(f"Choose dataset [1-{len(datasets)}, Enter for 1, or 'q' to quit]: ")
        except (EOFError, KeyboardInterrupt):
            return None
        cleaned = raw.strip().lower()
        if cleaned in QUIT_INPUTS:
            return None
        if cleaned == "":
            return datasets[0]["name"]
        if cleaned.isdigit():
            choice = int(cleaned)
            if 1 <= choice <= len(datasets):
                return datasets[choice - 1]["name"]
        for ds in datasets:
            if ds["name"].lower() == cleaned:
                return ds["name"]
        output_fn("Invalid selection. Enter a dataset number or name.")


def run_terminal_game(
    dataset_path: str | Path = DEFAULT_DATASET_PATH,
    dataset_name: str | None = None,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> int:
    """Run the interactive terminal version of Mind Guess without errors."""
    _configure_utf8_stdio()

    try:
        engine = MindGuessEngine(dataset_path)
    except Exception as exc:
        output_fn(f"Error loading dataset '{dataset_path}': {exc}")
        return 1

    datasets = engine.list_datasets()
    total_all = sum(d["total_characters"] for d in datasets)
    output_fn("=" * 62)
    output_fn("WELCOME TO MIND GUESS! (Bayesian Terminal Edition)")
    output_fn(f"Loaded {len(datasets)} dataset(s) ({total_all} total entries across workbook).")
    output_fn(
        "Answers: [1/y] Yes | [2/py] Probably Yes | [3/?] Don't Know | [4/pn] Probably No | [5/n] No"
    )
    output_fn("Extra:   [u] Undo | [r] Restart | [q] Quit")
    output_fn("=" * 62)

    active_dataset = _select_dataset(engine, dataset_name, input_fn, output_fn)
    if active_dataset is None:
        output_fn("Thanks for playing Mind Guess. Goodbye!")
        return 0

    while True:
        try:
            state = engine.start_session(dataset_name=active_dataset)
        except Exception as exc:
            output_fn(f"Error starting dataset '{active_dataset}': {exc}")
            return 1
        session_id = state["session_id"]

        while True:
            status = state["status"]

            if status == "question":
                q = state["question"]
                bar = _render_progress_bar(state["progress_percent"])
                noun = "suspect" if state["remaining_count"] == 1 else "suspects"
                output_fn("")
                output_fn(
                    f"Q{state['question_number']} | {state['remaining_count']} prime {noun} | "
                    f"Confidence {state['confidence_percent']}% | {bar}"
                )
                output_fn(f"[Thinking] {state['reasoning']}")
                output_fn(f"[Attribute: {q['column']}]")
                output_fn(f"-> {q['prompt']}")

                action = _prompt_choice(
                    "Answer [y / py / ? / pn / n / undo / restart / quit]: ",
                    {
                        "yes": YES_INPUTS,
                        "probably_yes": PROB_YES_INPUTS,
                        "unknown": UNKNOWN_INPUTS,
                        "probably_no": PROB_NO_INPUTS,
                        "no": NO_INPUTS,
                        "undo": UNDO_INPUTS,
                        "restart": RESTART_INPUTS,
                        "quit": QUIT_INPUTS,
                    },
                    input_fn,
                    output_fn,
                )
                if action == "quit":
                    output_fn("\nThanks for playing Mind Guess. Goodbye!")
                    return 0
                if action == "restart":
                    output_fn("\nRestarting round...")
                    state = engine.start_session(dataset_name=active_dataset)
                    session_id = state["session_id"]
                    continue
                if action == "undo":
                    if not state["can_undo"]:
                        output_fn("Nothing to undo yet.")
                    else:
                        state = engine.undo(session_id)
                    continue
                state = engine.submit_answer(session_id, action)

            elif status == "guess":
                guess = state["guess"]
                output_fn("")
                output_fn("-" * 62)
                output_fn(f"I GUESSED IT!  (Confidence: {guess['confidence_percent']}%)")
                output_fn(f"Your character is: {guess['name']}")
                sim = guess.get("similar_remaining_count", 0)
                if sim > 0:
                    output_fn(f"({sim} other close candidate(s) remain in contention.)")
                traits = ", ".join(f"{k}: {v}" for k, v in guess["attributes"].items())
                output_fn(f"Traits -> {traits}")
                output_fn("-" * 62)

                action = _prompt_choice(
                    "Were you thinking of this character? [YES / NO / UNDO / QUIT]: ",
                    {
                        "yes": YES_INPUTS,
                        "no": NO_INPUTS,
                        "undo": UNDO_INPUTS,
                        "quit": QUIT_INPUTS,
                    },
                    input_fn,
                    output_fn,
                )
                if action == "quit":
                    output_fn("\nThanks for playing Mind Guess. Goodbye!")
                    return 0
                if action == "undo":
                    state = engine.undo(session_id)
                    continue
                state = engine.confirm_guess(session_id, action == "yes")

            elif status == "won":
                guess = state["guess"]
                output_fn("")
                output_fn(
                    f"Awesome! Guessed {guess['name']} in {state['questions_asked']} question(s) "
                    f"with {guess['confidence_percent']}% confidence!"
                )
                break

            elif status == "no_match":
                output_fn("")
                output_fn("Hmm, none of the remaining characters match closely enough.")
                if state["can_undo"]:
                    action = _prompt_choice(
                        "Undo last answer or continue? [UNDO / NO / QUIT]: ",
                        {
                            "undo": UNDO_INPUTS | YES_INPUTS,
                            "no": NO_INPUTS,
                            "quit": QUIT_INPUTS,
                        },
                        input_fn,
                        output_fn,
                    )
                    if action == "quit":
                        output_fn("\nThanks for playing Mind Guess. Goodbye!")
                        return 0
                    if action == "undo":
                        state = engine.undo(session_id)
                        continue
                break

        again = _prompt_choice(
            "\nPlay again? [YES / NO]: ",
            {"yes": YES_INPUTS, "no": NO_INPUTS | QUIT_INPUTS},
            input_fn,
            output_fn,
        )
        if again != "yes":
            output_fn("Thanks for playing Mind Guess!")
            return 0
        if dataset_name is None and len(datasets) > 1:
            next_ds = _select_dataset(engine, None, input_fn, output_fn)
            if next_ds is None:
                output_fn("Thanks for playing Mind Guess!")
                return 0
            active_dataset = next_ds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Mind Guess — Bayesian Terminal Edition")
    parser.add_argument(
        "--dataset",
        default=str(DEFAULT_DATASET_PATH),
        help="Path to the Excel dataset file (default: akinator_dataset.xlsx)",
    )
    parser.add_argument(
        "--sheet",
        default=None,
        help="Optional Excel worksheet name to start directly",
    )
    cli_args = parser.parse_args()
    raise SystemExit(run_terminal_game(cli_args.dataset, dataset_name=cli_args.sheet))
