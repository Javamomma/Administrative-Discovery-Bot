"""Contradiction finder for ARRS.

Tracks statements by person/agency over time and detects inconsistencies.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from ...core.database import Database

logger = logging.getLogger(__name__)


@dataclass
class Statement:
    """A statement made by a person/entity in a document."""

    document_id: int
    entity_name: str
    text: str
    date: str = ""
    context: str = ""
    page: int = 0


@dataclass
class Contradiction:
    """A detected contradiction between two statements."""

    statement_a: Statement
    statement_b: Statement
    contradiction_type: str
    severity: str
    explanation: str = ""


class ContradictionFinder:
    """Finds contradictions and position changes in the administrative record."""

    def __init__(self, db: Database, claude_client=None):
        self.db = db
        self.claude_client = claude_client

    def extract_statements(self, text: str, entity_name: str, document_id: int) -> list[Statement]:
        """Extract statements attributable to an entity from document text."""
        statements = []
        patterns = [
            rf"{re.escape(entity_name)}\s+(stated?|said|claimed|asserted?|argued?|concluded|found|determined|recommended)\s+(?:that\s+)?(.{{20,200}}?)[.\n]",
            rf"(?:According to|Per)\s+{re.escape(entity_name)}[,:]?\s+(.{{20,200}}?)[.\n]",
            rf"{re.escape(entity_name)}(?:'s)?\s+(?:position|view|opinion|finding|conclusion|determination)\s+(?:is|was|that)\s+(.{{20,200}}?)[.\n]",
        ]

        for pattern in patterns:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                stmt_text = match.group(match.lastindex).strip()
                if len(stmt_text) > 20:
                    start = max(0, match.start() - 50)
                    end = min(len(text), match.end() + 50)
                    statements.append(
                        Statement(
                            document_id=document_id,
                            entity_name=entity_name,
                            text=stmt_text,
                            context=text[start:end].strip(),
                        )
                    )

        return statements

    def find_contradictions(
        self,
        statements: list[Statement],
        use_ai: bool = False,
    ) -> list[Contradiction]:
        """Compare statements to find contradictions."""
        contradictions = []

        by_entity = {}
        for stmt in statements:
            by_entity.setdefault(stmt.entity_name, []).append(stmt)

        for entity, stmts in by_entity.items():
            for i in range(len(stmts)):
                for j in range(i + 1, len(stmts)):
                    contradiction = self._compare_statements(stmts[i], stmts[j])
                    if contradiction:
                        contradictions.append(contradiction)

                    if use_ai and self.claude_client:
                        ai_result = self._ai_compare(stmts[i], stmts[j])
                        if ai_result:
                            contradictions.append(ai_result)

        return contradictions

    def _compare_statements(
        self, a: Statement, b: Statement
    ) -> Optional[Contradiction]:
        """Rule-based contradiction detection."""
        negation_pairs = [
            (r"\bis\b", r"\bis\s+not\b"),
            (r"\bwill\b", r"\bwill\s+not\b"),
            (r"\bcan\b", r"\bcannot\b"),
            (r"\bsupport", r"\boppos"),
            (r"\bapprove", r"\bdeny"),
            (r"\ballow", r"\bprohibit"),
            (r"\bcompliant", r"\bnon-?compliant"),
            (r"\badequate", r"\binadequate"),
            (r"\bsufficient", r"\binsufficient"),
            (r"\bsignificant", r"\binsignificant"),
        ]

        text_a = a.text.lower()
        text_b = b.text.lower()

        for pos_pattern, neg_pattern in negation_pairs:
            a_pos = bool(re.search(pos_pattern, text_a))
            a_neg = bool(re.search(neg_pattern, text_a))
            b_pos = bool(re.search(pos_pattern, text_b))
            b_neg = bool(re.search(neg_pattern, text_b))

            if (a_pos and b_neg) or (a_neg and b_pos):
                # Check for topical overlap using shared significant words
                words_a = set(re.findall(r"\b\w{4,}\b", text_a))
                words_b = set(re.findall(r"\b\w{4,}\b", text_b))
                overlap = words_a & words_b
                stopwords = {"that", "this", "with", "from", "have", "been", "were", "would", "could", "should", "their", "there", "which", "about"}
                overlap -= stopwords

                if len(overlap) >= 2:
                    return Contradiction(
                        statement_a=a,
                        statement_b=b,
                        contradiction_type="position_change",
                        severity="moderate",
                        explanation=f"Contradictory statements about {', '.join(list(overlap)[:3])}",
                    )

        return None

    def _ai_compare(self, a: Statement, b: Statement) -> Optional[Contradiction]:
        """Use Claude to detect subtle contradictions."""
        if not self.claude_client:
            return None

        prompt = f"""Compare these two statements from the same entity ({a.entity_name}) in an administrative proceeding:

Statement A (Doc {a.document_id}): "{a.text}"
Statement B (Doc {b.document_id}): "{b.text}"

Are these contradictory? Respond with JSON:
{{"is_contradiction": bool, "type": "position_change"|"factual_inconsistency"|"internal_disagreement", "severity": "high"|"moderate"|"low", "explanation": "brief explanation"}}"""

        try:
            import json

            response = self.claude_client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=512,
                messages=[{"role": "user", "content": prompt}],
            )
            result = json.loads(response.content[0].text)
            if result.get("is_contradiction"):
                return Contradiction(
                    statement_a=a,
                    statement_b=b,
                    contradiction_type=result.get("type", "unknown"),
                    severity=result.get("severity", "moderate"),
                    explanation=result.get("explanation", ""),
                )
        except Exception as e:
            logger.error(f"AI contradiction check failed: {e}")

        return None

    def store_contradiction(self, case_id: int, contradiction: Contradiction):
        """Store a detected contradiction in the database."""
        self.db.execute(
            """INSERT INTO contradictions
               (case_id, doc_id_a, doc_id_b, statement_a, statement_b,
                contradiction_type, severity, explanation)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                case_id,
                contradiction.statement_a.document_id,
                contradiction.statement_b.document_id,
                contradiction.statement_a.text,
                contradiction.statement_b.text,
                contradiction.contradiction_type,
                contradiction.severity,
                contradiction.explanation,
            ),
        )

    def get_contradictions(self, case_id: int) -> list[dict]:
        """Retrieve all stored contradictions for a case."""
        rows = self.db.fetchall(
            """SELECT c.*, d1.doc_id as doc_a_id, d2.doc_id as doc_b_id
               FROM contradictions c
               LEFT JOIN documents d1 ON c.doc_id_a = d1.id
               LEFT JOIN documents d2 ON c.doc_id_b = d2.id
               WHERE c.case_id = ?
               ORDER BY c.detected_at DESC""",
            (case_id,),
        )
        return [dict(r) for r in rows]
