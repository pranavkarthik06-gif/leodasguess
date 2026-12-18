"""Core dataset loading, normalization, and entropy-based guessing engine for Mind Guess."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import re
from typing import Any
import uuid

import pandas as pd

YES_VALUES = {"yes", "y", "true", "1", "1.0"}
NO_VALUES = {"no", "n", "false", "0", "0.0"}
MISSING_TOKENS = {"", "nan", "none", "null", "na", "n/a", "unknown", "?"}
VOWELS = {"a", "e", "i", "o", "u"}
ROLE_SUFFIXES = ("or", "er", "ist", "ian", "ant", "ent", "man", "woman", "boy", "girl")
CATCHALL_VALUES = {"other", "others", "misc", "miscellaneous", "none"}


def _clean_text(value: Any) -> str | None:
    """Normalize a cell value to a trimmed string, or None if missing."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if pd.isna(value):
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    if text.lower() in MISSING_TOKENS:
        return None
    return text


def _humanize_identifier(name: str) -> str:
    """Convert column names like 'Has_Powers' or 'HasPowers' into clean words."""
    spaced = name.replace("_", " ").replace("-", " ")
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", spaced)
    return re.sub(r"\s+", " ", spaced).strip()


def _indefinite_article(phrase: str) -> str:
    """Return 'an' or 'a' for an English noun phrase."""
    first = phrase.lstrip().lower()
    if not first:
        return "a"
    return "an" if first[0] in VOWELS else "a"


@dataclass(frozen=True)
class Question:
    """Represents a single Yes/No question mapped to an Excel column."""

    id: str
    column: str
    kind: str  # "binary" or "categorical"
    target_value: str | None
    prompt: str


@dataclass
class CharacterRecord:
    """Normalized representation of a single character row from Excel."""

    index: int
    name: str
    raw_attributes: dict[str, str | None]
    normalized_attributes: dict[str, str | None]


class MindGuessDataset:
    """Loads and normalizes an Excel character dataset without hardcoding schemas."""

    def __init__(self, excel_path: str | Path) -> None:
        self.excel_path = Path(excel_path)
        if not self.excel_path.exists():
            raise FileNotFoundError(f"Dataset file not found: {self.excel_path}")

        raw_df = pd.read_excel(self.excel_path)
        raw_df = raw_df.dropna(axis=1, how="all").copy()
        if raw_df.empty or len(raw_df.columns) < 2:
            raise ValueError("Excel dataset must contain a character column and at least one attribute column.")

        # Clean column names while preserving unique identifiers
        cleaned_cols: list[str] = []
        seen_cols: dict[str, int] = {}
        for col in raw_df.columns:
            base = re.sub(r"\s+", " ", str(col)).strip() or "Attribute"
            count = seen_cols.get(base, 0)
            seen_cols[base] = count + 1
            cleaned_cols.append(base if count == 0 else f"{base}_{count + 1}")
        raw_df.columns = cleaned_cols

        self.name_column = self._detect_name_column(raw_df)
        self.attribute_columns = [c for c in raw_df.columns if c != self.name_column]

        # Normalize rows and drop rows without a valid character name
        self.records: list[CharacterRecord] = []
        column_types: dict[str, str] = {}
        column_values: dict[str, list[str]] = {}

        # First pass: clean text per column
        cleaned_rows: list[dict[str, str | None]] = []
        for _, row in raw_df.iterrows():
            char_name = _clean_text(row[self.name_column])
            if not char_name:
                continue
            cleaned_row: dict[str, str | None] = {self.name_column: char_name}
            for col in self.attribute_columns:
                cleaned_row[col] = _clean_text(row[col])
            cleaned_rows.append(cleaned_row)

        if not cleaned_rows:
            raise ValueError("Excel dataset contains no valid character rows.")

        # Detect binary vs categorical columns and collect distinct values
        for col in self.attribute_columns:
            non_missing = [r[col] for r in cleaned_rows if r[col] is not None]
            lower_set = {v.lower() for v in non_missing}
            if lower_set and lower_set <= (YES_VALUES | NO_VALUES):
                column_types[col] = "binary"
                column_values[col] = ["yes", "no"]
            else:
                column_types[col] = "categorical"
                seen_order: dict[str, str] = {}
                for v in non_missing:
                    key = v.lower()
                    if key not in seen_order:
                        seen_order[key] = v
                column_values[col] = list(seen_order.values())

        self.column_types = column_types
        self.column_values = column_values

        # Build normalized CharacterRecord objects
        for idx, r in enumerate(cleaned_rows):
            raw_attrs: dict[str, str | None] = {}
            norm_attrs: dict[str, str | None] = {}
            for col in self.attribute_columns:
                val = r[col]
                raw_attrs[col] = val
                if val is None:
                    norm_attrs[col] = None
                elif column_types[col] == "binary":
                    low = val.lower()
                    norm_attrs[col] = "yes" if low in YES_VALUES else "no"
                else:
                    norm_attrs[col] = val.lower()
            self.records.append(
                CharacterRecord(
                    index=idx,
                    name=str(r[self.name_column]),
                    raw_attributes=raw_attrs,
                    normalized_attributes=norm_attrs,
                )
            )

        self.questions: list[Question] = self._build_questions()

    def _detect_name_column(self, df: pd.DataFrame) -> str:
        """Automatically identify the character name column."""
        best_col = df.columns[0]
        best_score = -1.0
        for idx, col in enumerate(df.columns):
            vals = [_clean_text(v) for v in df[col].tolist()]
            non_missing = [v for v in vals if v is not None]
            if not non_missing:
                continue
            lower_set = {v.lower() for v in non_missing}
            if lower_set <= (YES_VALUES | NO_VALUES):
                continue
            uniqueness = len(lower_set) / len(non_missing)
            # Slight preference for earlier columns when uniqueness is tied
            score = uniqueness - idx * 0.001
            if score > best_score:
                best_score = score
                best_col = col
        return best_col

    def _build_questions(self) -> list[Question]:
        """Generate Yes/No questions dynamically from Excel attribute columns."""
        questions: list[Question] = []
        for col in self.attribute_columns:
            col_type = self.column_types[col]
            if col_type == "binary":
                present = {
                    rec.normalized_attributes[col]
                    for rec in self.records
                    if rec.normalized_attributes[col] is not None
                }
                if len(present) < 2:
                    continue
                questions.append(
                    Question(
                        id=f"bin::{col}",
                        column=col,
                        kind="binary",
                        target_value=None,
                        prompt=self._format_binary_prompt(col),
                    )
                )
            else:
                distinct_vals = self.column_values[col]
                if len(distinct_vals) < 2:
                    continue
                for val in distinct_vals:
                    questions.append(
                        Question(
                            id=f"cat::{col}::{val.lower()}",
                            column=col,
                            kind="categorical",
                            target_value=val,
                            prompt=self._format_categorical_prompt(col, val, distinct_vals),
                        )
                    )
        return questions

    @staticmethod
    def _format_binary_prompt(col: str) -> str:
        """Turn an arbitrary binary column name into a natural Yes/No question."""
        label = _humanize_identifier(col)
        lower = label.lower()

        if lower.startswith("has "):
            rest = label[4:].strip()
            return f"Does your character have {rest}?"
        if lower.startswith("is "):
            rest = label[3:].strip()
            return f"Is your character {rest}?"
        if lower.startswith("can "):
            rest = label[4:].strip()
            return f"Can your character {rest}?"
        if lower.startswith("uses "):
            rest = label[5:].strip()
            return f"Does your character use {rest}?"
        if lower.startswith("wears "):
            rest = label[6:].strip()
            return f"Does your character wear {rest}?"

        words = label.split()
        if len(words) == 1 and lower.endswith(ROLE_SUFFIXES):
            article = _indefinite_article(label)
            return f"Is your character {article} {label}?"

        return f"Is your character {label}?"

    @staticmethod
    def _format_categorical_prompt(col: str, val: str, all_vals: list[str]) -> str:
        """Turn a categorical column value into an unambiguous Yes/No question."""
        col_label = _humanize_identifier(col)
        if val.lower() in CATCHALL_VALUES:
            others = [v for v in all_vals if v.lower() != val.lower()]
            if others:
                listed = ", ".join(others[:4])
                suffix = ", etc." if len(others) > 4 else ""
                return f"Is your character's {col_label} '{val}' (not {listed}{suffix})?"
            return f"Is your character's {col_label} '{val}'?"

        if col_label.lower() == "universe":
            return f"Is your character from the {val} Universe?"
        return f"Is your character's {col_label} {val}?"


@dataclass
class HistoryStep:
    """Stores a turn for undo support and answer summary."""

    question_id: str | None
    question_prompt: str | None
    column: str | None
    answer: str  # "yes", "no", or "reject_guess"
    rejected_character: str | None
    previous_candidates: list[int]
    previous_asked_ids: set[str]
    previous_rejected: set[int]


@dataclass
class GameSession:
    """Tracks state for one interactive Mind Guess session."""

    session_id: str
    dataset: MindGuessDataset
    candidate_indices: list[int]
    asked_question_ids: set[str] = field(default_factory=set)
    rejected_indices: set[int] = field(default_factory=set)
    history: list[HistoryStep] = field(default_factory=list)
    current_question: Question | None = None
    current_guess_index: int | None = None
    status: str = "question"  # "question", "guess", "won", "no_match"
    questions_asked_count: int = 0
    matched_count: int = 0

    def active_candidates(self) -> list[int]:
        return [idx for idx in self.candidate_indices if idx not in self.rejected_indices]


class MindGuessEngine:
    """Manages active Mind Guess sessions over a loaded Excel dataset."""

    def __init__(self, excel_path: str | Path = "akinator_dataset.xlsx") -> None:
        self.dataset = MindGuessDataset(excel_path)
        self.question_map = {q.id: q for q in self.dataset.questions}
        self.sessions: dict[str, GameSession] = {}

    def dataset_summary(self) -> dict[str, Any]:
        return {
            "total_characters": len(self.dataset.records),
            "name_column": self.dataset.name_column,
            "attribute_columns": self.dataset.attribute_columns,
            "total_questions": len(self.dataset.questions),
        }

    def start_session(self) -> dict[str, Any]:
        session_id = str(uuid.uuid4())
        all_indices = [rec.index for rec in self.dataset.records]
        session = GameSession(
            session_id=session_id,
            dataset=self.dataset,
            candidate_indices=all_indices,
        )
        self.sessions[session_id] = session
        self._advance_state(session)
        return self.serialize_state(session)

    def get_session(self, session_id: str) -> GameSession:
        if session_id not in self.sessions:
            raise KeyError("Session not found or expired.")
        return self.sessions[session_id]

    def submit_answer(self, session_id: str, answer: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.status != "question" or session.current_question is None:
            raise ValueError("No active question to answer in this session.")

        norm_ans = answer.strip().lower()
        if norm_ans in YES_VALUES:
            norm_ans = "yes"
        elif norm_ans in NO_VALUES:
            norm_ans = "no"
        else:
            raise ValueError("Answer must be 'yes' or 'no'.")

        q = session.current_question
        session.history.append(
            HistoryStep(
                question_id=q.id,
                question_prompt=q.prompt,
                column=q.column,
                answer=norm_ans,
                rejected_character=None,
                previous_candidates=list(session.candidate_indices),
                previous_asked_ids=set(session.asked_question_ids),
                previous_rejected=set(session.rejected_indices),
            )
        )

        session.asked_question_ids.add(q.id)
        # If a categorical question is answered YES, all other values of the same column are implied NO
        if q.kind == "categorical" and norm_ans == "yes":
            for other_q in self.dataset.questions:
                if other_q.column == q.column:
                    session.asked_question_ids.add(other_q.id)

        session.candidate_indices = self._filter_candidates(session.candidate_indices, q, norm_ans)
        session.questions_asked_count += 1
        session.current_question = None

        self._advance_state(session)
        return self.serialize_state(session)

    def confirm_guess(self, session_id: str, correct: bool) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.status != "guess" or session.current_guess_index is None:
            raise ValueError("No active character prediction to confirm.")

        guessed_rec = self.dataset.records[session.current_guess_index]
        if correct:
            session.status = "won"
            return self.serialize_state(session)

        # User said NO, TRY AGAIN: record rejection and try to ask more questions or guess next match
        session.history.append(
            HistoryStep(
                question_id=None,
                question_prompt=None,
                column=None,
                answer="reject_guess",
                rejected_character=guessed_rec.name,
                previous_candidates=list(session.candidate_indices),
                previous_asked_ids=set(session.asked_question_ids),
                previous_rejected=set(session.rejected_indices),
            )
        )
        session.rejected_indices.add(session.current_guess_index)
        session.current_guess_index = None
        self._advance_state(session)
        return self.serialize_state(session)

    def undo(self, session_id: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        if not session.history:
            return self.serialize_state(session)

        last = session.history.pop()
        session.candidate_indices = list(last.previous_candidates)
        session.asked_question_ids = set(last.previous_asked_ids)
        session.rejected_indices = set(last.previous_rejected)
        if last.question_id is not None:
            session.questions_asked_count = max(0, session.questions_asked_count - 1)
        session.current_question = None
        session.current_guess_index = None
        self._advance_state(session)
        return self.serialize_state(session)

    def _matches_question(self, rec: CharacterRecord, q: Question, answer: str) -> bool | None:
        """Return True if record matches answer, False if contradicts, None if attribute missing."""
        val = rec.normalized_attributes.get(q.column)
        if val is None:
            return None
        if q.kind == "binary":
            return val == answer
        target = (q.target_value or "").lower()
        if answer == "yes":
            return val == target
        return val != target

    def _filter_candidates(self, indices: list[int], q: Question, answer: str) -> list[int]:
        """Filter candidate indices for a Yes/No answer while tolerating missing Excel values."""
        kept: list[int] = []
        for idx in indices:
            match = self._matches_question(self.dataset.records[idx], q, answer)
            if match is True or match is None:
                kept.append(idx)
        return kept

    def _score_question(self, active: list[int], q: Question) -> tuple[float, int, int]:
        """Score a question by weighted Shannon entropy so splits are balanced and informative."""
        n = len(active)
        if n <= 1:
            return (0.0, 0, 0)

        yes_count = 0
        no_count = 0
        for idx in active:
            match = self._matches_question(self.dataset.records[idx], q, "yes")
            if match is True:
                yes_count += 1
            elif match is False:
                no_count += 1

        if yes_count == 0 or no_count == 0:
            return (0.0, yes_count, no_count)

        known = yes_count + no_count
        py = yes_count / known
        pn = no_count / known
        entropy = -(py * math.log2(py) + pn * math.log2(pn))
        coverage = known / n
        return (entropy * coverage, yes_count, no_count)

    def _select_best_question(self, session: GameSession) -> Question | None:
        """Choose the unanswered question that splits remaining characters most evenly."""
        active = session.active_candidates()
        if len(active) <= 1:
            return None

        best_q: Question | None = None
        best_key: tuple[float, int] = (0.0, -10**9)

        for q in self.dataset.questions:
            if q.id in session.asked_question_ids:
                continue
            score, yes_count, no_count = self._score_question(active, q)
            if score <= 0.0:
                continue
            # Prefer higher entropy*coverage, tie-break by smaller |yes - no|
            rank_key = (round(score, 9), -abs(yes_count - no_count))
            if rank_key > best_key:
                best_key = rank_key
                best_q = q

        return best_q

    def _rank_candidates(self, session: GameSession, active: list[int]) -> list[int]:
        """Order remaining candidates by how explicitly they matched answered questions."""
        answered_steps = [h for h in session.history if h.question_id is not None]

        def score_record(idx: int) -> tuple[int, int]:
            rec = self.dataset.records[idx]
            explicit_matches = 0
            known_attrs = sum(1 for v in rec.normalized_attributes.values() if v is not None)
            for step in answered_steps:
                q = self.question_map.get(step.question_id or "")
                if q and self._matches_question(rec, q, step.answer) is True:
                    explicit_matches += 1
            return (explicit_matches, known_attrs)

        return sorted(active, key=score_record, reverse=True)

    def _advance_state(self, session: GameSession) -> None:
        """Update session status to the next question, guess, or no-match state."""
        active = session.active_candidates()
        if not active:
            session.status = "no_match"
            session.current_question = None
            session.current_guess_index = None
            return

        if len(active) == 1:
            session.status = "guess"
            session.current_question = None
            session.current_guess_index = active[0]
            return

        next_q = self._select_best_question(session)
        if next_q is not None:
            session.status = "question"
            session.current_question = next_q
            session.current_guess_index = None
            return

        # Multiple candidates remain with identical known attributes; predict the best-ranked match
        ranked = self._rank_candidates(session, active)
        session.status = "guess"
        session.current_question = None
        session.current_guess_index = ranked[0]

    def serialize_state(self, session: GameSession) -> dict[str, Any]:
        """Convert session state into a clean JSON-serializable payload for the UI/API."""
        active = session.active_candidates()
        total_chars = len(self.dataset.records)
        narrowed = total_chars - len(active)
        progress_pct = int(round((narrowed / max(1, total_chars - 1)) * 100))
        if session.status in {"guess", "won"} and len(active) <= 1:
            progress_pct = 100
        progress_pct = max(5 if session.questions_asked_count > 0 else 0, min(100, progress_pct))

        question_payload = None
        if session.current_question is not None:
            q = session.current_question
            question_payload = {
                "id": q.id,
                "column": q.column,
                "prompt": q.prompt,
                "kind": q.kind,
                "target_value": q.target_value,
            }

        guess_payload = None
        if session.current_guess_index is not None:
            rec = self.dataset.records[session.current_guess_index]
            guess_payload = {
                "name": rec.name,
                "attributes": {
                    col: (val if val is not None else "Unknown")
                    for col, val in rec.raw_attributes.items()
                },
                "similar_remaining_count": max(0, len(active) - 1),
                "remaining_candidates": [self.dataset.records[i].name for i in active],
            }

        answered_log = [
            {
                "question": step.question_prompt,
                "column": step.column,
                "answer": step.answer.upper(),
            }
            for step in session.history
            if step.question_id is not None
        ]

        return {
            "session_id": session.session_id,
            "status": session.status,
            "question_number": session.questions_asked_count + (1 if session.status == "question" else 0),
            "questions_asked": session.questions_asked_count,
            "remaining_count": len(active),
            "total_characters": total_chars,
            "progress_percent": progress_pct,
            "can_undo": len(session.history) > 0,
            "question": question_payload,
            "guess": guess_payload,
            "answered_log": answered_log,
            "rejected_characters": [self.dataset.records[i].name for i in sorted(session.rejected_indices)],
        }
