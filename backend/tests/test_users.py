"""Roles, gestión de usuarios y contraseñas temporales."""


def tenant_of(auth_client) -> str:
    return auth_client.get("/api/auth/me").json()["memberships"][0]["tenant_id"]


def create_user(auth_client, tenant_id: str, email: str, role: str) -> dict:
    response = auth_client.post(
        f"/api/tenants/{tenant_id}/members", json={"email": email, "role": role}
    )
    assert response.status_code == 201, response.text
    return response.json()


def sign_in(client, email: str, password: str) -> dict:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def activate(client, auth_client, tenant_id: str, email: str, role: str):
    """Crea un usuario, cambia su contraseña temporal y devuelve su sesión."""
    created = create_user(auth_client, tenant_id, email, role)
    headers = sign_in(client, email, created["temporary_password"])
    changed = client.post(
        "/api/auth/password",
        json={"current_password": created["temporary_password"], "new_password": "clave-nueva-123"},
        headers=headers,
    )
    assert changed.status_code == 204
    return created["user_id"], headers


def test_un_usuario_nuevo_debe_cambiar_la_contrasena_temporal(auth_client, client) -> None:
    tenant_id = tenant_of(auth_client)
    created = create_user(auth_client, tenant_id, "nuevo@ejemplo.com", "member")
    headers = sign_in(client, "nuevo@ejemplo.com", created["temporary_password"])

    bloqueado = client.get(f"/api/tenants/{tenant_id}/spaces", headers=headers)
    cambiado = client.post(
        "/api/auth/password",
        json={"current_password": created["temporary_password"], "new_password": "clave-nueva-123"},
        headers=headers,
    )

    assert bloqueado.status_code == 403
    assert cambiado.status_code == 204
    assert client.get(f"/api/tenants/{tenant_id}/spaces", headers=headers).status_code == 200


def test_el_editor_crea_areas_pero_no_gestiona_usuarios(auth_client, client) -> None:
    tenant_id = tenant_of(auth_client)
    _, editor = activate(client, auth_client, tenant_id, "editor@ejemplo.com", "editor")

    area = client.post(f"/api/tenants/{tenant_id}/spaces", json={"name": "A"}, headers=editor)

    assert area.status_code == 201
    assert client.get(f"/api/tenants/{tenant_id}/members", headers=editor).status_code == 403
    assert client.get(f"/api/tenants/{tenant_id}/audit", headers=editor).status_code == 403


def test_solo_el_superusuario_ve_la_actividad(auth_client, client) -> None:
    tenant_id = tenant_of(auth_client)
    _, admin = activate(client, auth_client, tenant_id, "jefe@ejemplo.com", "admin")
    audit = f"/api/tenants/{tenant_id}/audit"

    assert client.get(audit, headers=admin).status_code == 403
    assert auth_client.get(audit).status_code == 200


def test_cada_persona_cambia_su_propio_nombre(auth_client, client) -> None:
    tenant_id = tenant_of(auth_client)
    _, member = activate(client, auth_client, tenant_id, "ana@ejemplo.com", "member")

    saved = client.patch("/api/auth/profile", json={"full_name": "  Ana   Pérez "}, headers=member)

    assert saved.status_code == 200
    assert saved.json()["full_name"] == "Ana Pérez"
    assert client.get("/api/auth/me", headers=member).json()["user"]["full_name"] == "Ana Pérez"
    members = auth_client.get(f"/api/tenants/{tenant_id}/members").json()["members"]
    assert [item["full_name"] for item in members] == ["", "Ana Pérez"]


def test_el_administrador_solo_gestiona_roles_inferiores(auth_client, client) -> None:
    tenant_id = tenant_of(auth_client)
    owner_id = auth_client.get("/api/auth/me").json()["user"]["id"]
    _, admin = activate(client, auth_client, tenant_id, "admin@ejemplo.com", "admin")
    members = f"/api/tenants/{tenant_id}/members"

    alta = client.post(members, json={"email": "e@ejemplo.com", "role": "editor"}, headers=admin)
    otro_admin = client.post(members, json={"email": "a2@ejemplo.com", "role": "admin"}, headers=admin)
    ascenso = client.patch(f"{members}/{alta.json()['user_id']}", json={"role": "owner"}, headers=admin)
    contra_dueno = client.delete(f"{members}/{owner_id}", headers=admin)

    assert alta.status_code == 201
    assert otro_admin.status_code == 403
    assert ascenso.status_code == 403
    assert contra_dueno.status_code == 403


def test_nadie_cambia_su_propio_acceso(auth_client) -> None:
    tenant_id = tenant_of(auth_client)
    owner_id = auth_client.get("/api/auth/me").json()["user"]["id"]
    url = f"/api/tenants/{tenant_id}/members/{owner_id}"

    assert auth_client.patch(url, json={"role": "member"}).status_code == 409
    assert auth_client.delete(url).status_code == 409


def test_cambiar_rol_quitar_y_restablecer(auth_client, client) -> None:
    tenant_id = tenant_of(auth_client)
    user_id, headers = activate(client, auth_client, tenant_id, "m@ejemplo.com", "member")
    url = f"/api/tenants/{tenant_id}/members/{user_id}"

    assert auth_client.patch(url, json={"role": "editor"}).json()["role"] == "editor"

    nueva = auth_client.post(f"{url}/password").json()["temporary_password"]
    assert client.get("/api/auth/me", headers=headers).status_code == 401

    headers = sign_in(client, "m@ejemplo.com", nueva)
    assert auth_client.delete(url).status_code == 204
    assert client.get("/api/auth/me", headers=headers).json()["memberships"] == []
