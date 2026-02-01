"""Document coding system for ARRS.

Relativity-style coding panel: relevance, privilege, custom tags, and batch operations.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from .database import Database


class RelevanceCode(str, Enum):
    HOT = "hot"
    RELEVANT = "relevant"
    NEUTRAL = "neutral"
    IRRELEVANT = "irrelevant"
    ADVERSE = "adverse"


class PrivilegeCode(str, Enum):
    PRIVILEGED = "privileged"
    WORK_PRODUCT = "work_product"
    DELIBERATIVE = "deliberative"
    CONFIDENTIAL = "confidential"
    NONE = "none"


@dataclass
class DocumentCode:
    """A single code applied to a document."""

    document_id: int
    code_type: str
    code_value: str
    coded_by: str = "system"
    notes: str = ""
    id: Optional[int] = None
    coded_at: Optional[str] = None


class CodingManager:
    """Manages document codes and tags."""

    def __init__(self, db: Database):
        self.db = db

    def apply_code(
        self,
        document_id: int,
        code_type: str,
        code_value: str,
        coded_by: str = "system",
        notes: str = "",
    ):
        self.db.execute(
            """INSERT OR REPLACE INTO document_codes
               (document_id, code_type, code_value, coded_by, notes)
               VALUES (?, ?, ?, ?, ?)""",
            (document_id, code_type, code_value, coded_by, notes),
        )

    def remove_code(self, document_id: int, code_type: str, code_value: str):
        self.db.execute(
            """DELETE FROM document_codes
               WHERE document_id = ? AND code_type = ? AND code_value = ?""",
            (document_id, code_type, code_value),
        )

    def get_codes(self, document_id: int) -> list[dict]:
        rows = self.db.fetchall(
            "SELECT * FROM document_codes WHERE document_id = ? ORDER BY code_type",
            (document_id,),
        )
        return [dict(r) for r in rows]

    def get_by_code(self, code_type: str, code_value: str) -> list[int]:
        rows = self.db.fetchall(
            "SELECT document_id FROM document_codes WHERE code_type = ? AND code_value = ?",
            (code_type, code_value),
        )
        return [r["document_id"] for r in rows]

    def add_tag(self, document_id: int, tag: str):
        self.db.execute(
            "INSERT OR IGNORE INTO document_tags (document_id, tag) VALUES (?, ?)",
            (document_id, tag),
        )

    def remove_tag(self, document_id: int, tag: str):
        self.db.execute(
            "DELETE FROM document_tags WHERE document_id = ? AND tag = ?",
            (document_id, tag),
        )

    def get_tags(self, document_id: int) -> list[str]:
        rows = self.db.fetchall(
            "SELECT tag FROM document_tags WHERE document_id = ? ORDER BY tag",
            (document_id,),
        )
        return [r["tag"] for r in rows]

    def batch_code(
        self,
        document_ids: list[int],
        code_type: str,
        code_value: str,
        coded_by: str = "system",
    ):
        for doc_id in document_ids:
            self.apply_code(doc_id, code_type, code_value, coded_by)

    def batch_tag(self, document_ids: list[int], tag: str):
        for doc_id in document_ids:
            self.add_tag(doc_id, tag)

    def get_coding_summary(self, case_id: int) -> dict:
        rows = self.db.fetchall(
            """SELECT dc.code_type, dc.code_value, COUNT(*) as cnt
               FROM document_codes dc
               JOIN documents d ON dc.document_id = d.id
               WHERE d.case_id = ?
               GROUP BY dc.code_type, dc.code_value
               ORDER BY dc.code_type, cnt DESC""",
            (case_id,),
        )
        summary = {}
        for r in rows:
            ct = r["code_type"]
            if ct not in summary:
                summary[ct] = {}
            summary[ct][r["code_value"]] = r["cnt"]
        return summary
