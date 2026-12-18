"""Mind Guess — Multi-dataset Bayesian Akinator web app backed by Flask and Pandas."""

from __future__ import annotations

import argparse
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from game_engine import MindGuessEngine

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET_PATH = BASE_DIR / "akinator_dataset.xlsx"


def create_app(dataset_path: str | Path = DEFAULT_DATASET_PATH) -> Flask:
    """Create and configure the Flask application for Mind Guess."""
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
    engine = MindGuessEngine(dataset_path)
    app.config["MIND_GUESS_ENGINE"] = engine

    @app.get("/")
    def index():
        datasets = engine.list_datasets()
        summary = engine.dataset_summary()
        return render_template("index.html", summary=summary, datasets=datasets)

    @app.get("/api/info")
    def dataset_info():
        dataset_name = request.args.get("dataset")
        try:
            return jsonify(engine.dataset_summary(dataset_name))
        except KeyError as exc:
            return jsonify({"error": str(exc)}), 404

    @app.get("/api/datasets")
    def list_datasets():
        return jsonify({"datasets": engine.list_datasets()})

    @app.post("/api/start")
    def start_game():
        payload = request.get_json(silent=True) or {}
        dataset_name = payload.get("dataset_name")
        try:
            state = engine.start_session(dataset_name=dataset_name)
            return jsonify(state)
        except KeyError as exc:
            return jsonify({"error": str(exc)}), 404

    @app.post("/api/answer")
    def submit_answer():
        payload = request.get_json(silent=True) or {}
        session_id = payload.get("session_id")
        answer = payload.get("answer")
        if not session_id or not isinstance(answer, str):
            return jsonify({"error": "Both 'session_id' and 'answer' are required."}), 400
        try:
            state = engine.submit_answer(session_id, answer)
            return jsonify(state)
        except KeyError as exc:
            return jsonify({"error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/confirm")
    def confirm_guess():
        payload = request.get_json(silent=True) or {}
        session_id = payload.get("session_id")
        correct = payload.get("correct")
        if not session_id or not isinstance(correct, bool):
            return jsonify({"error": "Both 'session_id' and boolean 'correct' are required."}), 400
        try:
            state = engine.confirm_guess(session_id, correct)
            return jsonify(state)
        except KeyError as exc:
            return jsonify({"error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/undo")
    def undo_step():
        payload = request.get_json(silent=True) or {}
        session_id = payload.get("session_id")
        if not session_id:
            return jsonify({"error": "'session_id' is required."}), 400
        try:
            state = engine.undo(session_id)
            return jsonify(state)
        except KeyError as exc:
            return jsonify({"error": str(exc)}), 404

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Mind Guess — Akinator-style guessing game")
    parser.add_argument("--cli", action="store_true", help="Run in terminal mode instead of the web UI")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface for the Flask server")
    parser.add_argument("--port", type=int, default=5000, help="Port for the Flask server")
    args = parser.parse_args()

    if args.cli:
        from terminal_game import run_terminal_game

        raise SystemExit(run_terminal_game())
    else:
        flask_app = create_app()
        print(f"Starting Mind Guess web app at http://{args.host}:{args.port}")
        flask_app.run(host=args.host, port=args.port, debug=False)
