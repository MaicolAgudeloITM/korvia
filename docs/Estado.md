# Korvia — estado del proyecto

Actualizado: 2026-12-13. Es la memoria para continuar: léela al empezar y actualízala al terminar. La visión está en [Contexto.md](Contexto.md).

## Cómo responder
Español sencillo, corto y sin jerga. Reglas en `AGENTS.md`.

## Decisiones
- Korvia es un producto independiente con marca propia ([marca.md](marca.md)). El ITM es el primer piloto, solo Sistemas por ahora.
- El usuario prueba por su cuenta, con datos inventados, antes de mostrarlo a su dependencia.
- Los documentos aprobados se citan con su texto exacto.
- Sin autorización no se usa IA externa.
- En pantalla se dice "dependencia"; en el código, `tenant` y `company_name`.
- Si algo no existe, se dice. Sin integraciones ficticias.
- Roles: Superusuario (`owner`), Administrador (`admin`), Editor (`editor`) y Miembro (`member`).
- La actividad la ve solo el superusuario de cada dependencia.

## Lo que hay
- Usuarios y roles, "Mi cuenta", guía rápida (ahí se nombra la dependencia) y registro en vista aparte.
- Interfaz para celular, tableta y computador, con modo día y noche.
- Documentos PDF, Office, OpenDocument, texto, datos e imágenes, con versiones.
- Búsqueda por palabras (`local-hash`): cita solo la sección que responde; sinónimos de soporte en `SYNONYMS`.
- Búsqueda por significado (`local-model`): `intfloat/multilingual-e5-small` con `fastembed` (`requirements-modelo.txt`), en `data/modelos`. No envía nada afuera. `probar.cmd` la activa si existe esa carpeta.
- Cada dependencia sincroniza solo `data/entrada/{tenant_id}`.

## Unión con el trabajo del 7 de diciembre (2026-12-13)
- Se trajeron de `main`: correcciones de versiones, sincronización, RTF y registro; `reindex?todo=true`; `ejemplos/` y sus pruebas.
- Se conservó la interfaz de este computador. **No** quedaron del otro rediseño: subir varios archivos a la vez, deshacer al ocultar, resaltar palabras en las citas ni "Preguntas de ejemplo". Siguen en el historial (`bac1ab9`).
- La migración `c9d4e7a1b830` une las dos ramas de la base de datos.

## Pruebas
`python -m pytest -q`: 121 pasan.

`python ejemplos/evaluar.py` (datos inventados):
- Palabras: mismas palabras 9/10 de primero; sinónimos 0/5; admite no saber 2/5.
- Modelo local (con `KORVIA_EMBEDDING_PROVIDER=local-model`): 10/10; 4/5; 2/5.

Con las 4 guías de `data/prueba/sistemas/` (sección correcta): preguntas ya usadas 19/24 con palabras y 21/24 con modelo; nuevas 2/12 y 6/12.

**Falta:** que diga "no está" más a menudo y medir con preguntas reales.

**Sin probar:** Docker, PostgreSQL y OCR. La interfaz unida no se ha visto en el navegador.

## Arrancar
`probar.cmd` (datos de prueba; la cuenta está en `data/prueba/cuenta_prueba.txt`). Otras formas en el [README](../README.md). Sin Docker se usa SQLite en `backend/data/korvia.db`.

Al cambiar de modo de búsqueda hay que correr `search/reindex?todo=true`.

## Archivos principales (`backend/korvia`)
| Archivo | Hace |
|---|---|
| `main.py` | Rutas de la API |
| `models.py`, `database.py` | Base de datos, roles y migraciones |
| `auth.py` | Cuentas, sesiones y permisos |
| `document_processing.py`, `file_storage.py` | Leer y guardar archivos |
| `embeddings.py`, `search.py` | Búsqueda |
| `chat.py` | Armar respuestas |
| `sync.py` | Sincronizar la carpeta local |
| `web/` | Interfaz (HTML, CSS y JS puros); `tour.js` es la guía |

Pruebas en `backend/tests/`. Versión de la API: `0.10.0`.

## Git
Repositorio público https://github.com/MaicolAgudeloITM/korvia, rama `main`. No se suben claves ni datos: `.env`, `.venv`, bases de datos y `data/*` están ignorados.

## Camino al ITM
1. Probar con datos inventados (en curso; guía en [pruebas.md](pruebas.md)).
2. Demostración a la dependencia ([demo.md](demo.md)).
3. Autorización por escrito: documentos, responsable, lugar de instalación, datos personales (Ley 1581) e IA externa.
4. Prepararlo para varias personas (seguridad, respaldos, PostgreSQL, muchos documentos).
5. Instalar en un equipo del ITM.
6. Piloto pequeño y medir.
7. Decidir si se amplía.

## Pendiente
1. Guardar más preguntas reales y mejorar la búsqueda con ellas.
2. Conectar Claude (opcional): requiere clave de API puesta por el usuario; la suscripción de claude.ai no sirve directamente. `chat.py` no debe enviar `temperature` a Claude. Modelo por costo: `claude-haiku-5-5`.
3. Sincronización automática y conectores (SharePoint, bases de datos).
4. Seguridad antes de publicar: HTTPS, recuperar contraseña por correo, registro controlado, permisos por documento, límite de intentos persistente, aviso de datos personales.
5. Incluir el modelo local en Docker.
6. Revisar si el nombre "Korvia" se puede registrar.
