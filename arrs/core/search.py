"""Hybrid search engine for ARRS.

Combines SQLite FTS5 full-text search with ChromaDB semantic (vector) search.
"""

import json
from dataclasses import dataclass, field
from typing import Optional

from .database import Database


@dataclass
class SearchQuery:
    """Represents a search query with filters."""

    text: str
    semantic: bool = False
    case_id: Optional[int] = None
    relevance: list[str] = field(default_factory=list)
    privilege: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    status: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    author: Optional[str] = None
    limit: int = 50


@dataclass
class SearchResult:
    """A single search result."""

    doc_id: str
    document_id: int
    title: str
    snippet: str
    score: float
    source: str = "fts"  # "fts" or "semantic"
    metadata: dict = field(default_factory=dict)


class SearchEngine:
    """Hybrid search combining FTS5 and ChromaDB semantic search."""

    def __init__(self, db: Database, chroma_collection=None):
        self.db = db
        self.chroma = chroma_collection
        self._embedder = None

    def _get_embedder(self):
        if self._embedder is None:
            try:
                from sentence_transformers import SentenceTransformer

                self._embedder = SentenceTransformer("all-MiniLM-L6-v2")
            except ImportError:
                raise RuntimeError(
                    "sentence-transformers is required for semantic search. "
                    "Install with: pip install sentence-transformers"
                )
        return self._embedder

    def search(self, query: SearchQuery) -> list[SearchResult]:
        results = []

        fts_results = self._fts_search(query)
        results.extend(fts_results)

        if query.semantic and self.chroma is not None:
            semantic_results = self._semantic_search(query)
            results = self._merge_results(results, semantic_results)

        return results[: query.limit]

    def _fts_search(self, query: SearchQuery) -> list[SearchResult]:
        sql = """
            SELECT d.id, d.doc_id, d.title, d.case_id,
                   snippet(documents_fts, 2, '<b>', '</b>', '...', 64) as snippet,
                   rank
            FROM documents_fts fts
            JOIN documents d ON d.id = fts.rowid
            WHERE documents_fts MATCH ?
        """
        params = [query.text]

        if query.case_id is not None:
            sql += " AND d.case_id = ?"
            params.append(query.case_id)

        if query.status:
            sql += " AND d.status = ?"
            params.append(query.status)

        sql += " ORDER BY rank LIMIT ?"
        params.append(query.limit)

        rows = self.db.fetchall(sql, tuple(params))
        results = []
        for r in rows:
            results.append(
                SearchResult(
                    doc_id=r["doc_id"],
                    document_id=r["id"],
                    title=r["title"] or "",
                    snippet=r["snippet"] or "",
                    score=abs(r["rank"]),
                    source="fts",
                )
            )

        if query.relevance or query.tags:
            results = self._apply_code_filters(results, query)

        return results

    def _semantic_search(self, query: SearchQuery) -> list[SearchResult]:
        if self.chroma is None:
            return []

        embedder = self._get_embedder()
        query_embedding = embedder.encode([query.text])[0].tolist()

        where_filter = {}
        if query.case_id is not None:
            where_filter["case_id"] = query.case_id

        chroma_results = self.chroma.query(
            query_embeddings=[query_embedding],
            n_results=query.limit,
            where=where_filter if where_filter else None,
        )

        results = []
        if chroma_results and chroma_results["ids"]:
            for i, doc_id in enumerate(chroma_results["ids"][0]):
                meta = chroma_results["metadatas"][0][i] if chroma_results["metadatas"] else {}
                distance = chroma_results["distances"][0][i] if chroma_results["distances"] else 0
                snippet = ""
                if chroma_results["documents"] and chroma_results["documents"][0]:
                    snippet = chroma_results["documents"][0][i][:200]

                results.append(
                    SearchResult(
                        doc_id=doc_id,
                        document_id=meta.get("document_id", 0),
                        title=meta.get("title", ""),
                        snippet=snippet,
                        score=1.0 / (1.0 + distance),
                        source="semantic",
                        metadata=meta,
                    )
                )
        return results

    def _merge_results(
        self, fts_results: list[SearchResult], semantic_results: list[SearchResult]
    ) -> list[SearchResult]:
        seen = {}
        for r in fts_results:
            seen[r.doc_id] = r

        for r in semantic_results:
            if r.doc_id in seen:
                existing = seen[r.doc_id]
                existing.score = (existing.score + r.score) / 2
                existing.source = "hybrid"
            else:
                seen[r.doc_id] = r

        merged = list(seen.values())
        merged.sort(key=lambda x: x.score, reverse=True)
        return merged

    def _apply_code_filters(
        self, results: list[SearchResult], query: SearchQuery
    ) -> list[SearchResult]:
        if not results:
            return results

        doc_ids = [r.document_id for r in results]
        placeholders = ",".join("?" * len(doc_ids))

        if query.relevance:
            rows = self.db.fetchall(
                f"""SELECT document_id FROM document_codes
                    WHERE document_id IN ({placeholders})
                    AND code_type = 'relevance'
                    AND code_value IN ({','.join('?' * len(query.relevance))})""",
                tuple(doc_ids + query.relevance),
            )
            allowed = {r["document_id"] for r in rows}
            results = [r for r in results if r.document_id in allowed]

        if query.tags:
            rows = self.db.fetchall(
                f"""SELECT document_id FROM document_tags
                    WHERE document_id IN ({placeholders})
                    AND tag IN ({','.join('?' * len(query.tags))})""",
                tuple(doc_ids + query.tags),
            )
            allowed = {r["document_id"] for r in rows}
            results = [r for r in results if r.document_id in allowed]

        return results

    def index_document(self, document_id: int, text: str, metadata: dict = None):
        """Add a document to the semantic search index."""
        if self.chroma is None:
            return

        embedder = self._get_embedder()
        embedding = embedder.encode([text])[0].tolist()

        meta = metadata or {}
        meta["document_id"] = document_id

        self.chroma.add(
            ids=[str(document_id)],
            embeddings=[embedding],
            documents=[text[:10000]],
            metadatas=[meta],
        )
