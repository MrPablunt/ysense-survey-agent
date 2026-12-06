from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from app.config import DEFAULT_DB_PATH
from app.models import Answer, TerminalState
from app.persona import Persona

SCHEMA = """
CREATE TABLE IF NOT EXISTS persona (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    payload     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS survey (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    url        TEXT NOT NULL,
    platform   TEXT NOT NULL DEFAULT 'ysense',
    created_at TEXT NOT NULL,
    UNIQUE(url)
);

CREATE TABLE IF NOT EXISTS response (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    survey_id    INTEGER REFERENCES survey(id),
    persona_id   INTEGER REFERENCES persona(id),
    status       TEXT NOT NULL,
    language     TEXT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    duration_ms  INTEGER,
    answers      TEXT NOT NULL DEFAULT '{}',
    meta         TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS answer (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    response_id INTEGER NOT NULL REFERENCES response(id),
    question_id TEXT NOT NULL,
    lane        TEXT NOT NULL,
    value       TEXT,
    note        TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS capture (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    response_id INTEGER REFERENCES response(id),
    kind        TEXT NOT NULL,
    path        TEXT NOT NULL,
    reason      TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS earnings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    survey_id   INTEGER REFERENCES survey(id),
    response_id INTEGER REFERENCES response(id),
    amount      REAL NOT NULL DEFAULT 0,
    currency    TEXT NOT NULL DEFAULT 'USD',
    created_at  TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SurveyRow:
    id: int
    name: str
    url: str


class Store:
    """SQLite persistence for personas, surveys, responses, captures and earnings."""

    def __init__(self, path: Path | str = DEFAULT_DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._deferred = False

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --------------------------------------------------------- transactions

    def begin(self) -> None:
        """Group the following writes in one transaction.

        Each commit reaches the disk, so a survey with many questions pays
        that latency once per answer. The batch is closed by ``commit``.
        """
        self._deferred = True

    def commit(self) -> None:
        """Close the current batch and write everything to the disk."""
        self._deferred = False
        self.conn.commit()

    def flush(self) -> None:
        """Write the pending batch to the disk and keep it open."""
        self.conn.commit()

    def _flush(self) -> None:
        if not self._deferred:
            self.conn.commit()

    # ------------------------------------------------------------- persona

    def upsert_persona(self, persona: Persona) -> int:
        fingerprint = persona.fingerprint()
        payload = json.dumps(persona.to_dict(), ensure_ascii=False)
        row = self.conn.execute(
            "SELECT id FROM persona WHERE fingerprint = ?", (fingerprint,)
        ).fetchone()
        if row:
            self.conn.execute(
                "UPDATE persona SET name = ?, payload = ? WHERE id = ?",
                (persona.name, payload, row["id"]),
            )
            self._flush()
            return int(row["id"])
        cursor = self.conn.execute(
            "INSERT INTO persona (name, fingerprint, payload, created_at) VALUES (?, ?, ?, ?)",
            (persona.name, fingerprint, payload, _now()),
        )
        self._flush()
        return int(cursor.lastrowid)

    def get_persona(self, persona_id: int) -> Persona | None:
        row = self.conn.execute(
            "SELECT payload FROM persona WHERE id = ?", (persona_id,)
        ).fetchone()
        if not row:
            return None
        return Persona.from_dict(json.loads(row["payload"]))

    # -------------------------------------------------------------- survey

    def upsert_survey(self, name: str, url: str, platform: str = "ysense") -> int:
        row = self.conn.execute("SELECT id FROM survey WHERE url = ?", (url,)).fetchone()
        if row:
            self.conn.execute(
                "UPDATE survey SET name = ?, platform = ? WHERE id = ?",
                (name, platform, row["id"]),
            )
            self._flush()
            return int(row["id"])
        cursor = self.conn.execute(
            "INSERT INTO survey (name, url, platform, created_at) VALUES (?, ?, ?, ?)",
            (name, url, platform, _now()),
        )
        self._flush()
        return int(cursor.lastrowid)

    def list_surveys(self) -> list[SurveyRow]:
        rows = self.conn.execute("SELECT id, name, url FROM survey ORDER BY id").fetchall()
        return [SurveyRow(int(r["id"]), r["name"], r["url"]) for r in rows]

    # ------------------------------------------------------------ response

    def start_response(self, survey_id: int, persona_id: int) -> int:
        cursor = self.conn.execute(
            "INSERT INTO response (survey_id, persona_id, status, started_at) VALUES (?, ?, ?, ?)",
            (survey_id, persona_id, TerminalState.IN_PROGRESS.value, _now()),
        )
        self._flush()
        return int(cursor.lastrowid)

    def finish_response(
        self,
        response_id: int,
        status: TerminalState,
        answers: dict[str, Any] | None = None,
        language: str | None = None,
        duration_ms: int | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        self.conn.execute(
            """UPDATE response
               SET status = ?, finished_at = ?, answers = ?, language = ?, duration_ms = ?, meta = ?
               WHERE id = ?""",
            (
                status.value,
                _now(),
                json.dumps(answers or {}, ensure_ascii=False),
                language,
                duration_ms,
                json.dumps(meta or {}, ensure_ascii=False),
                response_id,
            ),
        )
        self._flush()

    def record_answer(self, response_id: int, answer: Answer) -> None:
        self.conn.execute(
            "INSERT INTO answer (response_id, question_id, lane, value, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                response_id,
                answer.question_id,
                answer.lane.value,
                json.dumps(answer.value, ensure_ascii=False) if answer.value is not None else None,
                answer.note,
                _now(),
            ),
        )
        self._flush()

    def record_answers(self, response_id: int, answers: Iterable[Answer]) -> None:
        rows = [
            (
                response_id,
                answer.question_id,
                answer.lane.value,
                json.dumps(answer.value, ensure_ascii=False) if answer.value is not None else None,
                answer.note,
                _now(),
            )
            for answer in answers
        ]
        self.conn.executemany(
            "INSERT INTO answer (response_id, question_id, lane, value, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        self._flush()

    # ------------------------------------------------------------- capture

    def record_capture(
        self,
        kind: str,
        path: str | Path,
        reason: str = "",
        response_id: int | None = None,
    ) -> int:
        cursor = self.conn.execute(
            "INSERT INTO capture (response_id, kind, path, reason, created_at) VALUES (?, ?, ?, ?, ?)",
            (response_id, kind, str(path), reason, _now()),
        )
        self._flush()
        return int(cursor.lastrowid)

    def list_captures(self, response_id: int | None = None) -> list[sqlite3.Row]:
        if response_id is None:
            return self.conn.execute("SELECT * FROM capture ORDER BY id").fetchall()
        return self.conn.execute(
            "SELECT * FROM capture WHERE response_id = ? ORDER BY id", (response_id,)
        ).fetchall()

    # ------------------------------------------------------------ earnings

    def record_earning(
        self,
        amount: float,
        survey_id: int | None = None,
        response_id: int | None = None,
        currency: str = "USD",
    ) -> int:
        cursor = self.conn.execute(
            "INSERT INTO earnings (survey_id, response_id, amount, currency, created_at) VALUES (?, ?, ?, ?, ?)",
            (survey_id, response_id, amount, currency, _now()),
        )
        self._flush()
        return int(cursor.lastrowid)

    def total_earnings(self, currency: str | None = None) -> float:
        if currency:
            row = self.conn.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM earnings WHERE currency = ?",
                (currency,),
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total FROM earnings"
            ).fetchone()
        return float(row["total"])

    # ------------------------------------------------------------- queries

    def get_response(self, response_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM response WHERE id = ?", (response_id,)
        ).fetchone()

    def list_responses(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM response ORDER BY id").fetchall()
