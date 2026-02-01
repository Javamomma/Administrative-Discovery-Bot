"""Obsidian vault exporter for ARRS.

Exports case analysis to an Obsidian vault with linked notes and metadata.
"""

import json
import logging
from datetime import datetime
from pathlib import Path

from ...core.database import Database
from ...core.case import Case

logger = logging.getLogger(__name__)


class ObsidianExporter:
    """Exports case data to Obsidian vault format."""

    def __init__(self, db: Database):
        self.db = db

    def export_case(self, case: Case, vault_path: str) -> int:
        """Export an entire case to an Obsidian vault. Returns number of notes created."""
        vault = Path(vault_path)
        case_dir = vault / case.name.replace(" ", "_")
        case_dir.mkdir(parents=True, exist_ok=True)

        count = 0

        # Case index note
        self._write_case_index(case, case_dir)
        count += 1

        # Document notes
        docs = self.db.fetchall(
            "SELECT * FROM documents WHERE case_id = ? ORDER BY doc_id",
            (case.id,),
        )
        for doc in docs:
            self._write_document_note(doc, case, case_dir)
            count += 1

        # Analysis notes
        theories = self.db.fetchall(
            """SELECT DISTINCT ar.theory_id, COUNT(*) as cnt, AVG(ar.score) as avg_score
               FROM analysis_results ar
               JOIN documents d ON ar.document_id = d.id
               WHERE d.case_id = ? AND ar.analysis_type = 'legal_theory'
               GROUP BY ar.theory_id ORDER BY avg_score DESC""",
            (case.id,),
        )
        for theory in theories:
            self._write_theory_note(theory, case, case_dir)
            count += 1

        # Contradictions note
        contradictions = self.db.fetchall(
            "SELECT * FROM contradictions WHERE case_id = ?", (case.id,)
        )
        if contradictions:
            self._write_contradictions_note(contradictions, case, case_dir)
            count += 1

        # Timeline note
        events = self.db.fetchall(
            "SELECT * FROM timeline_events WHERE case_id = ? ORDER BY event_date",
            (case.id,),
        )
        if events:
            self._write_timeline_note(events, case, case_dir)
            count += 1

        return count

    def _write_case_index(self, case: Case, case_dir: Path):
        lines = [
            "---",
            f"case: \"{case.name}\"",
            f"docket: \"{case.docket}\"",
            f"agency: \"{case.agency_name}\"",
            f"type: case_index",
            f"created: {datetime.now().isoformat()}",
            "---",
            "",
            f"# {case.name}",
            "",
            f"**Docket:** {case.docket}",
            f"**Agency:** {case.agency_name} ({case.agency_type})",
            f"**Description:** {case.description}",
            "",
            "## Documents",
            "",
        ]

        docs = self.db.fetchall(
            "SELECT doc_id, title FROM documents WHERE case_id = ? ORDER BY doc_id",
            (case.id,),
        )
        for doc in docs:
            lines.append(f"- [[{doc['doc_id']}]] - {doc['title'] or 'Untitled'}")

        lines.extend(["", "## Analysis", "- [[Timeline]]", "- [[Contradictions]]", ""])

        (case_dir / "Index.md").write_text("\n".join(lines))

    def _write_document_note(self, doc, case: Case, case_dir: Path):
        codes = self.db.fetchall(
            "SELECT code_type, code_value FROM document_codes WHERE document_id = ?",
            (doc["id"],),
        )
        tags = self.db.fetchall(
            "SELECT tag FROM document_tags WHERE document_id = ?",
            (doc["id"],),
        )
        analyses = self.db.fetchall(
            "SELECT theory_id, score, confidence FROM analysis_results WHERE document_id = ?",
            (doc["id"],),
        )

        code_str = ", ".join(f"{c['code_type']}:{c['code_value']}" for c in codes)
        tag_str = " ".join(f"#{t['tag']}" for t in tags)

        lines = [
            "---",
            f"doc_id: \"{doc['doc_id']}\"",
            f"case: \"[[{case.name.replace(' ', '_')}/Index]]\"",
            f"type: document",
            f"status: {doc['status']}",
            f"file_type: {doc['file_type']}",
            f"pages: {doc['page_count']}",
            "---",
            "",
            f"# {doc['doc_id']} - {doc['title'] or 'Untitled'}",
            "",
            f"**File:** {doc['filename']}",
            f"**Codes:** {code_str or 'none'}",
            f"**Tags:** {tag_str or 'none'}",
            "",
        ]

        if analyses:
            lines.append("## Analysis Results")
            for a in analyses:
                lines.append(f"- {a['theory_id']}: score={a['score']:.3f} ({a['confidence']})")
            lines.append("")

        if doc["text_content"]:
            lines.append("## Content Preview")
            lines.append(f"```\n{doc['text_content'][:1000]}\n```")

        doc_dir = case_dir / "Documents"
        doc_dir.mkdir(exist_ok=True)
        (doc_dir / f"{doc['doc_id']}.md").write_text("\n".join(lines))

    def _write_theory_note(self, theory, case: Case, case_dir: Path):
        details = self.db.fetchall(
            """SELECT ar.*, d.doc_id, d.title
               FROM analysis_results ar
               JOIN documents d ON ar.document_id = d.id
               WHERE d.case_id = ? AND ar.theory_id = ?
               ORDER BY ar.score DESC""",
            (case.id, theory["theory_id"]),
        )

        lines = [
            "---",
            f"theory: \"{theory['theory_id']}\"",
            f"type: analysis",
            f"documents: {theory['cnt']}",
            f"avg_score: {theory['avg_score']:.3f}",
            "---",
            "",
            f"# Theory: {theory['theory_id']}",
            "",
            f"**Documents with evidence:** {theory['cnt']}",
            f"**Average score:** {theory['avg_score']:.3f}",
            "",
            "## Evidence",
            "",
        ]

        for d in details:
            lines.append(f"### [[{d['doc_id']}]] - {d['title'] or 'Untitled'}")
            lines.append(f"Score: {d['score']:.3f} | Confidence: {d['confidence']}")
            if d["evidence"]:
                try:
                    evidence = json.loads(d["evidence"])
                    for e in evidence[:3]:
                        lines.append(f"- [{e.get('strength', '?')}] \"{e.get('match', '')}\"")
                except (json.JSONDecodeError, TypeError):
                    pass
            lines.append("")

        analysis_dir = case_dir / "Analysis"
        analysis_dir.mkdir(exist_ok=True)
        (analysis_dir / f"Theory_{theory['theory_id']}.md").write_text("\n".join(lines))

    def _write_contradictions_note(self, contradictions, case: Case, case_dir: Path):
        lines = [
            "---",
            f"type: contradictions",
            f"case: \"[[{case.name.replace(' ', '_')}/Index]]\"",
            "---",
            "",
            "# Contradictions",
            "",
        ]

        for c in contradictions:
            lines.append(f"## {c['contradiction_type']} (Severity: {c['severity']})")
            lines.append(f"- **Statement A:** \"{c['statement_a'][:200]}\"")
            lines.append(f"- **Statement B:** \"{c['statement_b'][:200]}\"")
            if c["explanation"]:
                lines.append(f"- **Explanation:** {c['explanation']}")
            lines.append("")

        analysis_dir = case_dir / "Analysis"
        analysis_dir.mkdir(exist_ok=True)
        (analysis_dir / "Contradictions.md").write_text("\n".join(lines))

    def _write_timeline_note(self, events, case: Case, case_dir: Path):
        lines = [
            "---",
            f"type: timeline",
            f"case: \"[[{case.name.replace(' ', '_')}/Index]]\"",
            "---",
            "",
            "# Timeline",
            "",
        ]

        for e in events:
            flag = " **[ANOMALY]**" if e["anomaly_flag"] else ""
            doc_link = f" ([[{e['document_id']}]])" if e["document_id"] else ""
            lines.append(f"- **{e['event_date']}**{flag}: {e['description']}{doc_link}")
            if e["anomaly_reason"]:
                lines.append(f"  - {e['anomaly_reason']}")

        analysis_dir = case_dir / "Analysis"
        analysis_dir.mkdir(exist_ok=True)
        (analysis_dir / "Timeline.md").write_text("\n".join(lines))
