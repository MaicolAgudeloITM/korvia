"""Mide qué tan bien responde KORVIA con los documentos de ejemplo.

Uso, desde la carpeta del proyecto:  .\\.venv\\Scripts\\python.exe ejemplos\\evaluar.py

Usa una base de datos temporal: no toca tu cuenta ni tus documentos.
Si configuras un proveedor de IA (variables KORVIA_*), mide ese proveedor.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
work = Path(tempfile.mkdtemp(prefix="korvia-evaluar-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(work / 'evaluar.db').as_posix()}"
os.environ["KORVIA_STORAGE_DIR"] = str(work / "archivos")
sys.path.insert(0, str(HERE.parent / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from fastapi.testclient import TestClient  # noqa: E402

from korvia.main import app  # noqa: E402

# (pregunta, archivo correcto, dato que debe aparecer)
SAME_WORDS = [
    ("¿Cada cuánto se cambia el filtro de aire?", "manual_compresor.md", "2000 horas"),
    ("¿Cuál es la presión máxima de trabajo?", "manual_compresor.md", "8 bar"),
    ("¿Cuántos días de vacaciones tiene un trabajador?", "politicas_personal.docx", "15 días"),
    ("¿Cuál es el punto de encuentro en una evacuación?", "procedimiento_seguridad.md", "parqueadero norte"),
    ("¿Quién aprueba una compra de más de 10 millones?", "compras.xlsx", "Gerente general"),
    ("¿Cuántas existencias hay de rodamiento?", "repuestos.csv", "RD-6205 | 0"),
    ("¿Quién reemplazó la banda de transmisión?", "historial_mantenimiento.txt", "Andrés Ruiz"),
    ("¿Cuál es la extensión de la brigada de emergencia?", "procedimiento_seguridad.md", "123"),
    ("¿Qué revisar si el compresor no arranca?", "manual_compresor.md", "parada de emergencia"),
    ("¿Cuál es el horario administrativo?", "politicas_personal.docx", "7:30"),
]
OTHER_WORDS = [
    ("¿Dónde nos reunimos si hay un incendio?", "procedimiento_seguridad.md", "parqueadero norte"),
    ("¿Con cuánta antelación pido mi descanso anual?", "politicas_personal.docx", "30 días"),
    ("La máquina suena muy duro, ¿qué hago?", "manual_compresor.md", "rodamientos"),
    ("¿Qué me tengo que poner para entrar a la fábrica?", "procedimiento_seguridad.md", "casco"),
    ("Estoy enfermo, ¿a quién le llevo la excusa del doctor?", "politicas_personal.docx", "Talento Humano"),
]
NOT_THERE = [
    "¿Cuál es el salario de un técnico?",
    "¿Cuál es la clave del wifi?",
    "¿Cuánto cuesta un compresor nuevo?",
    "¿Quién ganó el último partido de fútbol?",
    "¿Qué dice la política de teletrabajo?",
]


def main() -> None:
    with TestClient(app) as client:
        account = client.post("/api/auth/register", json={
            "email": "evaluacion@ejemplo.com", "password": "clave-evaluar-123",
            "company_name": "Evaluación",
        }).json()
        client.headers["Authorization"] = f"Bearer {account['token']}"
        tenant = f"/api/tenants/{account['tenant']['id']}"
        space = client.post(f"{tenant}/spaces", json={"name": "General"}).json()
        for path in sorted((HERE / "documentos").iterdir()):
            response = client.post(
                f"{tenant}/spaces/{space['id']}/documents",
                files={"file": (path.name, path.read_bytes())},
            )
            response.raise_for_status()

        def ask(question: str) -> dict:
            response = client.post(f"{tenant}/ask", json={"question": question})
            response.raise_for_status()
            return response.json()

        totals = []
        for title, cases in (("Con las mismas palabras", SAME_WORDS), ("Con otras palabras", OTHER_WORDS)):
            print(f"\n{title}")
            found = first = 0
            for question, filename, expected in cases:
                answer = ask(question)
                has_data = not answer["insufficient_evidence"] and expected.lower() in answer["answer"].lower()
                is_first = has_data and answer["sources"][0]["filename"] == filename
                found += has_data
                first += is_first
                mark = "BIEN " if is_first else "MEDIO" if has_data else "MAL  "
                print(f"  {mark} {question}")
            totals.append(f"{title}: dato encontrado {found}/{len(cases)}, de primero {first}/{len(cases)}")

        print("\nCosas que no están en los documentos (debe decir que no sabe)")
        refused = 0
        for question in NOT_THERE:
            ok = ask(question)["insufficient_evidence"]
            refused += ok
            print(f"  {'BIEN ' if ok else 'MAL  '} {question}")
        totals.append(f"Admitió que no sabe: {refused}/{len(NOT_THERE)}")

    print("\nResumen")
    for line in totals:
        print(f"  {line}")
    print("  (BIEN = el documento correcto sale primero; MEDIO = sale, pero no primero.)")


if __name__ == "__main__":
    main()
