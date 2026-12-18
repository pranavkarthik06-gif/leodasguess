"""Dedicated terminal (CLI) backend for Mind Guess using MindGuessEngine."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Callable

from game_engine import MindGuessEngine

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET_PATH = BASE_DIR / "akinator_dataset.xlsx"

YES_INPUTS = {"yes", "y", "yeah", "yep", "true", "1"}
NO_INPUTS = {"no", "n", "nope", "false", "0"}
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


def run_terminal_game(
    dataset_path: str | Path = DEFAULT_DATASET_PATH,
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

    summary = engine.dataset_summary()
    output_fn("=" * 54)
    output_fn("WELCOME TO MIND GUESS! (Terminal Edition)")
    output_fn(
        f"Loaded {summary['total_characters']} characters and "
        f"{len(summary['attribute_columns'])} attributes."
    )
    output_fn("Commands during questions: YES (y), NO (n), UNDO (u), RESTART (r), QUIT (q)")
    output_fn("=" * 54)

    while True:
        state = engine.start_session()
        session_id = state["session_id"]

        while True:
            status = state["status"]

            if status == "question":
                q = state["question"]
                bar = _render_progress_bar(state["progress_percent"])
                noun = "possibility" if state["remaining_count"] == 1 else "possibilities"
                output_fn("")
                output_fn(f"Question {state['question_number']} | {state['remaining_count']} {noun} left | {bar}")
                output_fn(f"[Attribute: {q['column']}]")
                output_fn(f"-> {q['prompt']}")

                action = _prompt_choice(
                    "Your answer [YES / NO / UNDO / RESTART / QUIT]: ",
                    {
                        "yes": YES_INPUTS,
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
                    state = engine.start_session()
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
                output_fn("-" * 54)
                output_fn("I GUESSED IT!")
                output_fn(f"Your character is: {guess['name']}")
                sim = guess.get("similar_remaining_count", 0)
                if sim > 0:
                    output_fn(f"({sim} other character(s) in the dataset share these exact traits.)")
                traits = ", ".join(f"{k}: {v}" for k, v in guess["attributes"].items())
                output_fn(f"Traits -> {traits}")
                output_fn("-" * 54)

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
                    f"Awesome! Guessed {guess['name']} in {state['questions_asked']} question(s)!"
                )
                break

            elif status == "no_match":
                output_fn("")
                output_fn("Hmm, I couldn't find a matching character in the dataset.")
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Mind Guess — Terminal Edition")
    parser.add_argument(
        "--dataset",
        default=str(DEFAULT_DATASET_PATH),
        help="Path to the Excel dataset file (default: akinator_dataset.xlsx)",
    )
    cli_args = parser.parse_args()
    raise SystemExit(run_terminal_game(cli_args.dataset))
