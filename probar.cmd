@echo off
rem Enciende Korvia con los datos inventados de data\prueba. Cerrar la ventana lo apaga.
set "DATABASE_URL=sqlite:///%~dp0data\prueba\korvia.db"
set "DATABASE_URL=%DATABASE_URL:\=/%"
set "KORVIA_STORAGE_DIR=%~dp0data\prueba\uploads"
if exist "%~dp0data\modelos" set "KORVIA_EMBEDDING_PROVIDER=local-model"
cd /d "%~dp0backend"
echo Abre http://127.0.0.1:8000 en el navegador.
"%~dp0.venv\Scripts\python.exe" -m uvicorn korvia.main:app --host 127.0.0.1 --port 8000
pause
