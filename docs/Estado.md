# Korvia — estado del proyecto

Actualizado: 2026-12-12. Es la memoria para continuar: léela al empezar y actualízala al terminar. La visión está en [Contexto.md](Contexto.md).

## Cómo responder
Español sencillo, corto y sin jerga. Reglas en `AGENTS.md`.

## Decisiones
- Korvia es un producto independiente con marca propia ([marca.md](marca.md)). El ITM es el primer piloto, empezando por Sistemas.
- Los documentos aprobados se citan con su texto exacto.
- Sin autorización no se usa IA externa.
- En pantalla se dice "dependencia"; en el código, `tenant` y `company_name`.
- Si algo no existe, se dice. Sin integraciones ficticias.
- Roles: Superusuario (`owner`), Administrador (`admin`), Editor (`editor`) y Miembro (`member`).
- La actividad la ve solo el superusuario de cada dependencia.

## Hecho en la última sesión
- Cita literal con archivo, versión y ubicación.
- Búsqueda local sin palabras comunes: si no hay nada relacionado, lo dice.
- Interfaz nueva, para celular, tableta y computador.
- Modo día y noche (la primera vez usa el del equipo).
- "Mi cuenta": nombre y contraseña.
- Selector de dependencia propio, con el rol en cada una.
- Barra lateral que se puede contraer, con menú de usuario.
- Guía rápida para quien entra por primera vez.
- Pantalla de usuarios y roles, con contraseña temporal.
- Logo nuevo de una sola palabra.
- Título y ejemplo de la pantalla de entrada más claros (2026-12-13; pasan las 6 pruebas de la web, falta verlo en el navegador).
- Crear cuenta es una vista aparte, con botón para volver. Pide nombre, correo y contraseña dos veces.
- La dependencia nace como "Mi dependencia"; el superusuario le pone nombre en la guía rápida (`PATCH /api/tenants/{id}`). Pasan las 110 pruebas; falta verlo en el navegador.
- Antes de publicar: falta aviso de tratamiento de datos personales (Ley 1581) con su texto aprobado.

**Pruebas:** 109 pasan. En el navegador se probó: crear un editor, entrar con la temporal, cambiarla y quitar el acceso.

**Sin probar:** con Docker y PostgreSQL (incluida la migración nueva).

**Git:** repositorio público https://github.com/MaicolAgudeloITM/korvia, rama `main`. Usuario local: `kemtch`. Estos cambios **no tienen commit** (el último es `5d9e4c9`), así que todavía no llegan a otro computador.

No se suben claves ni datos: `.env`, `.venv`, bases de datos y `data/*` están ignorados.

## Arrancar
Ver [README](../README.md). Sin Docker se usa SQLite en `backend/data/korvia.db`.

Datos de prueba inventados: `data/prueba/` (la cuenta está en `cuenta_prueba.txt`). Para usarlos sin Docker, antes de arrancar:

```powershell
$env:DATABASE_URL = "sqlite:///D:/Korvia/data/prueba/korvia.db"
$env:KORVIA_STORAGE_DIR = "D:/Korvia/data/prueba/uploads"
```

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

Pruebas en `backend/tests/`. Versión de la API: `0.9.0`. Última migración: `f3b9d1a6c204`.

## Bueno saber
- Búsqueda local (`local-hash`): compara palabras. `find_relevant_chunks` exige al menos una con significado en común.
- Los vectores dependen del modo de búsqueda: al cambiarlo, correr `search/reindex`.
- El tema, el menú contraído y "guía ya vista" se guardan en cada navegador.
- Proveedores externos: cualquiera compatible con `/embeddings` o `/chat/completions`.
- Sin Docker, el OCR necesita Tesseract.
- Si una base de Docker es anterior al commit `f7ccc32`, recrearla (`docker compose down -v` la borra).

## Prueba con Sistemas (2026-12-13)
Solo datos inventados: 4 guías en `data/prueba/sistemas/`, cargadas en el área "Sistemas" de la cuenta de prueba. De 15 preguntas, 12 citaron el archivo correcto. Fallaron:
- "Se me dañó el computador, ¿a quién aviso?": dijo que no está (usa otras palabras).
- "Necesito una aplicación nueva en mi equipo": citó internet en vez de programas.
- "¿Cuántos días de vacaciones tengo?": no está en los documentos, pero citó la mesa de ayuda.

Además, en documentos cortos la cita mostraba el archivo entero.

**Arreglado el mismo día** (búsqueda local):
- Cita solo la sección que responde (se reconoce por sus títulos).
- Al responder, descarta lo que apenas se relaciona; "días" o "necesito" ya no cuentan como tema.
- Lista corta de sinónimos de soporte en `embeddings.py` (`SYNONYMS`).

Las 15 preguntas pasan (se usaron para ajustar, así que no miden bien). De 7 nuevas pasan 4: fallan "El portátil no prende" (cita internet) y, con el archivo correcto pero la sección equivocada, "Se acabó la tinta" y "¿A qué hora cierran soporte?". 111 pruebas pasan.

**Después:** se corrigieron esas tres (más sinónimos; en cada documento pesan más las palabras específicas). De otras 5 nuevas solo 1 mostró la parte correcta: fallan "No me abre el correo", "¿Cómo instalo Office?" (dice que no está), "La red está caída" y "¿Atienden los sábados?" (sección equivocada). No seguir ajustando caso por caso: el paso siguiente es buscar por significado con un modelo local (requiere descargarlo, con permiso).

**Modelo local integrado** (2026-12-13, autorizado): `KORVIA_EMBEDDING_PROVIDER=local-model` usa `intfloat/multilingual-e5-small` con `fastembed` (`requirements-modelo.txt`), en `data/modelos` (no va a Git). No descarga nada al funcionar. `probar.cmd` lo activa si existe esa carpeta. Combina significado y palabras (`rank_sections` en `search.py`).

Medido en la aplicación (sección correcta): preguntas ya usadas 19/24 con palabras y 21/24 con modelo; nuevas 2/12 y 6/12. Preguntas ajenas rechazadas: 6/7 con palabras, 5/7 con modelo. Son preguntas inventadas y el ajuste usó parte de ellas: falta medir con preguntas reales. 112 pruebas pasan.

Al cambiar de modo hay que correr `search/reindex` (ahora rehace todos los vectores). En `data/modelos` quedó también MiniLM (unos 270 MB), sin uso.

El usuario prueba por su cuenta antes de mostrarlo: `probar.cmd` enciende Korvia y [pruebas.md](pruebas.md) es la guía. Guion de la demostración (más adelante): [demo.md](demo.md).

**Para conectar Claude (después):** requiere una clave de API puesta por el usuario en su equipo; la suscripción de claude.ai no sirve directamente. Falta que `chat.py` no envíe `temperature` a Claude (o usar su SDK), limitar el largo de la respuesta y enviar pocos fragmentos. Modelo sugerido por costo: `claude-haiku-5-5`. Solo con datos inventados.

Ojo: con `local-model`, `probar.cmd` no reindexa solo; los documentos de prueba ya quedaron reindexados.

## Camino al ITM
1. Probar con datos inventados (en curso).
2. Demostración a Sistemas.
3. Autorización por escrito: documentos, responsable, lugar de instalación, datos personales (Ley 1581) e IA externa.
4. Prepararlo para varias personas (seguridad, respaldos, PostgreSQL, muchos documentos).
5. Instalar en un equipo del ITM.
6. Piloto pequeño y medir.
7. Decidir si se amplía.

## Git: dos líneas de trabajo sin unir (2026-12-13)
- `origin/main` tiene 2 commits del 7 de diciembre (`2651e95`, `bac1ab9`): otro rediseño de la interfaz, correcciones, migración nueva, `ejemplos/` y más pruebas.
- Lo hecho en este computador se subió a la rama `cambios-2026-12-13`.
- Falta unirlas: chocan en interfaz, búsqueda y API. Revisar también el orden de las migraciones. No forzar `main`.

## Pendiente
1. Guardar en Git.
2. Acordar con el ITM qué información se puede cargar.
3. Probar con muchos documentos.
4. Entender sinónimos (requiere IA autorizada o un modelo local).
5. Abrir el original, copiar la cita y ficha del documento (propuesto, sin aprobar).
6. Sincronización automática y conectores (SharePoint, bases de datos).
7. Seguridad antes de publicar: HTTPS, recuperar contraseña por correo, registro controlado, permisos por documento, límite de intentos persistente.
8. Revisar si el nombre "Korvia" se puede registrar.
