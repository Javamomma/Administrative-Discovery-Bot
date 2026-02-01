"""Report generation for ARRS.

Exports documents and analysis results in Markdown, HTML, and DOCX formats.
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from ...core.database import Database

logger = logging.getLogger(__name__)


class ReportExporter:
    """Generates reports from case data."""

    def __init__(self, db: Database):
        self.db = db

    def export_by_code(
        self, case_id: int, code_type: str, code_value: str, fmt: str = "markdown"
    ) -> str:
        """Export documents matching a specific code."""
        rows = self.db.fetchall(
            """SELECT d.* FROM documents d
               JOIN document_codes dc ON d.id = dc.document_id
               WHERE d.case_id = ? AND dc.code_type = ? AND dc.code_value = ?
               ORDER BY d.doc_id""",
            (case_id, code_type, code_value),
        )

        if fmt == "markdown":
            return self._to_markdown(rows, f"{code_type}: {code_value}")
        elif fmt == "html":
            return self._to_html(rows, f"{code_type}: {code_value}")
        elif fmt == "docx":
            return self._to_docx_path(rows, f"{code_type}: {code_value}")
        else:
            raise ValueError(f"Unsupported format: {fmt}")

    def export_analysis(self, case_id: int, analysis_type: str, fmt: str = "markdown") -> str:
        """Export analysis results."""
        rows = self.db.fetchall(
            """SELECT ar.*, d.doc_id, d.title
               FROM analysis_results ar
               JOIN documents d ON ar.document_id = d.id
               WHERE d.case_id = ? AND ar.analysis_type = ?
               ORDER BY ar.score DESC""",
            (case_id, analysis_type),
        )

        lines = [f"# Analysis Report: {analysis_type}", f"Generated: {datetime.now().isoformat()}", ""]
        for r in rows:
            lines.append(f"## {r['doc_id']} - {r['title']}")
            lines.append(f"- Theory: {r['theory_id']}")
            lines.append(f"- Score: {r['score']:.3f}")
            lines.append(f"- Confidence: {r['confidence']}")
            if r["evidence"]:
                try:
                    evidence = json.loads(r["evidence"])
                    for e in evidence[:3]:
                        lines.append(f"  - [{e.get('strength', '?')}] \"{e.get('match', '')}\"")
                        if e.get("context"):
                            lines.append(f"    > {e['context'][:150]}")
                except (json.JSONDecodeError, TypeError):
                    lines.append(f"  - {r['evidence'][:200]}")
            lines.append("")

        return "\n".join(lines)

    def export_contradictions(self, case_id: int) -> str:
        """Export contradiction report."""
        rows = self.db.fetchall(
            """SELECT c.*, d1.doc_id as doc_a, d2.doc_id as doc_b
               FROM contradictions c
               LEFT JOIN documents d1 ON c.doc_id_a = d1.id
               LEFT JOIN documents d2 ON c.doc_id_b = d2.id
               WHERE c.case_id = ?
               ORDER BY c.severity DESC, c.detected_at DESC""",
            (case_id,),
        )

        lines = ["# Contradiction Report", f"Generated: {datetime.now().isoformat()}", ""]
        for r in rows:
            lines.append(f"## {r['contradiction_type']} (Severity: {r['severity']})")
            lines.append(f"- Document A ({r['doc_a']}): \"{r['statement_a'][:150]}\"")
            lines.append(f"- Document B ({r['doc_b']}): \"{r['statement_b'][:150]}\"")
            if r["explanation"]:
                lines.append(f"- Explanation: {r['explanation']}")
            lines.append("")

        return "\n".join(lines)

    def export_timeline(self, case_id: int) -> str:
        """Export timeline report."""
        rows = self.db.fetchall(
            "SELECT * FROM timeline_events WHERE case_id = ? ORDER BY event_date",
            (case_id,),
        )

        lines = ["# Timeline Report", f"Generated: {datetime.now().isoformat()}", ""]
        for r in rows:
            flag = " **[ANOMALY]**" if r["anomaly_flag"] else ""
            lines.append(f"- **{r['event_date']}**{flag}: {r['description']}")
            if r["anomaly_reason"]:
                lines.append(f"  - Anomaly: {r['anomaly_reason']}")

        return "\n".join(lines)

    def _to_markdown(self, rows, title: str) -> str:
        lines = [f"# Document Export: {title}", f"Generated: {datetime.now().isoformat()}", ""]
        for r in rows:
            lines.append(f"## {r['doc_id']} - {r['title'] or 'Untitled'}")
            lines.append(f"- File: {r['filename']}")
            lines.append(f"- Pages: {r['page_count']}")
            lines.append(f"- Status: {r['status']}")
            if r["text_content"]:
                lines.append(f"\n```\n{r['text_content'][:500]}\n```\n")
            lines.append("---")
        return "\n".join(lines)

    def _to_html(self, rows, title: str) -> str:
        parts = [
            "<!DOCTYPE html><html><head>",
            f"<title>{title}</title>",
            "<style>body{font-family:sans-serif;max-width:900px;margin:0 auto;padding:20px}"
            ".doc{border:1px solid #ccc;padding:15px;margin:10px 0;border-radius:5px}"
            ".meta{color:#666;font-size:0.9em}</style></head><body>",
            f"<h1>{title}</h1>",
        ]
        for r in rows:
            parts.append(f'<div class="doc">')
            parts.append(f"<h2>{r['doc_id']} - {r['title'] or 'Untitled'}</h2>")
            parts.append(f'<div class="meta">File: {r["filename"]} | Pages: {r["page_count"]}</div>')
            if r["text_content"]:
                parts.append(f"<pre>{r['text_content'][:500]}</pre>")
            parts.append("</div>")
        parts.append("</body></html>")
        return "\n".join(parts)

    def _to_docx_path(self, rows, title: str) -> str:
        try:
            from docx import Document as DocxDocument

            doc = DocxDocument()
            doc.add_heading(title, 0)
            doc.add_paragraph(f"Generated: {datetime.now().isoformat()}")

            for r in rows:
                doc.add_heading(f"{r['doc_id']} - {r['title'] or 'Untitled'}", level=2)
                doc.add_paragraph(f"File: {r['filename']} | Pages: {r['page_count']}")
                if r["text_content"]:
                    doc.add_paragraph(r["text_content"][:500])

            output_path = f"export_{title.replace(' ', '_').replace(':', '')}.docx"
            doc.save(output_path)
            return f"Saved to: {output_path}"
        except ImportError:
            return "python-docx required for DOCX export. Install: pip install python-docx"
