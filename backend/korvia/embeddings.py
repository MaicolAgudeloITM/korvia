"""Proveedores de embeddings intercambiables.

Por defecto se usa un proveedor local determinista que sirve para probar el
flujo completo sin red ni credenciales. **No es semántica real**: agrupa texto
parecido por palabras. Para buscar por significado:

- ``local-model``: modelo instalado en el equipo (nada sale de él). Necesita
  ``requirements-modelo.txt`` y descargar el modelo una vez:
  ``python -m korvia.embeddings``.
- ``openai``: servicio externo con clave API.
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
from functools import lru_cache
from pathlib import Path
from typing import Protocol


EMBEDDING_DIM = 384
BATCH_SIZE = 64
LOCAL_MODEL = "intfloat/multilingual-e5-small"  # licencia MIT

# Palabras que aparecen en casi cualquier texto y no dicen de qué trata.
STOPWORDS = frozenset(
    """
    a al algo an and ante antes aqui are as asi at aun be been but by cada can como con
    contra cual cuales cuando cuanta cuantas cuanto cuantos de debe deben debo del desde do
    does donde dos el ella ellas ellos en entre era eran es esa esas ese eso esos esta estan
    estas este esto estos for from fue fueron ha hace hacen hacer hacia han has hasta have
    hay how if in into is it its la las le les lo los mas me mi mis muy ni no nos not o of on
    or otra otras otro otros para pero poco por porque puede pueden puedo que quien quienes
    se sea segun ser si sin sobre son su sus tambien tanto te that the their there these they
    this tiene tienen to todo todos tu tus un una unas uno unos was were what when where
    which who why will with y ya yo you your
    """.split()
)


# Palabras distintas que en soporte de Sistemas quieren decir lo mismo.
# La primera de cada grupo representa a las demás.
SYNONYMS = (
    "equipo computador computadora pc portatil",
    "falla fallo averia dano danado danada prende",
    "programa aplicacion software",
    "reportar reporte reporta aviso avisar avisa",
    "atasco atascado atascar trabo trabado trabada trabar",
    "wifi inalambrica",
    "toner tinta",
    "horario cierran cierra abren abre",
    "ayuda soporte",
)


def content_words(text: str) -> list[str]:
    """Palabras con significado, sin tildes y reducidas a su raíz aproximada.

    Así "solicita", "solicitar" y "solicitud" cuentan como la misma palabra.
    """
    plain = "".join(
        char for char in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(char)
    )
    words = []
    for token in re.findall(r"\w+", plain):
        if token in STOPWORDS or (len(token) < 2 and not token.isdigit()):
            continue
        root = _root(token)
        words.append(_SAME_AS.get(root, root))
    return words


def _root(word: str) -> str:
    if len(word) > 4 and word.endswith("s"):
        word = word[:-1]
    return word[:7]


_SAME_AS = {
    _root(word): _root(group.split()[0]) for group in SYNONYMS for word in group.split()
}


class EmbeddingError(RuntimeError):
    """El proveedor de embeddings no pudo generar los vectores."""


class EmbeddingProvider(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class LocalHashEmbeddingProvider:
    """Embedding determinista basado en hash de palabras; solo para desarrollo."""

    name = "local-hash"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [_embed_one(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return _embed_one(text)


@lru_cache(maxsize=1)
def _load_model(download: bool = False):
    """Carga el modelo una sola vez. Al usar la aplicación nunca descarga nada."""
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    try:
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType
    except ImportError as exc:
        raise EmbeddingError("Falta instalar requirements-modelo.txt.") from exc

    if LOCAL_MODEL not in {item["model"] for item in TextEmbedding.list_supported_models()}:
        TextEmbedding.add_custom_model(
            model=LOCAL_MODEL,
            pooling=PoolingType.MEAN,
            normalization=True,
            sources=ModelSource(hf=LOCAL_MODEL),
            dim=EMBEDDING_DIM,
            model_file="onnx/model.onnx",
        )
    default = Path(__file__).resolve().parents[2] / "data" / "modelos"
    folder = os.getenv("KORVIA_MODEL_DIR", str(default))
    try:
        return TextEmbedding(LOCAL_MODEL, cache_dir=folder, local_files_only=not download)
    except Exception as exc:  # fastembed no tiene un error propio
        raise EmbeddingError(f"No pude cargar el modelo local: {exc}") from exc


class LocalModelEmbeddingProvider:
    """Busca por significado con un modelo instalado en este equipo."""

    name = "local-model"

    def embed(self, texts: list[str]) -> list[list[float]]:
        # El modelo E5 espera saber si el texto es un documento o una pregunta.
        return self._run([f"passage: {text}" for text in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._run([f"query: {text}"])[0]

    def _run(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in _load_model().embed(texts)]


class OpenAIEmbeddingProvider:
    """Proveedor compatible con la API de embeddings de OpenAI."""

    name = "openai"

    def __init__(self, api_key: str, model: str, base_url: str) -> None:
        self._api_key = api_key
        self._model = model
        self._url = base_url.rstrip("/") + "/embeddings"

    def embed_query(self, text: str) -> list[float]:
        return self.embed([text])[0]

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
    if selected == "local-model":
        return LocalModelEmbeddingProvider()
    if selected == "openai":
        api_key = os.getenv("KORVIA_OPENAI_API_KEY", "").strip()
        if not api_key:
            raise EmbeddingError("Falta KORVIA_OPENAI_API_KEY para usar el proveedor OpenAI.")
        model = os.getenv("KORVIA_OPENAI_MODEL", "text-embedding-3-small")
        base_url = os.getenv("KORVIA_OPENAI_BASE_URL", "https://api.openai.com/v1")
        return OpenAIEmbeddingProvider(api_key, model, base_url)
    raise EmbeddingError(f"Proveedor de embeddings desconocido: {selected}")


def _embed_one(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIM
    for token in content_words(text):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        vector[index] += 1.0 if digest[4] & 1 else -1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]


if __name__ == "__main__":
    _load_model(download=True)
    print("Modelo listo.")
