# Korvia

Tus documentos, con su fuente.

Sube documentos, haz preguntas y recibe el texto exacto con su archivo y ubicación. Para entender el producto, lee [docs/Contexto.md](docs/Contexto.md).

**Aviso:** es un prototipo para tu computador. No lo expongas a Internet ni subas información confidencial.

## Encenderlo

Con Docker Desktop abierto:

```bash
docker compose up --build
```

Sin Docker, desde la carpeta del proyecto en PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements-dev.txt
cd backend
python -m uvicorn korvia.main:app
```

Luego abre **http://127.0.0.1:8000**.

## Buscar por significado (opcional, sin IA externa)

Un modelo instalado en tu computador (E5 pequeño, licencia MIT, unos 490 MB). Se descarga una sola vez:

```powershell
pip install -r requirements-modelo.txt
cd backend
python -m korvia.embeddings
$env:KORVIA_EMBEDDING_PROVIDER = "local-model"
python -m uvicorn korvia.main:app
```

Al cambiar de modo, rehaz la búsqueda desde `/docs` (`search/reindex?todo=true`). Todavía no está incluido en Docker.

## Primeros pasos

1. Crea una cuenta con correo, contraseña y el nombre de tu equipo.
2. Sigue la guía rápida. Puedes repetirla desde tu nombre, abajo a la izquierda.
3. En **Documentos**, crea un área y sube un archivo.
4. En **Preguntar**, escribe tu duda.
5. En **Agentes**, agrupa preguntas que repites.

## Archivos que lee

- PDF, Word, Excel, PowerPoint y LibreOffice.
- Texto y datos: `.txt`, `.md`, `.csv`, `.json`, `.xml`, `.html` y otros.
- Imágenes y escaneos (necesita Tesseract; Docker ya lo trae).

Si subes un archivo con el mismo nombre, queda como versión nueva.

## Probar y evaluar

`python ejemplos/evaluar.py` mide cuántas preguntas acierta con los documentos inventados de `ejemplos/documentos`.

## Quién puede hacer qué

| Rol | Puede |
|---|---|
| Superusuario | Todo |
| Administrador | Gestionar editores y miembros, documentos y agentes |
| Editor | Subir documentos, crear áreas y agentes |
| Miembro | Preguntar, buscar y ejecutar agentes |

En **Usuarios** se agregan personas. Si el correo es nuevo, Korvia muestra una contraseña temporal una sola vez; la persona la cambia al entrar.

Solo el superusuario ve **Actividad**. Cada persona cambia su nombre y contraseña en **Mi cuenta**.

Cada dependencia sincroniza solo su carpeta, `data/entrada/{tenant_id}`. Sincronizar y reindexar solo se hacen desde **http://127.0.0.1:8000/docs**.

## Opciones

Van en un archivo `.env` junto a `compose.yaml`. No se sube a Git.

| Variable | Para qué |
|---|---|
| `KORVIA_EMBEDDING_PROVIDER=openai` + `KORVIA_OPENAI_API_KEY` | Buscar por significado |
| `KORVIA_CHAT_PROVIDER=openai` + `KORVIA_CHAT_API_KEY` | Respuestas redactadas por IA |
| `KORVIA_MAX_UPLOAD_BYTES` | Tamaño máximo por archivo (25 MB) |

Las dos primeras envían información a un servicio externo: pide autorización antes.

## Después de actualizar

Si ya tenías documentos, rehaz la búsqueda con `POST /api/tenants/{tenant_id}/search/reindex?todo=true` (solo el dueño). Haz lo mismo si cambias de proveedor de embeddings.

## Pruebas

```bash
python -m pytest -q
```
