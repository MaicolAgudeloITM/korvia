"""Proveedores de embeddings intercambiables.

Por defecto se usa un proveedor local determinista que sirve para probar el
flujo completo sin red ni credenciales. **No es semántica real**: agrupa texto
parecido por palabras. Para búsqueda semántica de verdad, configurar
KORVIA_EMBEDDING_PROVIDER=openai con una clave API.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import unicodedata
import urllib.error
import urllib.request
from typing import Protocol


EMBEDDING_DIM = 384
BATCH_SIZE = 64

# Palabras muy comunes: coincidir en ellas no significa que el texto tenga relación.
STOPWORDS = frozenset(
    """
    al algo ante antes asi aun cada como con contra cual cuales cuando cuanto de del desde
    donde dos el ella ellas ellos en entre era eran es esa esas ese eso esos esta estan estas
    este esto estos fue fueron ha han hace hacer hacia hasta hay la las le les lo los mas me
    mi mis muy ni no nos o otra otras otro otros para pero poco por porque que quien quienes
    se segun ser si sin sobre son su sus tambien tanto te tiene tienen todo todos tu tus un
    una unas uno unos ya yo
    an and are as at be been but by can do does for from has have how if in into is it its
    not of on or that the their there these they this to was were what when where which who
    why will with you your
    """.split()
)


class EmbeddingError(RuntimeError):
    """El proveedor de embeddings no pudo generar los vectores."""


class EmbeddingProvider(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def is_related(self, query: str, text: str) -> bool: ...


class LocalHashEmbeddingProvider:
    """Embedding determinista basado en hash de palabras; solo para desarrollo."""

    name = "local-hash"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [_embed_one(text) for text in texts]

    def is_related(self, query: str, text: str) -> bool:
        # Dos palabras distintas pueden caer en la misma posición del vector:
        # se exige al menos una palabra en común para no citar texto ajeno.
        return not set(_tokens(query)).isdisjoint(_tokens(text))


class OpenAIEmbeddingProvider:
    """Proveedor compatible con la API de embeddings de OpenAI."""

    name = "openai"

    def __init__(self, api_key: str, model: str, base_url: str) -> None:
        self._api_key = api_key
        self._model = model
        self._url = base_url.rstrip("/") + "/embeddings"

    def is_related(self, query: str, text: str) -> bool:
        return True  # Un modelo semántico relaciona textos sin palabras en común.

    def embed(self, texts: list[str]) -> list[list[float]]:
        # Los documentos grandes se envían por tandas para no superar el límite del proveedor.
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            vectors.extend(self._embed_batch(texts[start : start + BATCH_SIZE]))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        payload = json.dumps(
            {
                "model": self._model,
                "input": texts,
                "dimensions": EMBEDDING_DIM,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            self._url,
            data=payload,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.load(response)
            items = sorted(body["data"], key=lambda item: item["index"])
            vectors = [item["embedding"] for item in items]
        except (OSError, KeyError, ValueError) as exc:
            raise EmbeddingError(f"No pude obtener embeddings del proveedor: {exc}") from exc

        if len(vectors) != len(texts):
            raise EmbeddingError("El proveedor devolvió una cantidad de vectores incorrecta.")
        for vector in vectors:
            if len(vector) != EMBEDDING_DIM:
                raise EmbeddingError("El proveedor devolvió vectores de otra dimensión.")
        return vectors


def get_provider() -> EmbeddingProvider:
    selected = os.getenv("KORVIA_EMBEDDING_PROVIDER", "local-hash").strip().lower()
    if selected == "local-hash":
        return LocalHashEmbeddingProvider()
    if selected == "openai":
        api_key = os.getenv("KORVIA_OPENAI_API_KEY", "").strip()
        if not api_key:
            raise EmbeddingError("Falta KORVIA_OPENAI_API_KEY para usar el proveedor OpenAI.")
        model = os.getenv("KORVIA_OPENAI_MODEL", "text-embedding-3-small")
        base_url = os.getenv("KORVIA_OPENAI_BASE_URL", "https://api.openai.com/v1")
        return OpenAIEmbeddingProvider(api_key, model, base_url)
    raise EmbeddingError(f"Proveedor de embeddings desconocido: {selected}")


def _tokens(text: str) -> list[str]:
    """Palabras sin tildes, sin palabras comunes y sin diferencia entre singular y plural."""
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    tokens: list[str] = []
    for token in re.findall(r"\w+", plain):
        if token in STOPWORDS or (len(token) < 2 and not token.isdigit()):
            continue
        for ending in ("s", "e"):
            if len(token) > 3 and token.endswith(ending):
                token = token[:-1]
        tokens.append(token)
    return tokens


def _embed_one(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIM
    for token in _tokens(text):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        vector[index] += 1.0 if digest[4] & 1 else -1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]
