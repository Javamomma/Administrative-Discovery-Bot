"""Timeline analysis for ARRS.

Builds chronological timelines from the administrative record and detects anomalies.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from ...core.database import Database

logger = logging.getLogger(__name__)

DATE_PATTERNS = [
    (r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", "%m/%d/%Y"),
    (r"\b(\d{4})-(\d{2})-(\d{2})\b", "%Y-%m-%d"),
    (r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s+(\d{4})\b", "%B %d %Y"),
    (r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})\b", "%d %B %Y"),
    (r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.?\s+(\d{1,2}),?\s+(\d{4})\b", "%b %d %Y"),
]


@dataclass
class TimelineEvent:
    """A single event on the timeline."""

    date: str
    description: str
    document_id: Optional[int] = None
    event_type: str = ""
    actors: str = ""
    significance: str = "normal"
    anomaly_flag: bool = False
    anomaly_reason: str = ""
    id: Optional[int] = None


@dataclass
class TimelineAnomaly:
    """A detected anomaly in the timeline."""

    anomaly_type: str
    description: str
    start_date: str
    end_date: str = ""
    severity: str = "moderate"
    related_events: list[TimelineEvent] = field(default_factory=list)


class TimelineAnalyzer:
    """Builds and analyzes chronological timelines."""

    def __init__(self, db: Database):
        self.db = db
        self.gap_threshold_days = 90
        self.cluster_threshold_days = 3
        self.cluster_min_events = 3

    def extract_dates(self, text: str) -> list[tuple[str, str]]:
        """Extract dates and their surrounding context from text."""
        found = []
        for pattern, fmt in DATE_PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                try:
                    date_str = match.group()
                    # Clean up for parsing
                    clean = re.sub(r",", "", date_str).strip()
                    parsed = datetime.strptime(clean, fmt)
                    iso_date = parsed.strftime("%Y-%m-%d")

                    start = max(0, match.start() - 100)
                    end = min(len(text), match.end() + 100)
                    context = text[start:end].strip()

                    found.append((iso_date, context))
                except ValueError:
                    continue
        return found

    def add_event(self, case_id: int, event: TimelineEvent):
        """Add an event to the timeline."""
        self.db.execute(
            """INSERT INTO timeline_events
               (case_id, document_id, event_date, event_type, description,
                actors, significance, anomaly_flag, anomaly_reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                case_id,
                event.document_id,
                event.date,
                event.event_type,
                event.description,
                event.actors,
                event.significance,
                event.anomaly_flag,
                event.anomaly_reason,
            ),
        )

    def get_timeline(self, case_id: int) -> list[TimelineEvent]:
        """Get all events for a case, ordered chronologically."""
        rows = self.db.fetchall(
            """SELECT * FROM timeline_events
               WHERE case_id = ? ORDER BY event_date ASC""",
            (case_id,),
        )
        events = []
        for r in rows:
            events.append(
                TimelineEvent(
                    id=r["id"],
                    date=r["event_date"],
                    description=r["description"],
                    document_id=r["document_id"],
                    event_type=r["event_type"] or "",
                    actors=r["actors"] or "",
                    significance=r["significance"] or "normal",
                    anomaly_flag=bool(r["anomaly_flag"]),
                    anomaly_reason=r["anomaly_reason"] or "",
                )
            )
        return events

    def detect_anomalies(self, case_id: int) -> list[TimelineAnomaly]:
        """Detect anomalies in the timeline for a case."""
        events = self.get_timeline(case_id)
        if len(events) < 2:
            return []

        anomalies = []
        anomalies.extend(self._detect_gaps(events))
        anomalies.extend(self._detect_clusters(events))
        anomalies.extend(self._detect_accelerated_decisions(events))

        return anomalies

    def _detect_gaps(self, events: list[TimelineEvent]) -> list[TimelineAnomaly]:
        """Detect unusual gaps in the timeline."""
        anomalies = []
        for i in range(1, len(events)):
            try:
                date_a = datetime.strptime(events[i - 1].date, "%Y-%m-%d")
                date_b = datetime.strptime(events[i].date, "%Y-%m-%d")
                gap = (date_b - date_a).days

                if gap > self.gap_threshold_days:
                    anomalies.append(
                        TimelineAnomaly(
                            anomaly_type="gap",
                            description=f"Unusual gap of {gap} days in correspondence/activity",
                            start_date=events[i - 1].date,
                            end_date=events[i].date,
                            severity="high" if gap > 180 else "moderate",
                            related_events=[events[i - 1], events[i]],
                        )
                    )
            except ValueError:
                continue

        return anomalies

    def _detect_clusters(self, events: list[TimelineEvent]) -> list[TimelineAnomaly]:
        """Detect unusual clustering of decisions/actions."""
        anomalies = []
        i = 0
        while i < len(events):
            cluster = [events[i]]
            j = i + 1
            try:
                base_date = datetime.strptime(events[i].date, "%Y-%m-%d")
                while j < len(events):
                    event_date = datetime.strptime(events[j].date, "%Y-%m-%d")
                    if (event_date - base_date).days <= self.cluster_threshold_days:
                        cluster.append(events[j])
                        j += 1
                    else:
                        break
            except ValueError:
                j = i + 1

            if len(cluster) >= self.cluster_min_events:
                anomalies.append(
                    TimelineAnomaly(
                        anomaly_type="cluster",
                        description=f"Cluster of {len(cluster)} events within {self.cluster_threshold_days} days",
                        start_date=cluster[0].date,
                        end_date=cluster[-1].date,
                        severity="moderate",
                        related_events=cluster,
                    )
                )
            i = j

        return anomalies

    def _detect_accelerated_decisions(
        self, events: list[TimelineEvent]
    ) -> list[TimelineAnomaly]:
        """Detect unusually fast decision-making after long deliberation."""
        anomalies = []
        decision_keywords = ["decision", "final", "order", "ruling", "determination", "approval", "denial"]

        for i in range(2, len(events)):
            is_decision = any(kw in events[i].description.lower() for kw in decision_keywords)
            if not is_decision:
                continue

            try:
                prev_date = datetime.strptime(events[i - 1].date, "%Y-%m-%d")
                curr_date = datetime.strptime(events[i].date, "%Y-%m-%d")
                days_since_last = (curr_date - prev_date).days

                first_date = datetime.strptime(events[0].date, "%Y-%m-%d")
                total_span = (curr_date - first_date).days

                if total_span > 180 and days_since_last < 7:
                    anomalies.append(
                        TimelineAnomaly(
                            anomaly_type="accelerated_decision",
                            description=(
                                f"Decision made within {days_since_last} days after "
                                f"{total_span} days of proceedings"
                            ),
                            start_date=events[i - 1].date,
                            end_date=events[i].date,
                            severity="high",
                            related_events=[events[i - 1], events[i]],
                        )
                    )
            except ValueError:
                continue

        return anomalies

    def build_from_documents(self, case_id: int, documents: list) -> int:
        """Extract dates from documents and build the timeline."""
        count = 0
        for doc in documents:
            if not doc.text_content:
                continue

            date_contexts = self.extract_dates(doc.text_content)
            for date_str, context in date_contexts:
                event = TimelineEvent(
                    date=date_str,
                    description=context[:200],
                    document_id=doc.id,
                    event_type="extracted",
                )
                self.add_event(case_id, event)
                count += 1

        return count
