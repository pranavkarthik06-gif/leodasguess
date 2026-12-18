"""Probabilistic Bayesian guessing engine and multi-sheet Excel loader for Mind Guess."""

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

# Likelihood model (p_if_match, p_if_mismatch) for 5-way Akinator answers
ANSWER_LIKELIHOODS: dict[str, tuple[float, float]] = {
    "yes": (0.95, 0.03),
    "probably_yes": (0.76, 0.22),
    "unknown": (1.0, 1.0),
    "probably_no": (0.22, 0.76),
    "no": (0.03, 0.95),
}

ANSWER_ALIASES: dict[str, str] = {
    "yes": "yes",
    "y": "yes",
    "yeah": "yes",
    "yep": "yes",
    "1": "yes",
    "true": "yes",
    "probably_yes": "probably_yes",
    "probably yes": "probably_yes",
    "probably": "probably_yes",
    "py": "probably_yes",
    "maybe_yes": "probably_yes",
    "unknown": "unknown",
    "dont_know": "unknown",
    "don't know": "unknown",
    "dont know": "unknown",
    "skip": "unknown",
    "unsure": "unknown",
    "?": "unknown",
    "probably_no": "probably_no",
    "probably no": "probably_no",
    "pn": "probably_no",
    "maybe_no": "probably_no",
    "no": "no",
    "n": "no",
    "nope": "no",
    "0": "no",
    "false": "no",
}


def normalize_answer_token(raw: str) -> str:
    """Normalize any supported user answer string to a canonical 5-way token."""
    key = re.sub(r"\s+", " ", raw).strip().lower()
    if key in ANSWER_ALIASES:
        return ANSWER_ALIASES[key]
    raise ValueError(
        "Answer must be one of: yes, probably_yes, unknown, probably_no, no."
    )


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
    """Normalized representation of a single character row from an Excel sheet."""

    index: int
    name: str
    raw_attributes: dict[str, str | None]
    normalized_attributes: dict[str, str | None]


class MindGuessDataset:
    """Loads and normalizes a single worksheet of character data without hardcoding."""

    def __init__(
        self,
        df: pd.DataFrame,
        sheet_name: str = "Sheet1",
        source_path: str | Path = "akinator_dataset.xlsx",
    ) -> None:
        self.sheet_name = sheet_name
        self.excel_path = Path(source_path)

        raw_df = df.dropna(axis=1, how="all").copy()
        if raw_df.empty or len(raw_df.columns) < 2:
            raise ValueError(
                f"Sheet '{sheet_name}' must contain a character column and at least one attribute column."
            )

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
            raise ValueError(f"Sheet '{sheet_name}' contains no valid character rows.")

        column_types: dict[str, str] = {}
        column_values: dict[str, list[str]] = {}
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
        self.records: list[CharacterRecord] = []

        for idx, r in enumerate(cleaned_rows):
            raw_attrs: dict[str, str | None] = {}
            norm_attrs: dict[str, str | None] = {}
            for col in self.attribute_columns:
                val = r[col]
                raw_attrs[col] = val
                if val is None:
                    norm_attrs[col] = None
                elif column_types[col] == "binary":
                    norm_attrs[col] = "yes" if val.lower() in YES_VALUES else "no"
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

    @classmethod
    def from_excel(cls, excel_path: str | Path, sheet_name: str | int = 0) -> "MindGuessDataset":
        path = Path(excel_path)
        if not path.exists():
            raise FileNotFoundError(f"Dataset file not found: {path}")
        df = pd.read_excel(path, sheet_name=sheet_name)
        label = sheet_name if isinstance(sheet_name, str) else "Sheet1"
        return cls(df=df, sheet_name=label, source_path=path)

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
            return f"Does your character have {label[4:].strip()}?"
        if lower.startswith("is "):
            return f"Is your character {label[3:].strip()}?"
        if lower.startswith("can "):
            return f"Can your character {label[4:].strip()}?"
        if lower.startswith("uses "):
            return f"Does your character use {label[5:].strip()}?"
        if lower.startswith("wears "):
            return f"Does your character wear {label[6:].strip()}?"
        if lower.startswith("born "):
            return f"Was your character {label}?"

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
        if col_label.lower() == "primary color":
            return f"Is your character's primary color {val}?"
        return f"Is your character's {col_label} {val}?"

    def summary(self) -> dict[str, Any]:
        return {
            "name": self.sheet_name,
            "total_characters": len(self.records),
            "name_column": self.name_column,
            "attribute_columns": self.attribute_columns,
            "total_questions": len(self.questions),
            "sample_characters": [r.name for r in self.records[:6]],
        }


@dataclass
class HistoryStep:
    """Stores a reversible turn for undo support and reasoning trace."""

    question_id: str | None
    question_prompt: str | None
    column: str | None
    answer: str
    rejected_character: str | None
    previous_beliefs: dict[int, float]
    previous_asked_ids: set[str]
    previous_rejected: set[int]
    previous_match_counts: dict[int, tuple[int, int]]


@dataclass
class GameSession:
    """Tracks independent Bayesian belief state for one Mind Guess session."""

    session_id: str
    dataset: MindGuessDataset
    beliefs: dict[int, float]
    match_counts: dict[int, tuple[int, int]]  # idx -> (explicit_matches, explicit_mismatches)
    asked_question_ids: set[str] = field(default_factory=set)
    rejected_indices: set[int] = field(default_factory=set)
    history: list[HistoryStep] = field(default_factory=list)
    current_question: Question | None = None
    current_guess_index: int | None = None
    status: str = "question"  # "question", "guess", "won", "no_match"
    questions_asked_count: int = 0
    reasoning: str = "Initializing probability space..."


class MindGuessEngine:
    """Multi-dataset Bayesian inference engine that reasons independently over Excel sheets."""

    def __init__(self, excel_path: str | Path = "akinator_dataset.xlsx") -> None:
        self.excel_path = Path(excel_path)
        if not self.excel_path.exists():
            raise FileNotFoundError(f"Dataset file not found: {self.excel_path}")

        self.datasets: dict[str, MindGuessDataset] = {}
        xl = pd.ExcelFile(self.excel_path)
        for sheet_name in xl.sheet_names:
            df = xl.parse(sheet_name)
            try:
                ds = MindGuessDataset(df=df, sheet_name=str(sheet_name), source_path=self.excel_path)
                self.datasets[ds.sheet_name] = ds
            except ValueError:
                continue

        if not self.datasets:
            raise ValueError("Workbook contains no valid character datasets.")

        self.default_dataset_name = next(iter(self.datasets))
        self.dataset = self.datasets[self.default_dataset_name]
        self.sessions: dict[str, GameSession] = {}

    def list_datasets(self) -> list[dict[str, Any]]:
        """Return summary metadata for every dataset worksheet in the workbook."""
        return [ds.summary() for ds in self.datasets.values()]

    def dataset_summary(self, dataset_name: str | None = None) -> dict[str, Any]:
        ds = self._resolve_dataset(dataset_name)
        info = ds.summary()
        info["datasets"] = self.list_datasets()
        return info

    def _resolve_dataset(self, dataset_name: str | None) -> MindGuessDataset:
        if not dataset_name:
            return self.datasets[self.default_dataset_name]
        if dataset_name in self.datasets:
            return self.datasets[dataset_name]
        lowered = dataset_name.strip().lower()
        for name, ds in self.datasets.items():
            if name.lower() == lowered:
                return ds
        raise KeyError(f"Dataset '{dataset_name}' not found in workbook.")

    def start_session(self, dataset_name: str | None = None) -> dict[str, Any]:
        ds = self._resolve_dataset(dataset_name)
        session_id = str(uuid.uuid4())
        n = len(ds.records)
        uniform = 1.0 / n
        beliefs = {rec.index: uniform for rec in ds.records}
        match_counts = {rec.index: (0, 0) for rec in ds.records}

        session = GameSession(
            session_id=session_id,
            dataset=ds,
            beliefs=beliefs,
            match_counts=match_counts,
            reasoning=f"Scanning {n} characters across {len(ds.attribute_columns)} dimensions in '{ds.sheet_name}'.",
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

        norm_ans = normalize_answer_token(answer)
        q = session.current_question

        session.history.append(
            HistoryStep(
                question_id=q.id,
                question_prompt=q.prompt,
                column=q.column,
                answer=norm_ans,
                rejected_character=None,
                previous_beliefs=dict(session.beliefs),
                previous_asked_ids=set(session.asked_question_ids),
                previous_rejected=set(session.rejected_indices),
                previous_match_counts=dict(session.match_counts),
            )
        )

        session.asked_question_ids.add(q.id)
        # If a categorical question is definitively answered YES, sibling values are redundant
        if q.kind == "categorical" and norm_ans == "yes":
            for other_q in session.dataset.questions:
                if other_q.column == q.column:
                    session.asked_question_ids.add(other_q.id)

        self._bayesian_update(session, q, norm_ans)
        session.questions_asked_count += 1
        session.current_question = None

        self._advance_state(session)
        return self.serialize_state(session)

    def confirm_guess(self, session_id: str, correct: bool) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session.status != "guess" or session.current_guess_index is None:
            raise ValueError("No active character prediction to confirm.")

        guessed_rec = session.dataset.records[session.current_guess_index]
        if correct:
            session.status = "won"
            session.reasoning = f"Hypothesis confirmed: {guessed_rec.name}."
            return self.serialize_state(session)

        session.history.append(
            HistoryStep(
                question_id=None,
                question_prompt=None,
                column=None,
                answer="reject_guess",
                rejected_character=guessed_rec.name,
                previous_beliefs=dict(session.beliefs),
                previous_asked_ids=set(session.asked_question_ids),
                previous_rejected=set(session.rejected_indices),
                previous_match_counts=dict(session.match_counts),
            )
        )

        session.rejected_indices.add(session.current_guess_index)
        session.beliefs[session.current_guess_index] = 0.0
        self._normalize_beliefs(session.beliefs)
        session.current_guess_index = None
        session.reasoning = (
            f"Eliminated {guessed_rec.name}; re-evaluating remaining probability distribution."
        )

        self._advance_state(session, after_rejection=True)
        return self.serialize_state(session)

    def undo(self, session_id: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        if not session.history:
            return self.serialize_state(session)

        last = session.history.pop()
        session.beliefs = dict(last.previous_beliefs)
        session.asked_question_ids = set(last.previous_asked_ids)
        session.rejected_indices = set(last.previous_rejected)
        session.match_counts = dict(last.previous_match_counts)
        if last.question_id is not None:
            session.questions_asked_count = max(0, session.questions_asked_count - 1)
        session.current_question = None
        session.current_guess_index = None
        session.reasoning = "Reverted last step and restored prior belief state."
        self._advance_state(session)
        return self.serialize_state(session)

    @staticmethod
    def _matches_question(rec: CharacterRecord, q: Question, answer: str) -> bool | None:
        """Return True if record matches 'yes' predicate, False if contradicts, None if missing."""
        val = rec.normalized_attributes.get(q.column)
        if val is None:
            return None
        if q.kind == "binary":
            return val == answer
        target = (q.target_value or "").lower()
        return (val == target) if answer == "yes" else (val != target)

    def _bayesian_update(self, session: GameSession, q: Question, answer: str) -> None:
        """Update posterior belief distribution over all active characters."""
        if answer == "unknown":
            return

        p_match, p_mismatch = ANSWER_LIKELIHOODS[answer]
        is_strict = answer in {"yes", "no"}

        for rec in session.dataset.records:
            idx = rec.index
            if idx in session.rejected_indices:
                session.beliefs[idx] = 0.0
                continue

            trait_is_yes = self._matches_question(rec, q, "yes")
            if trait_is_yes is None:
                likelihood = 0.50
            elif trait_is_yes:
                likelihood = p_match
            else:
                likelihood = p_mismatch

            session.beliefs[idx] *= likelihood

            if is_strict and trait_is_yes is not None:
                matches, mismatches = session.match_counts[idx]
                expected_yes = answer == "yes"
                if trait_is_yes == expected_yes:
                    session.match_counts[idx] = (matches + 1, mismatches)
                else:
                    session.match_counts[idx] = (matches, mismatches + 1)

        self._normalize_beliefs(session.beliefs)

    @staticmethod
    def _normalize_beliefs(beliefs: dict[int, float]) -> None:
        total = sum(beliefs.values())
        if total <= 0.0:
            return
        inv = 1.0 / total
        for k in beliefs:
            beliefs[k] *= inv

    @staticmethod
    def _shannon_entropy(probs: list[float]) -> float:
        return -sum(p * math.log2(p) for p in probs if p > 1e-12)

    def _expected_info_gain(self, session: GameSession, q: Question) -> float:
        """Compute mutual information I(Character; Question) under current posterior beliefs."""
        current_entropy = self._shannon_entropy(list(session.beliefs.values()))
        if current_entropy <= 1e-9:
            return 0.0

        p_yes, p_mismatch = ANSWER_LIKELIHOODS["yes"]
        z_yes = 0.0
        z_no = 0.0
        yes_weights: list[float] = []
        no_weights: list[float] = []

        for rec in session.dataset.records:
            prior = session.beliefs[rec.index]
            if prior <= 1e-12:
                continue
            trait = self._matches_question(rec, q, "yes")
            if trait is None:
                ly, ln = 0.50, 0.50
            elif trait:
                ly, ln = p_yes, p_mismatch
            else:
                ly, ln = p_mismatch, p_yes
            wy = prior * ly
            wn = prior * ln
            z_yes += wy
            z_no += wn
            yes_weights.append(wy)
            no_weights.append(wn)

        if z_yes <= 1e-12 or z_no <= 1e-12:
            return 0.0

        h_yes = self._shannon_entropy([w / z_yes for w in yes_weights])
        h_no = self._shannon_entropy([w / z_no for w in no_weights])
        return max(0.0, current_entropy - (z_yes * h_yes + z_no * h_no))

    def _select_best_question(self, session: GameSession) -> tuple[Question | None, float]:
        """Select the unanswered question maximizing expected information gain."""
        best_q: Question | None = None
        best_eig = 0.0
        for q in session.dataset.questions:
            if q.id in session.asked_question_ids:
                continue
            eig = self._expected_info_gain(session, q)
            if eig > best_eig:
                best_eig = eig
                best_q = q
        return best_q, best_eig

    def _ranked_active(self, session: GameSession) -> list[int]:
        active = [
            rec.index
            for rec in session.dataset.records
            if rec.index not in session.rejected_indices and session.beliefs[rec.index] > 0.0
        ]
        return sorted(
            active,
            key=lambda i: (
                session.beliefs[i],
                session.match_counts[i][0] - session.match_counts[i][1],
            ),
            reverse=True,
        )

    @staticmethod
    def _effective_pool_size(session: GameSession, ranked: list[int]) -> int:
        if not ranked:
            return 0
        top_p = session.beliefs[ranked[0]]
        threshold = max(0.005, top_p * 0.12)
        return max(1, sum(1 for i in ranked if session.beliefs[i] >= threshold))

    def _advance_state(self, session: GameSession, after_rejection: bool = False) -> None:
        """Independently decide whether to ask another question, predict, or stop."""
        ranked = self._ranked_active(session)
        if not ranked:
            session.status = "no_match"
            session.current_question = None
            session.current_guess_index = None
            session.reasoning = "No remaining characters match this profile."
            return

        top_idx = ranked[0]
        top_p = session.beliefs[top_idx]
        second_p = session.beliefs[ranked[1]] if len(ranked) > 1 else 0.0
        top_matches, top_mismatches = session.match_counts[top_idx]
        strict_answered = top_matches + top_mismatches
        effective_pool = self._effective_pool_size(session, ranked)

        # If every remaining character has heavy strict contradictions, signal no close match
        if strict_answered >= 3 and top_matches == 0:
            session.status = "no_match"
            session.current_question = None
            session.current_guess_index = None
            session.reasoning = "Every remaining candidate contradicts all strict answers given."
            return
        if strict_answered >= 5 and (top_mismatches / strict_answered) > 0.55:
            session.status = "no_match"
            session.current_question = None
            session.current_guess_index = None
            session.reasoning = "Answers contradict all remaining character profiles."
            return
        if after_rejection and (
            top_mismatches >= 3
            or (strict_answered >= 4 and (top_mismatches / strict_answered) > 0.45)
        ):
            session.status = "no_match"
            session.current_question = None
            session.current_guess_index = None
            session.reasoning = "No plausible unrejected candidates match closely enough."
            return

        best_q, best_eig = self._select_best_question(session)

        # Independent prediction triggers
        only_one_left = len(ranked) == 1
        high_confidence_lock = (
            session.questions_asked_count >= 3
            and top_p >= 0.78
            and (second_p <= 1e-9 or top_p / second_p >= 3.5)
        )
        no_more_signal = best_q is None or best_eig < 0.012

        if only_one_left or high_confidence_lock or no_more_signal:
            session.status = "guess"
            session.current_question = None
            session.current_guess_index = top_idx
            conf = int(round(top_p * 100))
            if only_one_left:
                session.reasoning = "Only one compatible character remains."
            elif high_confidence_lock:
                session.reasoning = f"High-confidence signal locked ({conf}% probability)."
            else:
                session.reasoning = (
                    f"Reached maximum attribute separation across {effective_pool} close match(es)."
                )
            return

        # Continue asking the highest-information-gain question
        session.status = "question"
        session.current_question = best_q
        session.current_guess_index = None
        if session.questions_asked_count == 0:
            session.reasoning = (
                f"Evaluating {len(ranked)} characters in '{session.dataset.sheet_name}' "
                f"by maximum information gain."
            )
        elif after_rejection:
            session.reasoning = (
                f"Recalibrated across {effective_pool} remaining suspects — pivoting via '{best_q.column}'."
            )
        else:
            session.reasoning = (
                f"Focused on {effective_pool} prime suspect(s); probing '{best_q.column}' "
                f"(+{best_eig:.2f} bits info gain)."
            )

    def serialize_state(self, session: GameSession) -> dict[str, Any]:
        """Convert session state into a clean JSON-serializable payload for UI and CLI."""
        ranked = self._ranked_active(session)
        total_chars = len(session.dataset.records)
        effective_pool = self._effective_pool_size(session, ranked)
        top_p = session.beliefs[ranked[0]] if ranked else 0.0
        confidence_pct = int(round(top_p * 100))

        # Progress blends entropy reduction + top confidence so the meter moves smoothly
        max_entropy = math.log2(max(2, total_chars))
        cur_entropy = self._shannon_entropy([session.beliefs[i] for i in ranked])
        entropy_progress = int(round(max(0.0, min(1.0, 1.0 - (cur_entropy / max_entropy))) * 100))
        if session.status in {"guess", "won"} and effective_pool <= 1:
            progress_pct = 100
        elif session.questions_asked_count == 0:
            progress_pct = 0
        else:
            progress_pct = max(8, min(99, max(entropy_progress, confidence_pct)))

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
            rec = session.dataset.records[session.current_guess_index]
            matches, mismatches = session.match_counts[rec.index]
            runners_up = [
                {
                    "name": session.dataset.records[i].name,
                    "confidence_percent": int(round(session.beliefs[i] * 100)),
                }
                for i in ranked[1:4]
                if session.beliefs[i] >= 0.03
            ]
            guess_payload = {
                "name": rec.name,
                "confidence_percent": confidence_pct,
                "strict_matches": matches,
                "strict_mismatches": mismatches,
                "attributes": {
                    col: (val if val is not None else "Unknown")
                    for col, val in rec.raw_attributes.items()
                },
                "similar_remaining_count": max(0, effective_pool - 1),
                "runners_up": runners_up,
            }

        answered_log = [
            {
                "question": step.question_prompt,
                "column": step.column,
                "answer": step.answer.replace("_", " ").upper(),
            }
            for step in session.history
            if step.question_id is not None
        ]

        return {
            "session_id": session.session_id,
            "dataset_name": session.dataset.sheet_name,
            "status": session.status,
            "question_number": session.questions_asked_count + (1 if session.status == "question" else 0),
            "questions_asked": session.questions_asked_count,
            "remaining_count": effective_pool,
            "total_characters": total_chars,
            "confidence_percent": confidence_pct,
            "progress_percent": progress_pct,
            "reasoning": session.reasoning,
            "can_undo": len(session.history) > 0,
            "question": question_payload,
            "guess": guess_payload,
            "answered_log": answered_log,
            "rejected_characters": [
                session.dataset.records[i].name for i in sorted(session.rejected_indices)
            ],
        }
