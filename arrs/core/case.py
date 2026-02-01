"""Case management for ARRS.

Handles case lifecycle: creation, configuration, and metadata.
"""

from dataclasses import dataclass
from typing import Optional

from .database import Database


@dataclass
class Case:
    """Represents a legal case / administrative proceeding."""

    name: str
    agency_name: str = ""
    agency_type: str = "federal"
    docket: str = ""
    description: str = ""
    id: Optional[int] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    @classmethod
    def from_row(cls, row) -> "Case":
        return cls(
            id=row["id"],
            name=row["name"],
            docket=row["docket"] or "",
            agency_name=row["agency_name"] or "",
            agency_type=row["agency_type"] or "federal",
            description=row["description"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


class CaseManager:
    """Manages case CRUD operations."""

    def __init__(self, db: Database):
        self.db = db

    def create(self, name: str, **kwargs) -> Case:
        self.db.execute(
            """INSERT INTO cases (name, docket, agency_name, agency_type, description)
               VALUES (?, ?, ?, ?, ?)""",
            (
                name,
                kwargs.get("docket", ""),
                kwargs.get("agency_name", ""),
                kwargs.get("agency_type", "federal"),
                kwargs.get("description", ""),
            ),
        )
        row = self.db.fetchone("SELECT * FROM cases WHERE name = ?", (name,))
        return Case.from_row(row)

    def get(self, name: str) -> Optional[Case]:
        row = self.db.fetchone("SELECT * FROM cases WHERE name = ?", (name,))
        return Case.from_row(row) if row else None

    def get_by_id(self, case_id: int) -> Optional[Case]:
        row = self.db.fetchone("SELECT * FROM cases WHERE id = ?", (case_id,))
        return Case.from_row(row) if row else None

    def list_all(self) -> list[Case]:
        rows = self.db.fetchall("SELECT * FROM cases ORDER BY created_at DESC")
        return [Case.from_row(r) for r in rows]

    def update(self, name: str, **kwargs) -> Optional[Case]:
        fields = []
        values = []
        for key in ("docket", "agency_name", "agency_type", "description"):
            if key in kwargs:
                fields.append(f"{key} = ?")
                values.append(kwargs[key])
        if not fields:
            return self.get(name)
        values.append(name)
        self.db.execute(
            f"UPDATE cases SET {', '.join(fields)}, updated_at = CURRENT_TIMESTAMP WHERE name = ?",
            tuple(values),
        )
        return self.get(name)

    def delete(self, name: str):
        self.db.execute("DELETE FROM cases WHERE name = ?", (name,))
