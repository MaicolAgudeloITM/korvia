"""API local para probar la extracción de documentos de KORVIA."""

from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator

from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from korvia.chat import ChatError, ChatSource, NO_EVIDENCE_ANSWER, get_chat_provider
from korvia.auth import (
    check_login_attempt,
    clear_login_failures,
    get_current_user,
    hash_password,
    issue_token,
    normalize_email,
    record_login_failure,
    require_manage_access,
    require_owner_access,
    revoke_sessions,
    require_read_access,
    require_write_access,
    revoke_token,
    validate_email,
    verify_password,
)
from korvia.database import get_session, initialize_database
from korvia.embeddings import EmbeddingError, get_provider
from korvia.document_processing import (
    DocumentProcessingError,
    OCRProcessingError,
    OCRUnavailableError,
    SUPPORTED_EXTENSIONS,
    UnsupportedDocumentType,
    process_document,
)
from korvia.file_storage import remove_original, save_original
from korvia.search import current_version_number, find_relevant_chunks
from korvia.sync import SyncError, collect_source_files
from korvia.models import (
    ROLE_ADMIN,
    ROLE_EDITOR,
    ROLE_MEMBER,
    ROLE_OWNER,
    ROLE_RANK,
    Agent,
    AgentRun,
    AuditEvent,
    Document,
    DocumentChunk,
    DocumentVersion,
    KnowledgeSpace,
    Membership,
    SyncedFile,
    SyncRun,
    Tenant,
    User,
    utc_now,
)


MAX_UPLOAD_BYTES = int(os.getenv("KORVIA_MAX_UPLOAD_BYTES", "25000000"))
MIN_ANSWER_SCORE = float(os.getenv("KORVIA_MIN_ANSWER_SCORE", "0.05"))
SYNC_ROOT = os.getenv("KORVIA_SYNC_ROOT", "").strip()
WEB_DIR = Path(__file__).resolve().parent / "web"
ROLE_LABELS = {
    ROLE_OWNER: "superusuario",
    ROLE_ADMIN: "administrador",
    ROLE_EDITOR: "editor",
    ROLE_MEMBER: "miembro",
}
WEB_HEADERS = {"Cache-Control": "no-cache"}
VALID_METADATA_VALUES = (str, int, float, bool, type(None))


class DocumentError(RuntimeError):
    """Error de archivo que la API convierte en respuesta HTTP."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class VersionAlreadyExists(RuntimeError):
    """El archivo ya está guardado con ese contenido."""

    def __init__(self, document: Document) -> None:
        super().__init__("Esta versión ya está guardada.")
        self.document = document


def _spanish_validation_detail(errors: list[dict]) -> str:
    """Convierte los errores de Pydantic en frases cortas en español."""
    labels = {
        "email": "email",
        "password": "contraseña",
        "new_password": "contraseña",
        "company_name": "dependencia",
        "name": "nombre",
        "query": "búsqueda",
        "question": "pregunta",
        "steps": "pasos",
    }
    messages: list[str] = []
    for error in errors:
        parts = [str(part) for part in error.get("loc", ()) if part not in {"body", "query", "path"}]
        field = labels.get(parts[-1], parts[-1]) if parts else "dato"
        context = error.get("ctx") or {}
        kind = error.get("type", "")

        if kind == "string_too_short":
            adjective = "corta" if field == "contraseña" else "corto"
            minimum = context.get("min_length")
            suffix = f" (mínimo {minimum})" if minimum is not None else ""
            messages.append(f"{field}: demasiado {adjective}{suffix}")
        elif kind == "string_too_long":
            adjective = "larga" if field == "contraseña" else "largo"
            maximum = context.get("max_length")
            suffix = f" (máximo {maximum})" if maximum is not None else ""
            messages.append(f"{field}: demasiado {adjective}{suffix}")
        elif kind == "too_short":
            minimum = context.get("min_length")
            suffix = f" (mínimo {minimum})" if minimum is not None else ""
            messages.append(f"{field}: faltan elementos{suffix}")
        elif kind == "missing":
            messages.append(f"{field}: falta este dato")
        else:
            messages.append(f"{field}: valor no válido")
    return "; ".join(messages) or "Revisa los datos enviados."


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    initialize_database()
    yield


app = FastAPI(
    title="KORVIA — prototipo local",
    description="Extrae y versiona documentos institucionales con acceso controlado.",
    version="0.10.0",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Devuelve errores de datos en español, sin textos internos de Pydantic."""
    return JSONResponse(
        status_code=422,
        content={"detail": _spanish_validation_detail(exc.errors())},
    )


@app.middleware("http")
async def security_headers(request: Request, call_next) -> Response:
    """Cabeceras básicas para evitar marcos ajenos y guardar respuestas."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


class ChunkResponse(BaseModel):
    index: int
    text: str
    sources: list[str]


class DocumentInspectionResponse(BaseModel):
    filename: str
    extraction_method: str
    block_count: int
    chunks: list[ChunkResponse]
    warnings: list[str]


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class TenantResponse(BaseModel):
    id: str
    name: str
    created_at: datetime


class SpaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class SpaceResponse(BaseModel):
    id: str
    tenant_id: str
    name: str
    created_at: datetime


class StoredChunkResponse(BaseModel):
    position: int
    text: str
    sources: list[str]


class DocumentSummaryResponse(BaseModel):
    id: str
    tenant_id: str
    space_id: str
    filename: str
    file_extension: str
    content_sha256: str
    extraction_method: str
    warning_messages: list[str]
    metadata: dict[str, str | int | float | bool | None]
    chunk_count: int
    version_count: int
    created_at: datetime
    updated_at: datetime


class DocumentResponse(DocumentSummaryResponse):
    version: int
    deleted_at: datetime | None
    chunks: list[StoredChunkResponse]


class DocumentListResponse(BaseModel):
    documents: list[DocumentSummaryResponse]


class VersionSummaryResponse(BaseModel):
    version_number: int
    filename: str
    content_sha256: str
    extraction_method: str
    warning_messages: list[str]
    created_at: datetime


class VersionListResponse(BaseModel):
    versions: list[VersionSummaryResponse]


class VersionResponse(BaseModel):
    version_number: int
    filename: str
    extraction_method: str
    warning_messages: list[str]
    created_at: datetime
    chunks: list[StoredChunkResponse]


class MetadataUpdateRequest(BaseModel):
    metadata: dict[str, str | int | float | bool | None]


DEFAULT_TENANT_NAME = "Mi dependencia"


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=120)
    # Vacío: se usa un nombre provisional que se cambia en la guía rápida.
    company_name: str = Field(default="", max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    id: str
    email: str
    created_at: datetime
    must_change_password: bool = False
    full_name: str = ""


class SessionResponse(BaseModel):
    token: str
    user: UserResponse


class RegistrationResponse(SessionResponse):
    tenant: TenantResponse


class MembershipResponse(BaseModel):
    tenant_id: str
    tenant_name: str
    role: str


class MeResponse(BaseModel):
    user: UserResponse
    memberships: list[MembershipResponse]


class AddMemberRequest(BaseModel):
    email: str = Field(min_length=5, max_length=320)
    role: str = Field(default=ROLE_MEMBER, max_length=20)


class MemberResponse(BaseModel):
    user_id: str
    email: str
    full_name: str = ""
    role: str
    created_at: datetime


class MemberListResponse(BaseModel):
    members: list[MemberResponse]


class NewMemberResponse(MemberResponse):
    # Solo llega cuando se crea la cuenta; no se guarda en texto plano.
    temporary_password: str | None = None


class UpdateMemberRequest(BaseModel):
    role: str = Field(max_length=20)


class TemporaryPasswordResponse(BaseModel):
    temporary_password: str


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class ProfileRequest(BaseModel):
    full_name: str = Field(max_length=120)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=50)
    space_id: str | None = None
    metadata_filters: dict[str, str | int | float | bool] = Field(default_factory=dict)


class SearchResult(BaseModel):
    document_id: str
    document_filename: str
    version: int
    position: int
    text: str
    sources: list[str]
    score: float
    metadata: dict[str, str | int | float | bool | None]


class SearchResponse(BaseModel):
    provider: str
    results: list[SearchResult]


class ReindexResponse(BaseModel):
    embedded_chunks: int
    provider: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    space_id: str | None = None
    metadata_filters: dict[str, str | int | float | bool] = Field(default_factory=dict)


class AnswerSourceResponse(BaseModel):
    number: int
    document_id: str
    filename: str
    version: int
    position: int
    score: float
    text: str
    locations: list[str] = Field(default_factory=list)


class AskResponse(BaseModel):
    answer: str
    sources: list[AnswerSourceResponse]
    provider: str
    insufficient_evidence: bool


class SyncSummaryResponse(BaseModel):
    revisados: int
    creados: int
    actualizados: int
    sin_cambios: int
    eliminados: int
    errores: list[str]


class SyncedFileResponse(BaseModel):
    relative_path: str
    status: str
    document_id: str | None
    content_sha256: str
    last_synced_at: datetime
    last_error: str | None


class SyncStatusResponse(BaseModel):
    last_sync_at: datetime | None
    last_summary: dict
    files: list[SyncedFileResponse]


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    steps: list[str] = Field(min_length=1, max_length=10)
    space_id: str | None = None
    metadata_filters: dict[str, str | int | float | bool] = Field(default_factory=dict)


class AgentResponse(BaseModel):
    id: str
    tenant_id: str
    name: str
    description: str | None
    steps: list[str]
    space_id: str | None
    metadata_filters: dict[str, str | int | float | bool]
    created_at: datetime
    updated_at: datetime


class AgentStepResult(BaseModel):
    question: str
    answer: str
    sources: list[AnswerSourceResponse]
    insufficient_evidence: bool


class AgentRunResponse(BaseModel):
    run_id: str
    agent_id: str
    report: str
    steps: list[AgentStepResult]
    status: str
    started_at: datetime
    finished_at: datetime


class AgentRunSummary(BaseModel):
    run_id: str
    triggered_by: str | None
    started_at: datetime
    finished_at: datetime
    status: str
    steps_count: int
    error: str | None


class AuditEventResponse(BaseModel):
    id: str
    created_at: datetime
    action: str
    actor_email: str | None
    target_type: str | None
    target_id: str | None
    summary: str | None


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        created_at=user.created_at,
        must_change_password=user.must_change_password,
        full_name=user.full_name,
    )


def _primary_tenant_id(db: Session, user_id: str) -> str | None:
    membership = db.scalar(
        select(Membership)
        .where(Membership.user_id == user_id)
        .order_by(Membership.created_at)
    )
    return membership.tenant_id if membership else None


def _audit(
    db: Session,
    user: User,
    tenant_id: str | None,
    action: str,
    *,
    target_type: str | None = None,
    target_id: str | None = None,
    summary: str | None = None,
) -> None:
    """Escribe un evento en el historial de la dependencia."""
    if not tenant_id:
        return
    db.add(
        AuditEvent(
            tenant_id=tenant_id,
            user_id=user.id,
            actor_email=user.email,
            action=action,
            target_type=target_type,
            target_id=target_id,
            summary=summary,
        )
    )


def _tenant_response(tenant: Tenant) -> TenantResponse:
    return TenantResponse(id=tenant.id, name=tenant.name, created_at=tenant.created_at)


def _require_space(
    db: Session, user: User, tenant_id: str, space_id: str, *, write: bool = False
) -> KnowledgeSpace:
    if write:
        require_write_access(db, user, tenant_id)
    else:
        require_read_access(db, user, tenant_id)
    space = db.scalar(
        select(KnowledgeSpace).where(
            KnowledgeSpace.id == space_id,
            KnowledgeSpace.tenant_id == tenant_id,
        )
    )
    if space is None:
        raise HTTPException(status_code=404, detail="No se encontró el espacio de conocimiento.")
    return space


def _require_optional_space(db: Session, tenant_id: str, space_id: str | None) -> None:
    """Valida el espacio opcional usado por búsqueda y preguntas."""
    if space_id is None:
        return
    space = db.scalar(
        select(KnowledgeSpace).where(
            KnowledgeSpace.id == space_id,
            KnowledgeSpace.tenant_id == tenant_id,
        )
    )
    if space is None:
        raise HTTPException(status_code=404, detail="No se encontró el espacio de conocimiento.")


def _validate_steps(steps: list[str]) -> list[str]:
    cleaned = [step.strip() for step in steps]
    if any(not step or len(step) > 1000 for step in cleaned):
        raise HTTPException(
            status_code=422, detail="Cada paso debe ser una pregunta de 1 a 1000 caracteres."
        )
    return cleaned


def _agent_response(agent: Agent) -> AgentResponse:
    return AgentResponse(
        id=agent.id,
        tenant_id=agent.tenant_id,
        name=agent.name,
        description=agent.description,
        steps=list(agent.steps_json),
        space_id=agent.space_id,
        metadata_filters=agent.metadata_filters_json or {},
        created_at=agent.created_at,
        updated_at=agent.updated_at,
    )


def _get_document(
    db: Session, tenant_id: str, space_id: str, document_id: str, *, include_deleted: bool = False
) -> Document:
    document = db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.tenant_id == tenant_id,
            Document.space_id == space_id,
        )
    )
    if document is None or (document.deleted_at is not None and not include_deleted):
        raise HTTPException(status_code=404, detail="No se encontró el documento.")
    return document


def _document_summary(document: Document) -> DocumentSummaryResponse:
    return DocumentSummaryResponse(
        id=document.id,
        tenant_id=document.tenant_id,
        space_id=document.space_id,
        filename=document.filename,
        file_extension=document.file_extension,
        content_sha256=document.content_sha256,
        extraction_method=document.extraction_method,
        warning_messages=document.warning_messages,
        metadata=document.metadata_json or {},
        chunk_count=len(document.current_version.chunks) if document.current_version else 0,
        version_count=len(document.versions),
        created_at=document.created_at,
        updated_at=document.updated_at,
    )


def _document_response(document: Document) -> DocumentResponse:
    summary = _document_summary(document)
    current = document.current_version
    return DocumentResponse(
        **summary.model_dump(),
        version=current.version_number if current else 0,
        deleted_at=document.deleted_at,
        chunks=[
            StoredChunkResponse(position=chunk.position, text=chunk.text, sources=chunk.sources)
            for chunk in (current.chunks if current else [])
        ],
    )


def _process_upload(filename: str, content: bytes):
    try:
        return process_document(filename, content)
    except UnsupportedDocumentType as exc:
        raise DocumentError(415, str(exc)) from exc
    except OCRUnavailableError as exc:
        raise DocumentError(503, str(exc)) from exc
    except OCRProcessingError as exc:
        raise DocumentError(422, str(exc)) from exc
    except DocumentProcessingError as exc:
        raise DocumentError(422, str(exc)) from exc


@app.get("/favicon.svg", include_in_schema=False)
def web_icon() -> FileResponse:
    return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml", headers=WEB_HEADERS)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "local-prototype"}


@app.get("/", include_in_schema=False)
def web_index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html", headers=WEB_HEADERS)


@app.get("/app.js", include_in_schema=False)
def web_script() -> FileResponse:
    return FileResponse(WEB_DIR / "app.js", media_type="application/javascript", headers=WEB_HEADERS)


@app.get("/tour.js", include_in_schema=False)
def web_tour() -> FileResponse:
    return FileResponse(WEB_DIR / "tour.js", media_type="application/javascript", headers=WEB_HEADERS)


@app.get("/styles.css", include_in_schema=False)
def web_styles() -> FileResponse:
    return FileResponse(WEB_DIR / "styles.css", media_type="text/css", headers=WEB_HEADERS)


@app.post("/api/auth/register", response_model=RegistrationResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_session)) -> RegistrationResponse:
    email = validate_email(payload.email)
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese correo.")

    company_name = payload.company_name.strip() or DEFAULT_TENANT_NAME

    tenant = Tenant(name=company_name)
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=" ".join(payload.full_name.split()),
    )
    db.add_all([tenant, user])
    # Todo se confirma junto al final: no pueden quedar usuarios sin empresa.
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un usuario con ese correo.") from exc

    db.add(Membership(user_id=user.id, tenant_id=tenant.id, role=ROLE_OWNER))
    _audit(
        db, user, tenant.id, "registro", target_type="empresa", target_id=tenant.id,
        summary=f"Creó la dependencia {company_name}.",
    )
    token = issue_token(db, user)
    return RegistrationResponse(
        token=token,
        user=_user_response(user),
        tenant=_tenant_response(tenant),
    )


@app.post("/api/auth/login", response_model=SessionResponse)
def login(
    payload: LoginRequest, request: Request, db: Session = Depends(get_session)
) -> SessionResponse:
    email = normalize_email(payload.email)
    client_host = request.client.host if request.client else None
    check_login_attempt(email, client_host)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        record_login_failure(email, client_host)
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")
    clear_login_failures(email, client_host)
    _audit(
        db, user, _primary_tenant_id(db, user.id), "inicio_sesion", summary="Inició sesión."
    )
    token = issue_token(db, user)
    return SessionResponse(token=token, user=_user_response(user))


@app.get("/api/auth/me", response_model=MeResponse)
def read_me(
    user: User = Depends(get_current_user), db: Session = Depends(get_session)
) -> MeResponse:
    memberships = db.scalars(
        select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at)
    ).all()
    return MeResponse(
        user=_user_response(user),
        memberships=[
            MembershipResponse(
                tenant_id=membership.tenant_id,
                tenant_name=membership.tenant.name,
                role=membership.role,
            )
            for membership in memberships
        ],
    )


@app.post("/api/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    authorization: str | None = Header(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> None:
    _audit(
        db, current_user, _primary_tenant_id(db, current_user.id), "cierre_sesion",
        summary="Cerró sesión.",
    )
    if authorization:
        revoke_token(db, authorization[7:].strip())
    db.commit()


@app.post("/api/tenants", response_model=TenantResponse, status_code=status.HTTP_201_CREATED)
def create_tenant(
    payload: TenantCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> TenantResponse:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="El nombre de la dependencia no puede estar vacío.")
    tenant = Tenant(name=name)
    db.add(tenant)
    db.flush()
    db.add(Membership(user_id=user.id, tenant_id=tenant.id, role=ROLE_OWNER))
    _audit(
        db, user, tenant.id, "crear_empresa", target_type="empresa", target_id=tenant.id,
        summary=f"Creó la dependencia {name}.",
    )
    db.commit()
    return _tenant_response(tenant)


@app.patch("/api/tenants/{tenant_id}", response_model=TenantResponse)
def rename_tenant(
    tenant_id: str,
    payload: TenantCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> TenantResponse:
    require_owner_access(db, user, tenant_id)
    name = " ".join(payload.name.split())
    if not name:
        raise HTTPException(status_code=422, detail="El nombre de la dependencia no puede estar vacío.")
    tenant = db.get(Tenant, tenant_id)
    tenant.name = name
    _audit(
        db, user, tenant_id, "renombrar_empresa", target_type="empresa", target_id=tenant_id,
        summary=f"Cambió el nombre de la dependencia a {name}.",
    )
    db.commit()
    return _tenant_response(tenant)


def _member_response(membership: Membership, **extra: str | None) -> NewMemberResponse:
    return NewMemberResponse(
        user_id=membership.user_id,
        email=membership.user.email,
        full_name=membership.user.full_name,
        role=membership.role,
        created_at=membership.created_at,
        **extra,
    )


def _require_assignable_role(actor: Membership, role: str) -> None:
    """El superusuario asigna cualquier rol; un administrador, solo inferiores."""
    if role not in ROLE_RANK:
        allowed = ", ".join(sorted(ROLE_RANK))
        raise HTTPException(status_code=422, detail=f"Rol no válido. Usa: {allowed}.")
    if actor.role != ROLE_OWNER and ROLE_RANK[role] >= ROLE_RANK[actor.role]:
        raise HTTPException(status_code=403, detail="No puedes asignar ese rol.")


def _require_manageable_member(
    db: Session, actor: Membership, tenant_id: str, user_id: str
) -> Membership:
    target = db.scalar(
        select(Membership).where(
            Membership.tenant_id == tenant_id, Membership.user_id == user_id
        )
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Ese usuario no está en la dependencia.")
    # Nadie se cambia a sí mismo: así siempre queda al menos un superusuario.
    if target.user_id == actor.user_id:
        raise HTTPException(status_code=409, detail="No puedes cambiar tu propio acceso.")
    if actor.role != ROLE_OWNER and ROLE_RANK.get(target.role, 0) >= ROLE_RANK[actor.role]:
        raise HTTPException(status_code=403, detail="No puedes gestionar a ese usuario.")
    return target


@app.get("/api/tenants/{tenant_id}/members", response_model=MemberListResponse)
def list_members(
    tenant_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> MemberListResponse:
    require_manage_access(db, user, tenant_id)
    memberships = db.scalars(
        select(Membership)
        .where(Membership.tenant_id == tenant_id)
        .order_by(Membership.created_at)
    ).all()
    return MemberListResponse(members=[_member_response(item) for item in memberships])


@app.post(
    "/api/tenants/{tenant_id}/members",
    response_model=NewMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_member(
    tenant_id: str,
    payload: AddMemberRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> NewMemberResponse:
    """Agrega a una persona. Si no tiene cuenta, la crea con contraseña temporal."""
    actor = require_manage_access(db, user, tenant_id)
    _require_assignable_role(actor, payload.role)

    email = validate_email(payload.email)
    invited = db.scalar(select(User).where(User.email == email))
    temporary = None
    if invited is None:
        temporary = secrets.token_urlsafe(9)
        invited = User(
            email=email, password_hash=hash_password(temporary), must_change_password=True
        )
        db.add(invited)
        db.flush()
    elif db.scalar(
        select(Membership).where(
            Membership.user_id == invited.id, Membership.tenant_id == tenant_id
        )
    ) is not None:
        raise HTTPException(status_code=409, detail="Ese usuario ya pertenece a la dependencia.")

    membership = Membership(user_id=invited.id, tenant_id=tenant_id, role=payload.role)
    db.add(membership)
    _audit(
        db, user, tenant_id, "invitar_miembro", target_type="usuario", target_id=invited.id,
        summary=f"Agregó a {email} como {ROLE_LABELS[payload.role]}.",
    )
    try:
        db.commit()
        db.refresh(membership)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ese usuario ya pertenece a la dependencia.") from exc
    return _member_response(membership, temporary_password=temporary)


@app.patch("/api/tenants/{tenant_id}/members/{user_id}", response_model=MemberResponse)
def update_member(
    tenant_id: str,
    user_id: str,
    payload: UpdateMemberRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> MemberResponse:
    actor = require_manage_access(db, user, tenant_id)
    target = _require_manageable_member(db, actor, tenant_id, user_id)
    _require_assignable_role(actor, payload.role)
    target.role = payload.role
    _audit(
        db, user, tenant_id, "cambiar_rol", target_type="usuario", target_id=user_id,
        summary=f"Cambió a {target.user.email} a {ROLE_LABELS[payload.role]}.",
    )
    db.commit()
    return _member_response(target)


@app.delete(
    "/api/tenants/{tenant_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_member(
    tenant_id: str,
    user_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> None:
    """Quita el acceso a la dependencia. La cuenta y el historial se conservan."""
    actor = require_manage_access(db, user, tenant_id)
    target = _require_manageable_member(db, actor, tenant_id, user_id)
    _audit(
        db, user, tenant_id, "quitar_miembro", target_type="usuario", target_id=user_id,
        summary=f"Quitó el acceso a {target.user.email}.",
    )
    db.delete(target)
    db.commit()


@app.post(
    "/api/tenants/{tenant_id}/members/{user_id}/password",
    response_model=TemporaryPasswordResponse,
)
def reset_member_password(
    tenant_id: str,
    user_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> TemporaryPasswordResponse:
    actor = require_manage_access(db, user, tenant_id)
    target = _require_manageable_member(db, actor, tenant_id, user_id)
    # Una cuenta usada en otras dependencias no se toca desde aquí.
    other = db.scalar(
        select(Membership).where(
            Membership.user_id == user_id, Membership.tenant_id != tenant_id
        )
    )
    if other is not None:
        raise HTTPException(
            status_code=409, detail="Esa cuenta pertenece a otras dependencias."
        )
    temporary = secrets.token_urlsafe(9)
    target.user.password_hash = hash_password(temporary)
    target.user.must_change_password = True
    revoke_sessions(db, user_id)
    _audit(
        db, user, tenant_id, "restablecer_contrasena", target_type="usuario", target_id=user_id,
        summary=f"Dio una contraseña temporal a {target.user.email}.",
    )
    db.commit()
    return TemporaryPasswordResponse(temporary_password=temporary)


@app.patch("/api/auth/profile", response_model=UserResponse)
def update_profile(
    payload: ProfileRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> UserResponse:
    """Cada persona edita solo sus propios datos."""
    account = db.get(User, user.id)
    account.full_name = " ".join(payload.full_name.split())
    db.commit()
    return _user_response(account)


@app.post("/api/auth/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: ChangePasswordRequest,
    authorization: str = Header(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> None:
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=403, detail="La contraseña actual no es correcta.")
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=422, detail="La nueva contraseña debe ser distinta.")
    account = db.get(User, user.id)
    account.password_hash = hash_password(payload.new_password)
    account.must_change_password = False
    revoke_sessions(db, user.id, keep_token=authorization[7:].strip())
    db.commit()


@app.post(
    "/api/tenants/{tenant_id}/spaces",
    response_model=SpaceResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_space(
    tenant_id: str,
    payload: SpaceCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SpaceResponse:
    require_write_access(db, user, tenant_id)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="El nombre del espacio no puede estar vacío.")

    space = KnowledgeSpace(tenant_id=tenant_id, name=name)
    db.add(space)
    try:
        db.flush()
        _audit(
            db, user, tenant_id, "crear_espacio", target_type="espacio",
            target_id=space.id, summary=f"Creó el espacio {name}."
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Ya existe un espacio con ese nombre en esta dependencia."
        ) from exc
    db.refresh(space)
    return SpaceResponse(
        id=space.id, tenant_id=space.tenant_id, name=space.name, created_at=space.created_at
    )


@app.get("/api/tenants/{tenant_id}/spaces", response_model=list[SpaceResponse])
def list_spaces(
    tenant_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> list[SpaceResponse]:
    require_read_access(db, user, tenant_id)
    spaces = db.scalars(
        select(KnowledgeSpace)
        .where(KnowledgeSpace.tenant_id == tenant_id)
        .order_by(KnowledgeSpace.created_at)
    ).all()
    return [
        SpaceResponse(id=space.id, tenant_id=space.tenant_id, name=space.name, created_at=space.created_at)
        for space in spaces
    ]


def _store_document(
    db: Session, tenant_id: str, space_id: str, filename: str, content: bytes
) -> Document:
    """Guarda un archivo como versión nueva; lanza DocumentError si no se puede."""
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise DocumentError(415, f"Formato no soportado. Usa: {allowed}.")
    if len(content) > MAX_UPLOAD_BYTES:
        limit_mb = MAX_UPLOAD_BYTES / 1_000_000
        raise DocumentError(413, f"El archivo supera el límite configurado de {limit_mb:g} MB.")

    result = _process_upload(filename, content)
    warnings = list(result.warnings)
    try:
        vectors = get_provider().embed([chunk.text for chunk in result.chunks])
    except EmbeddingError as exc:
        vectors = [None] * len(result.chunks)
        warnings.append(f"No se pudieron generar embeddings: {exc}")
    content_sha256 = hashlib.sha256(content).hexdigest()

    document = db.scalar(
        select(Document).where(
            Document.tenant_id == tenant_id,
            Document.space_id == space_id,
            Document.filename == filename,
            Document.deleted_at.is_(None),
        )
    )
    if document is not None and document.content_sha256 == content_sha256:
        raise VersionAlreadyExists(document)

    document_id = document.id if document is not None else str(uuid.uuid4())
    version_number = 1
    if document is not None:
        version_number = max(version.version_number for version in document.versions) + 1

    storage_key = save_original(
        tenant_id=tenant_id,
        space_id=space_id,
        document_id=document_id,
        version_number=version_number,
        extension=extension,
        content=content,
    )

    is_new_document = document is None
    if is_new_document:
        document = Document(
            id=document_id,
            tenant_id=tenant_id,
            space_id=space_id,
            metadata_json={"tipo_documento": extension.lstrip(".").upper()},
        )

    version = DocumentVersion(
        tenant_id=tenant_id,
        document_id=document_id,
        version_number=version_number,
        filename=filename,
        file_extension=extension,
        content_sha256=content_sha256,
        storage_key=storage_key,
        extraction_method=result.extraction_method,
        warning_messages=list(warnings),
    )
    chunks = []
    for position, chunk in enumerate(result.chunks):
        values = {
            "tenant_id": tenant_id,
            "document_id": document_id,
            "position": position,
            "text": chunk.text,
            "sources": list(chunk.sources),
        }
        # Si no hay vector, dejamos la columna en NULL de SQL (no en texto "null").
        if vectors[position] is not None:
            values["embedding"] = vectors[position]
        chunks.append(DocumentChunk(**values))
    version.chunks = chunks
    document.filename = filename
    document.file_extension = extension
    document.content_sha256 = content_sha256
    document.storage_key = storage_key
    document.extraction_method = result.extraction_method
    document.warning_messages = list(warnings)
    document.updated_at = utc_now()
    document.deleted_at = None

    if is_new_document:
        document.versions = [version]
        db.add(document)
    else:
        db.add(version)

    try:
        db.commit()
        db.refresh(document)
    except Exception:
        db.rollback()
        remove_original(storage_key)
        raise
    return document


@app.post(
    "/api/tenants/{tenant_id}/spaces/{space_id}/documents",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def save_document(
    tenant_id: str,
    space_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> DocumentResponse:
    _require_space(db, user, tenant_id, space_id, write=True)
    filename = Path(file.filename or "documento").name
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    try:
        document = _store_document(db, tenant_id, space_id, filename, content)
    except VersionAlreadyExists as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    version = document.current_version.version_number if document.current_version else 0
    _audit(
        db, user, tenant_id, "subir_documento", target_type="documento", target_id=document.id,
        summary=f"Guardó {filename} como versión {version}.",
    )
    db.commit()
    return _document_response(document)


@app.get(
    "/api/tenants/{tenant_id}/spaces/{space_id}/documents",
    response_model=DocumentListResponse,
)
def list_documents(
    tenant_id: str,
    space_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> DocumentListResponse:
    _require_space(db, user, tenant_id, space_id)
    documents = db.scalars(
        select(Document)
        .where(
            Document.tenant_id == tenant_id,
            Document.space_id == space_id,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.created_at.desc())
        # Carga todo en pocas consultas y sin los vectores, que la lista no usa.
        .options(
            selectinload(Document.versions)
            .selectinload(DocumentVersion.chunks)
            .defer(DocumentChunk.embedding)
        )
    ).all()
    return DocumentListResponse(documents=[_document_summary(document) for document in documents])


@app.get(
    "/api/tenants/{tenant_id}/spaces/{space_id}/documents/{document_id}",
    response_model=DocumentResponse,
)
def get_document(
    tenant_id: str,
    space_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> DocumentResponse:
    _require_space(db, user, tenant_id, space_id)
    return _document_response(_get_document(db, tenant_id, space_id, document_id))


@app.patch(
    "/api/tenants/{tenant_id}/spaces/{space_id}/documents/{document_id}",
    response_model=DocumentResponse,
)
def update_metadata(
    tenant_id: str,
    space_id: str,
    document_id: str,
    payload: MetadataUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> DocumentResponse:
    _require_space(db, user, tenant_id, space_id, write=True)
    document = _get_document(db, tenant_id, space_id, document_id)
    for key, value in payload.metadata.items():
        if not isinstance(value, VALID_METADATA_VALUES):
            raise HTTPException(status_code=422, detail="La metadata solo admite texto, números o banderas.")
    document.metadata_json = dict(payload.metadata)
    document.updated_at = utc_now()
    _audit(
        db, user, tenant_id, "cambiar_metadata", target_type="documento", target_id=document.id,
        summary=f"Cambió la metadata de {document.filename}.",
    )
    db.commit()
    db.refresh(document)
    return _document_response(document)


@app.delete(
    "/api/tenants/{tenant_id}/spaces/{space_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_document(
    tenant_id: str,
    space_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> None:
    _require_space(db, user, tenant_id, space_id, write=True)
    document = _get_document(db, tenant_id, space_id, document_id)
    document.deleted_at = utc_now()
    document.updated_at = document.deleted_at
    _audit(
        db, user, tenant_id, "ocultar_documento", target_type="documento", target_id=document.id,
        summary=f"Ocultó {document.filename}.",
    )
    db.commit()


@app.post(
    "/api/tenants/{tenant_id}/spaces/{space_id}/documents/{document_id}/restore",
    response_model=DocumentResponse,
)
def restore_document(
    tenant_id: str,
    space_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> DocumentResponse:
    _require_space(db, user, tenant_id, space_id, write=True)
    document = _get_document(db, tenant_id, space_id, document_id, include_deleted=True)
    if document.deleted_at is None:
        raise HTTPException(status_code=409, detail="El documento ya está activo.")
    document.deleted_at = None
    document.updated_at = utc_now()
    _audit(
        db, user, tenant_id, "restaurar_documento", target_type="documento", target_id=document.id,
        summary=f"Restauró {document.filename}.",
    )
    db.commit()
    db.refresh(document)
    return _document_response(document)


@app.get(
    "/api/tenants/{tenant_id}/spaces/{space_id}/documents/{document_id}/versions",
    response_model=VersionListResponse,
)
def list_versions(
    tenant_id: str,
    space_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> VersionListResponse:
    _require_space(db, user, tenant_id, space_id)
    document = _get_document(db, tenant_id, space_id, document_id)
    return VersionListResponse(
        versions=[
            VersionSummaryResponse(
                version_number=version.version_number,
                filename=version.filename,
                content_sha256=version.content_sha256,
                extraction_method=version.extraction_method,
                warning_messages=version.warning_messages,
                created_at=version.created_at,
            )
            for version in document.versions
        ]
    )


@app.get(
    "/api/tenants/{tenant_id}/spaces/{space_id}/documents/{document_id}/versions/{version_number}",
    response_model=VersionResponse,
)
def get_version(
    tenant_id: str,
    space_id: str,
    document_id: str,
    version_number: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> VersionResponse:
    _require_space(db, user, tenant_id, space_id)
    document = _get_document(db, tenant_id, space_id, document_id)
    version = next(
        (item for item in document.versions if item.version_number == version_number), None
    )
    if version is None:
        raise HTTPException(status_code=404, detail="No se encontró esa versión.")
    return VersionResponse(
        version_number=version.version_number,
        filename=version.filename,
        extraction_method=version.extraction_method,
        warning_messages=version.warning_messages,
        created_at=version.created_at,
        chunks=[
            StoredChunkResponse(position=chunk.position, text=chunk.text, sources=chunk.sources)
            for chunk in version.chunks
        ],
    )


@app.post("/api/tenants/{tenant_id}/search/reindex", response_model=ReindexResponse)
def reindex_embeddings(
    tenant_id: str,
    todo: bool = Query(default=False, description="Rehace también los vectores que ya existen."),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> ReindexResponse:
    require_owner_access(db, user, tenant_id)
    max_version = current_version_number()
    statement = (
        select(DocumentChunk)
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
            DocumentVersion.version_number == max_version,
        )
    )
    if not todo:
        statement = statement.where(DocumentChunk.embedding.is_(None))
    pending = db.scalars(statement).all()

    try:
        provider = get_provider()
        embedded = 0
        for start in range(0, len(pending), 64):
            batch = pending[start : start + 64]
            vectors = provider.embed([chunk.text for chunk in batch])
            for chunk, vector in zip(batch, vectors):
                chunk.embedding = vector
                embedded += 1
            db.commit()
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    _audit(
        db, user, tenant_id, "reindexar", summary=f"Regeneró {embedded} vectores de búsqueda."
    )
    db.commit()
    return ReindexResponse(embedded_chunks=embedded, provider=provider.name)


@app.post("/api/tenants/{tenant_id}/search", response_model=SearchResponse)
def search_documents(
    tenant_id: str,
    payload: SearchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SearchResponse:
    require_read_access(db, user, tenant_id)
    _require_optional_space(db, tenant_id, payload.space_id)

    try:
        provider = get_provider()
        query_vector = provider.embed_query(payload.query)
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    matches = find_relevant_chunks(
        db,
        tenant_id,
        payload.query,
        query_vector,
        payload.top_k,
        provider_name=provider.name,
        min_score=MIN_ANSWER_SCORE,
        space_id=payload.space_id,
        metadata_filters=payload.metadata_filters,
    )
    return SearchResponse(
        provider=provider.name,
        results=[
            SearchResult(
                document_id=document.id,
                document_filename=document.filename,
                version=version.version_number,
                position=chunk.position,
                text=chunk.text,
                sources=chunk.sources,
                score=round(score, 4),
                metadata=document.metadata_json or {},
            )
            for chunk, version, document, score in matches
        ],
    )


def _answer_question(
    db: Session,
    tenant_id: str,
    question: str,
    *,
    top_k: int = 5,
    space_id: str | None = None,
    metadata_filters: dict[str, str | int | float | bool] | None = None,
) -> AskResponse:
    """Busca evidencia y responde. El permiso ya lo comprobó quien llama."""
    try:
        provider = get_provider()
        query_vector = provider.embed_query(question)
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    matches = find_relevant_chunks(
        db,
        tenant_id,
        question,
        query_vector,
        top_k,
        provider_name=provider.name,
        min_score=MIN_ANSWER_SCORE,
        space_id=space_id,
        metadata_filters=metadata_filters,
        only_best=True,
    )

    sources: list[AnswerSourceResponse] = []
    chat_sources: list[ChatSource] = []
    context_lines: list[str] = []
    for number, (chunk, version, document, score) in enumerate(matches, start=1):
        rounded = round(score, 4)
        sources.append(
            AnswerSourceResponse(
                number=number,
                document_id=document.id,
                filename=version.filename,
                version=version.version_number,
                position=chunk.position,
                score=rounded,
                text=chunk.text,
                locations=list(chunk.sources),
            )
        )
        chat_sources.append(
            ChatSource(
                number=number,
                document_id=document.id,
                filename=version.filename,
                version=version.version_number,
                position=chunk.position,
                score=rounded,
                text=chunk.text,
            )
        )
        places = chunk.sources
        if len(places) > 3:
            places = [f"de {places[0]} a {places[-1]}"]
        context_lines.append(
            f"[{number}] {chunk.text}\n"
            f"    Fuente: {version.filename}, versión {version.version_number}, "
            f"{', '.join(places)}"
        )
    context = "\n\n".join(context_lines)

    if not sources:
        answer = NO_EVIDENCE_ANSWER
        provider_name = "ninguno"
    else:
        try:
            chat_provider = get_chat_provider()
            answer = chat_provider.answer(question, context, chat_sources)
        except ChatError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        provider_name = chat_provider.name

    return AskResponse(
        answer=answer,
        sources=sources,
        provider=provider_name,
        insufficient_evidence=not sources or answer.strip() == NO_EVIDENCE_ANSWER,
    )


@app.post("/api/tenants/{tenant_id}/ask", response_model=AskResponse)
def answer_question(
    tenant_id: str,
    payload: AskRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> AskResponse:
    """Responde usando solo los fragmentos recuperados y devuelve sus fuentes."""
    require_read_access(db, user, tenant_id)
    _require_optional_space(db, tenant_id, payload.space_id)
    _audit(
        db, user, tenant_id, "pregunta", summary=f"Preguntó: {payload.question[:200]}"
    )
    db.commit()
    return _answer_question(
        db,
        tenant_id,
        payload.question,
        top_k=payload.top_k,
        space_id=payload.space_id,
        metadata_filters=payload.metadata_filters,
    )


@app.post(
    "/api/tenants/{tenant_id}/agents", response_model=AgentResponse, status_code=status.HTTP_201_CREATED
)
def create_agent(
    tenant_id: str,
    payload: AgentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> AgentResponse:
    """Define una tarea con varias preguntas que se ejecutarán en orden."""
    require_write_access(db, user, tenant_id)
    _require_optional_space(db, tenant_id, payload.space_id)
    steps = _validate_steps(payload.steps)
    agent = Agent(
        tenant_id=tenant_id,
        name=payload.name.strip(),
        description=payload.description,
        steps_json=steps,
        space_id=payload.space_id,
        metadata_filters_json=payload.metadata_filters,
    )
    db.add(agent)
    try:
        db.flush()
        _audit(
            db, user, tenant_id, "crear_agente", target_type="agente", target_id=agent.id,
            summary=f"Creó el agente {agent.name} con {len(steps)} pasos.",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe un agente con ese nombre.") from exc
    db.refresh(agent)
    return _agent_response(agent)


@app.get("/api/tenants/{tenant_id}/agents", response_model=list[AgentResponse])
def list_agents(
    tenant_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> list[AgentResponse]:
    require_read_access(db, user, tenant_id)
    agents = db.scalars(
        select(Agent).where(Agent.tenant_id == tenant_id).order_by(Agent.created_at)
    ).all()
    return [_agent_response(agent) for agent in agents]


def _get_agent(db: Session, tenant_id: str, agent_id: str) -> Agent:
    agent = db.scalar(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == tenant_id)
    )
    if agent is None:
        raise HTTPException(status_code=404, detail="No se encontró el agente.")
    return agent


@app.post(
    "/api/tenants/{tenant_id}/agents/{agent_id}/run", response_model=AgentRunResponse
)
def run_agent(
    tenant_id: str,
    agent_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> AgentRunResponse:
    """Ejecuta los pasos del agente y guarda el informe con sus fuentes."""
    require_read_access(db, user, tenant_id)
    agent = _get_agent(db, tenant_id, agent_id)
    _require_optional_space(db, tenant_id, agent.space_id)

    started_at = utc_now()
    results: list[AgentStepResult] = []
    report_lines = [f"# {agent.name}", ""]
    failure: HTTPException | None = None

    for index, question in enumerate(agent.steps_json, start=1):
        try:
            answer = _answer_question(
                db,
                tenant_id,
                question,
                space_id=agent.space_id,
                metadata_filters=agent.metadata_filters_json or {},
            )
        except HTTPException as exc:
            failure = exc
            break
        results.append(
            AgentStepResult(
                question=question,
                answer=answer.answer,
                sources=answer.sources,
                insufficient_evidence=answer.insufficient_evidence,
            )
        )
        sources_text = ", ".join(
            f"{source.filename} v{source.version}, {', '.join(source.locations)} [{source.number}]"
                for source in answer.sources
        ) or "ninguna"
        report_lines.append(f"## {index}. {question}\n\n{answer.answer}\n\nFuentes: {sources_text}")

    if failure is not None:
        status_value = "error"
        error = str(failure.detail)
        report = f"El agente no pudo completarse: {error}"
    else:
        status_value = "ok"
        error = None
        report = "\n\n".join(report_lines)

    run = AgentRun(
        tenant_id=tenant_id,
        agent_id=agent_id,
        triggered_by=user.id,
        started_at=started_at,
        finished_at=utc_now(),
        status=status_value,
        report_text=report,
        steps_json=[step.model_dump(mode="json") for step in results],
        error=error,
    )
    db.add(run)
    _audit(
        db, user, tenant_id, "ejecutar_agente", target_type="agente", target_id=agent_id,
        summary=f"Ejecutó {agent.name}: {status_value} con {len(results)} pasos.",
    )
    db.commit()
    db.refresh(run)

    if failure is not None:
        raise failure
    return AgentRunResponse(
        run_id=run.id,
        agent_id=agent_id,
        report=run.report_text,
        steps=results,
        status=run.status,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


@app.get(
    "/api/tenants/{tenant_id}/agents/{agent_id}/runs", response_model=list[AgentRunSummary]
)
def list_agent_runs(
    tenant_id: str,
    agent_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> list[AgentRunSummary]:
    """Muestra el historial de ejecuciones: cuándo, quién y con qué resultado."""
    require_read_access(db, user, tenant_id)
    _get_agent(db, tenant_id, agent_id)
    runs = db.scalars(
        select(AgentRun)
        .where(AgentRun.tenant_id == tenant_id, AgentRun.agent_id == agent_id)
        .order_by(AgentRun.started_at.desc())
        .limit(20)
    ).all()
    return [
        AgentRunSummary(
            run_id=run.id,
            triggered_by=run.triggered_by,
            started_at=run.started_at,
            finished_at=run.finished_at,
            status=run.status,
            steps_count=len(run.steps_json),
            error=run.error,
        )
        for run in runs
    ]


@app.get("/api/tenants/{tenant_id}/audit", response_model=list[AuditEventResponse])
def list_audit_events(
    tenant_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> list[AuditEventResponse]:
    """Muestra la actividad reciente de la dependencia. Solo el superusuario."""
    require_owner_access(db, user, tenant_id)
    events = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == tenant_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
    ).all()
    return [
        AuditEventResponse(
            id=event.id,
            created_at=event.created_at,
            action=event.action,
            actor_email=event.actor_email,
            target_type=event.target_type,
            target_id=event.target_id,
            summary=event.summary,
        )
        for event in events
    ]


@app.post(
    "/api/tenants/{tenant_id}/spaces/{space_id}/sync", response_model=SyncSummaryResponse
)
def sync_space(
    tenant_id: str,
    space_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SyncSummaryResponse:
    """Sincroniza los archivos de la carpeta local configurada."""
    _require_space(db, user, tenant_id, space_id, write=True)
    if not SYNC_ROOT:
        raise HTTPException(
            status_code=503,
            detail="No hay carpeta de sincronización. Configura KORVIA_SYNC_ROOT.",
        )
    # Cada empresa solo puede leer su propia subcarpeta (nombrada con su id).
    folder = Path(SYNC_ROOT) / tenant_id
    try:
        files, oversized = collect_source_files(folder, MAX_UPLOAD_BYTES, SUPPORTED_EXTENSIONS)
    except SyncError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Crea la carpeta '{tenant_id}' dentro de la carpeta de sincronización "
                "y pon ahí los archivos."
            ),
        ) from exc

    started_at = utc_now()
    created = updated = unchanged = removed = 0
    errors = [f"{path}: el archivo supera el límite permitido." for path in oversized]
    # Un archivo demasiado grande sigue existiendo: no se oculta su versión vigente.
    seen: set[str] = set(oversized)
    records = {
        record.relative_path: record
        for record in db.scalars(
            select(SyncedFile).where(
                SyncedFile.tenant_id == tenant_id, SyncedFile.space_id == space_id
            )
        ).all()
    }

    for relative, content in files:
        seen.add(relative)
        content_hash = hashlib.sha256(content).hexdigest()
        record = records.get(relative)
        if record is not None and record.content_sha256 == content_hash and record.status == "synced":
            unchanged += 1
            continue
        try:
            document = _store_document(db, tenant_id, space_id, relative, content)
        except VersionAlreadyExists as exc:
            document = exc.document
        except DocumentError as exc:
            errors.append(f"{relative}: {exc.detail}")
            if record is not None:
                record.status = "error"
                record.last_error = exc.detail
                db.commit()
            continue

        if record is None:
            record = SyncedFile(
                tenant_id=tenant_id, space_id=space_id, relative_path=relative
            )
            db.add(record)
            created += 1
        else:
            updated += 1
        record.content_sha256 = content_hash
        record.document_id = document.id
        record.status = "synced"
        record.last_error = None
        record.last_synced_at = utc_now()
        db.commit()

    for relative, record in records.items():
        if relative in seen or record.status == "missing":
            continue
        document = db.get(Document, record.document_id) if record.document_id else None
        if (
            document is not None
            and document.tenant_id == tenant_id
            and document.space_id == space_id
            and document.deleted_at is None
        ):
            document.deleted_at = utc_now()
            document.updated_at = document.deleted_at
        record.status = "missing"
        db.commit()
        removed += 1

    summary = {
        "revisados": len(files),
        "creados": created,
        "actualizados": updated,
        "sin_cambios": unchanged,
        "eliminados": removed,
        "errores": errors,
    }
    _audit(
        db, user, tenant_id, "sincronizar", target_type="espacio", target_id=space_id,
        summary=(
            f"Revisó {len(files)} archivos: {created} creados, {updated} actualizados, "
            f"{removed} eliminados."
        ),
    )
    db.add(
        SyncRun(
            tenant_id=tenant_id,
            space_id=space_id,
            started_at=started_at,
            finished_at=utc_now(),
            summary_json=summary,
        )
    )
    db.commit()
    return SyncSummaryResponse(**summary)


@app.get("/api/tenants/{tenant_id}/spaces/{space_id}/sync", response_model=SyncStatusResponse)
def sync_status(
    tenant_id: str,
    space_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SyncStatusResponse:
    _require_space(db, user, tenant_id, space_id)
    run = db.scalar(
        select(SyncRun)
        .where(SyncRun.tenant_id == tenant_id, SyncRun.space_id == space_id)
        .order_by(SyncRun.started_at.desc())
    )
    records = db.scalars(
        select(SyncedFile)
        .where(SyncedFile.tenant_id == tenant_id, SyncedFile.space_id == space_id)
        .order_by(SyncedFile.relative_path)
    ).all()
    return SyncStatusResponse(
        last_sync_at=run.finished_at if run else None,
        last_summary=run.summary_json if run else {},
        files=[
            SyncedFileResponse(
                relative_path=record.relative_path,
                status=record.status,
                document_id=record.document_id,
                content_sha256=record.content_sha256,
                last_synced_at=record.last_synced_at,
                last_error=record.last_error,
            )
            for record in records
        ],
    )


@app.post("/api/documents/inspect", response_model=DocumentInspectionResponse)
def inspect_document(
    file: UploadFile = File(...), _: User = Depends(get_current_user)
) -> DocumentInspectionResponse:
    filename = file.filename or "documento"
    extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise HTTPException(status_code=415, detail=f"Formato no soportado. Usa: {allowed}.")

    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        limit_mb = MAX_UPLOAD_BYTES / 1_000_000
        raise HTTPException(
            status_code=413,
            detail=f"El archivo supera el límite configurado de {limit_mb:g} MB.",
        )

    try:
        result = _process_upload(filename, content)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return DocumentInspectionResponse(
        filename=filename,
        extraction_method=result.extraction_method,
        block_count=len(result.blocks),
        chunks=[
            ChunkResponse(index=index, text=chunk.text, sources=list(chunk.sources))
            for index, chunk in enumerate(result.chunks)
        ],
        warnings=list(result.warnings),
    )
