"""Búsqueda por similitud sobre los fragmentos de la versión vigente."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Sequence

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from korvia.embeddings import LocalModelEmbeddingProvider, content_words
from korvia.models import Document, DocumentChunk, DocumentVersion, USING_PGVECTOR


# Sirven para preguntar, pero no dicen de qué tema se trata.
WEAK_WORDS = "dia dias tengo necesito nuevo nueva quiero"

# Búsqueda con modelo local. Medidos con preguntas inventadas; revisar con reales.
WORD_WEIGHT = 0.03  # cuánto suma cada palabra en común
MIN_SIMILARITY = 0.82  # sin palabras en común, parecido mínimo para citar
CLOSE_TO_BEST = 0.015  # al responder, solo lo casi tan bueno como lo mejor
MAX_CITATIONS = 3


@dataclass(frozen=True)
class Passage:
    """Parte de un fragmento que responde: su texto exacto y su ubicación."""

    position: int
    text: str
    sources: list[str]


def current_version_number():
    """Número de la versión vigente de cada documento (subconsulta correlacionada).

    ``correlate(Document)`` es importante: sin él SQLAlchemy quita también la
    tabla ``document_versions`` de la subconsulta y la consulta queda vacía.
    """
    return (
        select(func.max(DocumentVersion.version_number))
        .where(DocumentVersion.document_id == Document.id)
        .correlate(Document)
        .scalar_subquery()
    )


def find_similar_chunks(
    db: Session,
    tenant_id: str,
    query_vector: Sequence[float],
    top_k: int,
    *,
    space_id: str | None = None,
    metadata_filters: dict[str, str | int | float | bool] | None = None,
) -> list[tuple[DocumentChunk, DocumentVersion, Document, float]]:
    """Devuelve fragmentos con puntaje de similitud (1 = idéntico)."""
    max_version = current_version_number()
    statement = (
        select(DocumentChunk, DocumentVersion, Document)
        .join(
            DocumentVersion,
            and_(
                DocumentChunk.version_id == DocumentVersion.id,
                DocumentChunk.tenant_id == DocumentVersion.tenant_id,
            ),
        )
        .join(
            Document,
            and_(
                DocumentVersion.document_id == Document.id,
                DocumentVersion.tenant_id == Document.tenant_id,
            ),
        )
        .where(
            Document.tenant_id == tenant_id,
            Document.deleted_at.is_(None),
            DocumentChunk.embedding.is_not(None),
            DocumentVersion.version_number == max_version,
        )
    )
    if space_id:
        statement = statement.where(Document.space_id == space_id)
    for key, value in (metadata_filters or {}).items():
        # Comparar como texto: en SQLite el operador == de JSON añade comillas
        # y no coincide con los valores guardados.
        if isinstance(value, bool):
            expected = ("true" if value else "false") if USING_PGVECTOR else ("1" if value else "0")
        else:
            expected = str(value)
        statement = statement.where(Document.metadata_json[key].as_string() == expected)

    if USING_PGVECTOR:
        distance = DocumentChunk.embedding.cosine_distance(list(query_vector))
        rows = db.execute(
            statement.add_columns(distance.label("distance")).order_by(distance).limit(top_k)
        ).all()
        return [(row[0], row[1], row[2], 1.0 - float(row[3])) for row in rows]

    # SQLite no tiene pgvector: se calcula la similitud en Python.
    rows = db.execute(statement).all()
    scored = [
        (chunk, version, document, _cosine_similarity(query_vector, chunk.embedding or ()))
        for chunk, version, document in rows
    ]
    scored.sort(key=lambda item: item[3], reverse=True)
    return scored[:top_k]


def find_relevant_chunks(
    db: Session,
    tenant_id: str,
    query: str,
    query_vector: Sequence[float],
    top_k: int,
    *,
    provider_name: str,
    min_score: float,
    space_id: str | None = None,
    metadata_filters: dict[str, str | int | float | bool] | None = None,
    only_best: bool = False,
) -> list[tuple[DocumentChunk | Passage, DocumentVersion, Document, float]]:
    """Fragmentos que sirven de evidencia para una consulta.

    ``only_best`` es para responder: descarta lo que apenas se relaciona.
    """
    lexical = provider_name == "local-hash"
    by_meaning = provider_name == "local-model"
    # La búsqueda local pide más candidatos porque luego descarta varios.
    matches = find_similar_chunks(
        db,
        tenant_id,
        query_vector,
        top_k * 4 if lexical or by_meaning else top_k,
        space_id=space_id,
        metadata_filters=metadata_filters or {},
    )
    # El modelo local vuelve a puntuar cada sección: el puntaje guardado no decide.
    if not by_meaning:
        matches = [match for match in matches if match[3] >= min_score]
    if lexical:
        matches = keep_shared_words(query, matches, only_best=only_best)
    elif by_meaning:
        matches = rank_sections(query, query_vector, matches, only_best=only_best)
    return matches[:top_k]


def keep_shared_words(query: str, matches: list, *, only_best: bool = False) -> list:
    """Deja solo la sección que responde y descarta lo que no tiene relación.

    Solo para la búsqueda local, que compara palabras.
    """
    words = set(content_words(query))
    wanted = words - set(content_words(WEAK_WORDS)) or words
    found = []
    for chunk, version, document, score in matches:
        if not wanted & set(content_words(getattr(chunk, "text", ""))):
            continue
        shared, passage = best_passage(wanted, chunk)
        found.append((shared, (passage, version, document, score)))
    best = max((shared for shared, _ in found), default=0)
    # Primero lo que comparte más palabras.
    found.sort(key=lambda item: item[0], reverse=True)
    # Para responder, solo lo que comparte más de la mitad que el mejor.
    return [match for shared, match in found if not only_best or shared * 2 > best]


@lru_cache(maxsize=4096)
def _section_vector(text: str) -> tuple[float, ...]:
    return tuple(LocalModelEmbeddingProvider().embed([text])[0])


def rank_sections(
    query: str, query_vector: Sequence[float], matches: list, *, only_best: bool = False
) -> list:
    """Ordena las secciones por significado, con un empujón por palabras en común."""
    words = set(content_words(query))
    wanted = words - set(content_words(WEAK_WORDS)) or words
    sections = []
    for chunk, version, document, _ in matches:
        lines = chunk.text.split("\n")
        titled = len(lines) > 1 and _is_heading(lines[0]) and _is_heading(lines[1])
        for start, end in split_sections(lines):
            text = "\n".join(lines[start:end])
            sources = list(chunk.sources)
            if len(sources) == len(lines):
                sources = sources[start:end]
            # El título del documento da contexto al modelo, pero no cuenta
            # como palabra en común.
            context = text if start == 0 or not titled else f"{lines[0]}\n{text}"
            own = "\n".join(lines[max(start, 1 if titled else 0) : end])
            shared = wanted & set(content_words(own))
            passage = Passage(chunk.position, text, sources)
            sections.append((passage, version, document, context, shared))

    seen = Counter(word for *_, shared in sections for word in shared)
    ranked = []
    for passage, version, document, context, shared in sections:
        similarity = _cosine_similarity(query_vector, _section_vector(context))
        if not shared and similarity < MIN_SIMILARITY:
            continue
        total = similarity + WORD_WEIGHT * sum(1 / seen[word] for word in shared)
        ranked.append((total, (passage, version, document, similarity)))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if only_best and ranked:
        limit = ranked[0][0] - CLOSE_TO_BEST
        ranked = [item for item in ranked if item[0] >= limit][:MAX_CITATIONS]
    return [match for _, match in ranked]


def best_passage(wanted: set[str], chunk) -> tuple[int, Passage]:
    """La sección del fragmento con más palabras de la consulta, sin reescribirla."""
    lines = chunk.text.split("\n")
    sections = split_sections(lines)
    # El título del documento no debe inclinar la elección hacia la primera sección.
    titled = len(lines) > 1 and _is_heading(lines[0]) and _is_heading(lines[1])

    def shared_words(start: int, end: int) -> set[str]:
        return wanted & set(content_words("\n".join(lines[start:end])))

    scores = [len(shared_words(start, end)) for start, end in sections]
    own = [shared_words(max(start, 1 if titled else 0), end) for start, end in sections]
    # Una palabra que sale en pocas secciones ("tóner") orienta más que una
    # que sale en muchas ("impresora").
    seen = Counter(word for words in own for word in words)
    top = max(
        range(len(sections)),
        key=lambda index: (sum(1 / seen[word] for word in own[index]), scores[index]),
    )
    start, end = sections[top]
    sources = list(chunk.sources)
    # Si hay una ubicación por línea, se citan solo las de la sección.
    if len(sources) == len(lines):
        sources = sources[start:end]
    return scores[top], Passage(chunk.position, "\n".join(lines[start:end]), sources)


def split_sections(lines: list[str]) -> list[tuple[int, int]]:
    """Rangos de líneas, cortando antes de cada título.

    Sin títulos reconocibles queda todo junto: es mejor mostrar de más que
    partir un procedimiento.
    """
    cuts = [0]
    for index in range(1, len(lines)):
        if _is_heading(lines[index]) and not _is_heading(lines[index - 1]):
            cuts.append(index)
    return list(zip(cuts, cuts[1:] + [len(lines)]))


def _is_heading(line: str) -> bool:
    line = line.strip()
    return (
        0 < len(line) <= 60
        and line[0] not in "-*•|0123456789"
        and line[0] == line[0].upper()
        and line[-1] not in ".!?:;,"
        and "|" not in line
    )


def _cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)
