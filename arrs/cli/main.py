"""ARRS Command-Line Interface.

Click-based CLI for case management, document ingestion, review, coding, analysis, and export.
"""

import json
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from ..core.database import Database
from ..core.case import CaseManager
from ..core.document import DocumentManager, DocumentStatus
from ..core.coding import CodingManager, RelevanceCode, PrivilegeCode
from ..core.search import SearchEngine, SearchQuery
from ..config.loader import load_config, load_case_config, save_case_config

console = Console()


def get_db(config=None):
    config = config or load_config()
    db_path = config.get("database", {}).get("path", "arrs.db")
    return Database(db_path)


@click.group()
@click.option("--config", "config_path", default=None, help="Path to ARRS config file")
@click.pass_context
def cli(ctx, config_path):
    """ARRS - Administrative Record Review System.

    AI-powered legal document review for administrative proceedings.
    """
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config(config_path)
    ctx.obj["db"] = get_db(ctx.obj["config"])


# ── Case Commands ──────────────────────────────────────────────────────


@cli.group()
@click.pass_context
def case(ctx):
    """Manage cases."""
    pass


@case.command("create")
@click.option("--name", required=True, help="Case name")
@click.option("--agency", default="", help="Agency name")
@click.option("--agency-type", default="federal", type=click.Choice(["federal", "state", "local"]))
@click.option("--docket", default="", help="Docket/case number")
@click.option("--description", default="", help="Case description")
@click.pass_context
def case_create(ctx, name, agency, agency_type, docket, description):
    """Create a new case."""
    cm = CaseManager(ctx.obj["db"])
    existing = cm.get(name)
    if existing:
        console.print(f"[red]Case '{name}' already exists.[/red]")
        sys.exit(1)

    c = cm.create(
        name=name,
        agency_name=agency,
        agency_type=agency_type,
        docket=docket,
        description=description,
    )
    console.print(f"[green]Created case:[/green] {c.name} (ID: {c.id})")

    # Save case config
    config = {
        "name": name,
        "docket": docket,
        "agency": {"name": agency, "type": agency_type},
        "description": description,
        "legal_theories": [],
        "coding_scheme": {
            "relevance": ["hot", "relevant", "neutral", "irrelevant", "adverse"],
            "privilege": ["privileged", "work_product", "deliberative", "confidential"],
        },
    }
    config_path = f"config/cases/{name.lower().replace(' ', '_')}.yaml"
    Path(config_path).parent.mkdir(parents=True, exist_ok=True)
    save_case_config(config, config_path)
    console.print(f"[dim]Config saved: {config_path}[/dim]")


@case.command("list")
@click.pass_context
def case_list(ctx):
    """List all cases."""
    cm = CaseManager(ctx.obj["db"])
    cases = cm.list_all()
    if not cases:
        console.print("[dim]No cases found.[/dim]")
        return

    table = Table(title="Cases")
    table.add_column("ID", style="cyan")
    table.add_column("Name", style="bold")
    table.add_column("Agency")
    table.add_column("Docket")
    table.add_column("Created")

    for c in cases:
        table.add_row(str(c.id), c.name, c.agency_name, c.docket, c.created_at or "")

    console.print(table)


@case.command("info")
@click.argument("name")
@click.pass_context
def case_info(ctx, name):
    """Show case details."""
    cm = CaseManager(ctx.obj["db"])
    dm = DocumentManager(ctx.obj["db"])
    c = cm.get(name)
    if not c:
        console.print(f"[red]Case '{name}' not found.[/red]")
        sys.exit(1)

    counts = dm.count_by_case(c.id)
    total = sum(counts.values())

    panel = Panel(
        f"[bold]{c.name}[/bold]\n"
        f"Docket: {c.docket}\n"
        f"Agency: {c.agency_name} ({c.agency_type})\n"
        f"Description: {c.description}\n"
        f"Documents: {total} (processed: {counts.get('processed', 0)}, "
        f"pending: {counts.get('pending', 0)})\n"
        f"Created: {c.created_at}",
        title="Case Info",
    )
    console.print(panel)


# ── Ingest Commands ────────────────────────────────────────────────────


@cli.command()
@click.argument("path")
@click.option("--case", "case_name", required=True, help="Case name")
@click.option("--ocr/--no-ocr", default=True, help="Enable OCR for scanned documents")
@click.option("--recursive/--no-recursive", default=True, help="Process subdirectories")
@click.pass_context
def ingest(ctx, path, case_name, ocr, recursive):
    """Ingest documents from a file or directory."""
    from ..modules.ingest.pdf_processor import PDFProcessor, BatchIngestor

    cm = CaseManager(ctx.obj["db"])
    case_obj = cm.get(case_name)
    if not case_obj:
        console.print(f"[red]Case '{case_name}' not found. Create it first.[/red]")
        sys.exit(1)

    dm = DocumentManager(ctx.obj["db"])
    processor = PDFProcessor(ocr_enabled=ocr)
    ingestor = BatchIngestor(processor, dm)

    target = Path(path)
    if target.is_dir():
        console.print(f"[cyan]Ingesting directory:[/cyan] {path}")
        results = ingestor.ingest_directory(path, case_obj.id, recursive=recursive)
    elif target.is_file():
        console.print(f"[cyan]Ingesting file:[/cyan] {path}")
        results = [ingestor._ingest_file(target, case_obj.id)]
    else:
        console.print(f"[red]Path not found: {path}[/red]")
        sys.exit(1)

    success = sum(1 for r in results if r.get("status") == "processed")
    errors = sum(1 for r in results if r.get("status") == "error")
    console.print(f"[green]Ingested: {success}[/green] | [red]Errors: {errors}[/red]")

    for r in results:
        if r.get("status") == "error":
            console.print(f"  [red]Error:[/red] {r.get('file', '?')}: {r.get('error', '')}")


# ── Review Commands ────────────────────────────────────────────────────


@cli.command()
@click.option("--case", "case_name", required=True, help="Case name")
@click.option("--status", default=None, help="Filter by status")
@click.option("--limit", default=50, help="Max documents to show")
@click.pass_context
def review(ctx, case_name, status, limit):
    """Review documents in a case."""
    cm = CaseManager(ctx.obj["db"])
    case_obj = cm.get(case_name)
    if not case_obj:
        console.print(f"[red]Case '{case_name}' not found.[/red]")
        sys.exit(1)

    dm = DocumentManager(ctx.obj["db"])
    docs = dm.list_by_case(case_obj.id, status=status)[:limit]

    if not docs:
        console.print("[dim]No documents found.[/dim]")
        return

    coding = CodingManager(ctx.obj["db"])
    table = Table(title=f"Documents - {case_name}")
    table.add_column("Doc ID", style="cyan")
    table.add_column("Title")
    table.add_column("Type")
    table.add_column("Pages", justify="right")
    table.add_column("Status")
    table.add_column("Codes")

    for doc in docs:
        codes = coding.get_codes(doc.id)
        code_str = ", ".join(f"{c['code_value']}" for c in codes) if codes else "-"
        status_style = "green" if doc.status == "processed" else "yellow"
        table.add_row(
            doc.doc_id,
            doc.title[:40],
            doc.file_type,
            str(doc.page_count),
            f"[{status_style}]{doc.status}[/{status_style}]",
            code_str,
        )

    console.print(table)


# ── Code Commands ──────────────────────────────────────────────────────


@cli.command()
@click.argument("doc_id")
@click.option("--tags", default="", help="Comma-separated tags (e.g., hot,relevant)")
@click.option("--privilege", default="", help="Privilege code")
@click.option("--note", default="", help="Coding note")
@click.pass_context
def code(ctx, doc_id, tags, privilege, note):
    """Apply codes/tags to a document."""
    dm = DocumentManager(ctx.obj["db"])
    doc = dm.get(doc_id)
    if not doc:
        console.print(f"[red]Document '{doc_id}' not found.[/red]")
        sys.exit(1)

    coding = CodingManager(ctx.obj["db"])

    if tags:
        for tag in tags.split(","):
            tag = tag.strip()
            if tag in [e.value for e in RelevanceCode]:
                coding.apply_code(doc.id, "relevance", tag, notes=note)
                console.print(f"  [green]Relevance:[/green] {tag}")
            else:
                coding.add_tag(doc.id, tag)
                console.print(f"  [green]Tag:[/green] {tag}")

    if privilege:
        coding.apply_code(doc.id, "privilege", privilege, notes=note)
        console.print(f"  [green]Privilege:[/green] {privilege}")

    console.print(f"[green]Coded document {doc_id}[/green]")


# ── Search Commands ────────────────────────────────────────────────────


@cli.command()
@click.argument("query_text")
@click.option("--case", "case_name", default=None, help="Limit to case")
@click.option("--semantic/--no-semantic", default=False, help="Enable semantic search")
@click.option("--relevance", default="", help="Filter by relevance codes (comma-separated)")
@click.option("--limit", default=20, help="Max results")
@click.pass_context
def search(ctx, query_text, case_name, semantic, relevance, limit):
    """Search documents."""
    db = ctx.obj["db"]
    case_id = None
    if case_name:
        cm = CaseManager(db)
        case_obj = cm.get(case_name)
        if case_obj:
            case_id = case_obj.id

    engine = SearchEngine(db)
    query = SearchQuery(
        text=query_text,
        semantic=semantic,
        case_id=case_id,
        relevance=relevance.split(",") if relevance else [],
        limit=limit,
    )

    results = engine.search(query)
    if not results:
        console.print("[dim]No results found.[/dim]")
        return

    for r in results:
        console.print(f"[cyan]{r.doc_id}[/cyan] [{r.source}] score={r.score:.3f}")
        console.print(f"  {r.title}")
        if r.snippet:
            console.print(f"  [dim]{r.snippet[:120]}...[/dim]")
        console.print()


# ── Analyze Commands ───────────────────────────────────────────────────


@cli.group()
@click.pass_context
def analyze(ctx):
    """Run analysis on case documents."""
    pass


@analyze.command("theories")
@click.option("--case", "case_name", required=True, help="Case name")
@click.option("--theory", "theory_ids", multiple=True, help="Specific theory IDs to check")
@click.option("--min-score", default=0.1, help="Minimum score threshold")
@click.pass_context
def analyze_theories(ctx, case_name, theory_ids, min_score):
    """Detect legal theory evidence in documents."""
    from ..modules.analyze.legal_theory import LegalTheoryAnalyzer

    db = ctx.obj["db"]
    cm = CaseManager(db)
    case_obj = cm.get(case_name)
    if not case_obj:
        console.print(f"[red]Case '{case_name}' not found.[/red]")
        sys.exit(1)

    dm = DocumentManager(db)
    docs = dm.list_by_case(case_obj.id, status="processed")
    if not docs:
        console.print("[dim]No processed documents found.[/dim]")
        return

    analyzer = LegalTheoryAnalyzer()
    theory_list = list(theory_ids) if theory_ids else None

    console.print(f"[cyan]Analyzing {len(docs)} documents...[/cyan]")
    all_results = []

    for doc in docs:
        results = analyzer.analyze_document(doc.text_content, theory_list)
        for r in results:
            if r["score"] >= min_score:
                r["doc_id"] = doc.doc_id
                r["doc_title"] = doc.title
                all_results.append(r)

                # Store in database
                db.execute(
                    """INSERT INTO analysis_results
                       (document_id, analysis_type, theory_id, score, confidence, evidence)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        doc.id,
                        "legal_theory",
                        r["theory_id"],
                        r["score"],
                        r["confidence"],
                        json.dumps(r["matches"][:5]),
                    ),
                )

    if not all_results:
        console.print("[dim]No significant theory matches found.[/dim]")
        return

    all_results.sort(key=lambda x: x["score"], reverse=True)

    table = Table(title="Legal Theory Analysis Results")
    table.add_column("Doc ID", style="cyan")
    table.add_column("Theory")
    table.add_column("Score", justify="right")
    table.add_column("Confidence")
    table.add_column("Matches", justify="right")

    for r in all_results[:50]:
        conf_style = {"high": "red bold", "moderate": "yellow", "low": "dim"}.get(
            r["confidence"], "dim"
        )
        table.add_row(
            r["doc_id"],
            r["theory_name"],
            f"{r['score']:.3f}",
            f"[{conf_style}]{r['confidence']}[/{conf_style}]",
            str(r["match_count"]),
        )

    console.print(table)
    console.print(f"\n[bold]Total matches: {len(all_results)}[/bold]")


@analyze.command("contradictions")
@click.option("--case", "case_name", required=True, help="Case name")
@click.option("--entity", default=None, help="Entity name to check")
@click.option("--ai/--no-ai", default=False, help="Use Claude for deeper analysis")
@click.pass_context
def analyze_contradictions(ctx, case_name, entity, ai):
    """Find contradictions in the administrative record."""
    from ..modules.analyze.contradictions import ContradictionFinder

    db = ctx.obj["db"]
    cm = CaseManager(db)
    case_obj = cm.get(case_name)
    if not case_obj:
        console.print(f"[red]Case '{case_name}' not found.[/red]")
        sys.exit(1)

    dm = DocumentManager(db)
    docs = dm.list_by_case(case_obj.id, status="processed")

    finder = ContradictionFinder(db)

    entities_to_check = [entity] if entity else _extract_entity_names(db, case_obj.id)
    if not entities_to_check:
        console.print("[dim]No entities to check. Specify --entity.[/dim]")
        return

    all_contradictions = []
    for ent in entities_to_check:
        console.print(f"[cyan]Checking: {ent}[/cyan]")
        statements = []
        for doc in docs:
            stmts = finder.extract_statements(doc.text_content, ent, doc.id)
            statements.extend(stmts)

        if len(statements) >= 2:
            contradictions = finder.find_contradictions(statements, use_ai=ai)
            for c in contradictions:
                finder.store_contradiction(case_obj.id, c)
                all_contradictions.append(c)

    if not all_contradictions:
        console.print("[dim]No contradictions detected.[/dim]")
        return

    table = Table(title="Detected Contradictions")
    table.add_column("Entity")
    table.add_column("Type")
    table.add_column("Severity")
    table.add_column("Statement A")
    table.add_column("Statement B")

    for c in all_contradictions:
        sev_style = {"high": "red", "moderate": "yellow", "low": "dim"}.get(c.severity, "dim")
        table.add_row(
            c.statement_a.entity_name,
            c.contradiction_type,
            f"[{sev_style}]{c.severity}[/{sev_style}]",
            c.statement_a.text[:60] + "...",
            c.statement_b.text[:60] + "...",
        )

    console.print(table)


@analyze.command("timeline")
@click.option("--case", "case_name", required=True, help="Case name")
@click.option("--build/--no-build", default=True, help="Build timeline from documents")
@click.option("--anomalies/--no-anomalies", default=True, help="Detect anomalies")
@click.pass_context
def analyze_timeline(ctx, case_name, build, anomalies):
    """Build and analyze case timeline."""
    from ..modules.analyze.timeline import TimelineAnalyzer

    db = ctx.obj["db"]
    cm = CaseManager(db)
    case_obj = cm.get(case_name)
    if not case_obj:
        console.print(f"[red]Case '{case_name}' not found.[/red]")
        sys.exit(1)

    analyzer = TimelineAnalyzer(db)

    if build:
        dm = DocumentManager(db)
        docs = dm.list_by_case(case_obj.id, status="processed")
        count = analyzer.build_from_documents(case_obj.id, docs)
        console.print(f"[green]Extracted {count} timeline events.[/green]")

    events = analyzer.get_timeline(case_obj.id)
    if not events:
        console.print("[dim]No timeline events.[/dim]")
        return

    table = Table(title=f"Timeline - {case_name}")
    table.add_column("Date", style="cyan")
    table.add_column("Type")
    table.add_column("Description")
    table.add_column("Anomaly")

    for e in events[:100]:
        anomaly_str = f"[red]{e.anomaly_reason}[/red]" if e.anomaly_flag else ""
        table.add_row(e.date, e.event_type, e.description[:80], anomaly_str)

    console.print(table)

    if anomalies:
        detected = analyzer.detect_anomalies(case_obj.id)
        if detected:
            console.print(f"\n[bold red]Anomalies Detected: {len(detected)}[/bold red]")
            for a in detected:
                console.print(
                    f"  [{a.severity}] {a.anomaly_type}: {a.description} "
                    f"({a.start_date} - {a.end_date})"
                )


# ── Export Commands ────────────────────────────────────────────────────


@cli.group()
@click.pass_context
def export(ctx):
    """Export case data and reports."""
    pass


@export.command("hot")
@click.option("--case", "case_name", required=True, help="Case name")
@click.option("--format", "fmt", default="markdown", type=click.Choice(["markdown", "docx", "html"]))
@click.option("--output", "output_path", default=None, help="Output file path")
@click.pass_context
def export_hot(ctx, case_name, fmt, output_path):
    """Export hot-coded documents."""
    from ..modules.export.reports import ReportExporter

    db = ctx.obj["db"]
    cm = CaseManager(db)
    case_obj = cm.get(case_name)
    if not case_obj:
        console.print(f"[red]Case '{case_name}' not found.[/red]")
        sys.exit(1)

    exporter = ReportExporter(db)
    output = exporter.export_by_code(case_obj.id, "relevance", "hot", fmt)

    if output_path:
        Path(output_path).write_text(output)
        console.print(f"[green]Exported to: {output_path}[/green]")
    else:
        console.print(output)


@export.command("obsidian")
@click.option("--case", "case_name", required=True, help="Case name")
@click.option("--vault", required=True, help="Path to Obsidian vault")
@click.pass_context
def export_obsidian(ctx, case_name, vault):
    """Export case analysis to Obsidian vault."""
    from ..modules.export.obsidian import ObsidianExporter

    db = ctx.obj["db"]
    cm = CaseManager(db)
    case_obj = cm.get(case_name)
    if not case_obj:
        console.print(f"[red]Case '{case_name}' not found.[/red]")
        sys.exit(1)

    exporter = ObsidianExporter(db)
    count = exporter.export_case(case_obj, vault)
    console.print(f"[green]Exported {count} notes to Obsidian vault: {vault}[/green]")


# ── Helper Functions ───────────────────────────────────────────────────


def _extract_entity_names(db, case_id):
    """Get entity names from the entities table."""
    rows = db.fetchall(
        "SELECT DISTINCT name FROM entities WHERE case_id = ?", (case_id,)
    )
    return [r["name"] for r in rows]


if __name__ == "__main__":
    cli()
