"""Fallos encontrados al revisar el código; cada prueba protege una corrección."""

from pathlib import Path

import korvia.main as main_module
from korvia.document_processing import process_document
from korvia.embeddings import LocalHashEmbeddingProvider


def _space(client) -> str:
    tenant_id = client.get("/api/auth/me").json()["memberships"][0]["tenant_id"]
    space = client.post(f"/api/tenants/{tenant_id}/spaces", json={"name": "General"}).json()
    return f"/api/tenants/{tenant_id}/spaces/{space['id']}"


def _tenant_path(space_path: str) -> str:
    return space_path.split("/spaces/")[0]


def _upload(client, space_path: str, name: str, text: str):
    return client.post(f"{space_path}/documents", files={"file": (name, text.encode("utf-8"))})


def test_se_puede_volver_a_un_contenido_anterior(auth_client) -> None:
    space = _space(auth_client)
    _upload(auth_client, space, "nota.txt", "version uno")
    _upload(auth_client, space, "nota.txt", "version dos")

    response = _upload(auth_client, space, "nota.txt", "version uno")

    assert response.status_code == 201, response.text
    assert response.json()["version"] == 3
    assert response.json()["chunks"][0]["text"] == "version uno"


def test_un_archivo_que_crece_demasiado_no_oculta_la_version_vigente(
    auth_client, tmp_path: Path, monkeypatch
) -> None:
    space = _space(auth_client)
    monkeypatch.setattr(main_module, "SYNC_ROOT", str(tmp_path))
    folder = tmp_path / _tenant_path(space).rsplit("/", 1)[-1]
    folder.mkdir()
    (folder / "nota.txt").write_text("corto", encoding="utf-8")
    auth_client.post(f"{space}/sync")

    monkeypatch.setattr(main_module, "MAX_UPLOAD_BYTES", 10)
    (folder / "nota.txt").write_text("texto mucho mas largo que el limite", encoding="utf-8")
    response = auth_client.post(f"{space}/sync")

    assert response.json()["eliminados"] == 0
    assert response.json()["errores"]
    assert len(auth_client.get(f"{space}/documents").json()["documents"]) == 1


def test_las_fuentes_dicen_el_lugar_y_la_respuesta_no_muestra_datos_internos(auth_client) -> None:
    space = _space(auth_client)
    document = _upload(auth_client, space, "manual.txt", "El filtro se cambia cada seis meses.").json()

    body = auth_client.post(
        f"{_tenant_path(space)}/ask", json={"question": "filtro"}
    ).json()

    assert body["sources"][0]["locations"] == ["línea 1"]
    assert "línea 1" in body["answer"]
    assert document["id"] not in body["answer"]
    assert "similitud" not in body["answer"]


def test_las_palabras_comunes_no_cuentan_como_evidencia(auth_client) -> None:
    space = _space(auth_client)
    _upload(auth_client, space, "cocina.txt", "La receta de la sopa de la casa es de las mejores.")

    body = auth_client.post(
        f"{_tenant_path(space)}/ask", json={"question": "¿cuál es la garantía de las bombas?"}
    ).json()

    assert body["insufficient_evidence"] is True


def test_la_busqueda_local_ignora_tildes_y_plurales() -> None:
    first, second = LocalHashEmbeddingProvider().embed(["Revisión de las máquinas", "revision maquina"])

    assert first == second


def test_reindexar_todo_regenera_vectores_existentes(auth_client) -> None:
    space = _space(auth_client)
    _upload(auth_client, space, "nota.txt", "El filtro azul.")
    url = f"{_tenant_path(space)}/search/reindex"

    assert auth_client.post(url).json()["embedded_chunks"] == 0
    assert auth_client.post(f"{url}?todo=true").json()["embedded_chunks"] == 1


def test_rtf_conserva_tildes_y_parrafos() -> None:
    content = rb"{\rtf1\ansi Revisi\'f3n de m\'e1quinas\par Pr\u243?xima fecha}"

    result = process_document("nota.rtf", content)

    assert [block.text for block in result.blocks] == ["Revisión de máquinas", "Próxima fecha"]


def test_un_txt_con_apertura_de_comentario_no_pierde_el_resto() -> None:
    result = process_document("nota.txt", b"<!-- marca sin cerrar\nDato importante")

    assert "Dato importante" in result.chunks[0].text
