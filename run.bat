@echo off
REM Starts the Archivist service on port 29407 (syncs .venv with uv on each run).
REM LABEL: Archivist Service
REM DESCRIPTION: Search-only RAG tool (collections, chunking, embeddings, hybrid search).
cd /d "%~dp0"
if /i "%~1"=="run" goto run
if /i "%~1"=="docker" goto run_docker
if /i "%~1"=="gpu" goto run_gpu
if /i "%~1"=="reset" goto reset
if /i "%~1"=="release" goto release

:menu
echo.
echo Archivist
echo.
echo   1  Run here ^(local^)
echo   2  Run in Docker
echo   3  Run in Docker ^(GPU^)
echo   4  Reset the admin password
echo   5  Publish a release
echo   Q  Quit
echo.
choice /c 12345Q /n /m "What do you want to do? "
if errorlevel 6 exit /b 0
if errorlevel 5 goto release
if errorlevel 4 goto reset
if errorlevel 3 goto run_gpu
if errorlevel 2 goto run_docker
goto run

:run
echo Running Archivist locally...
uv sync --extra service --extra builtin
if errorlevel 1 (
    echo uv sync failed. Install uv: winget install astral-sh.uv
    pause
    exit /b 1
)
call .venv\Scripts\activate.bat

python -m scuti_archivist.service
pause
exit /b 0

:run_docker
echo Running Archivist in Docker...
docker compose up -d --build
pause
exit /b 0

:run_gpu
echo Running Archivist in Docker (GPU)...
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
pause
exit /b 0

:reset
echo   1  The local service ^(.data^)
echo   2  The Docker service
choice /c 12 /n /m "Which one? "
if errorlevel 2 (
    docker compose exec archivist python -m scuti_archivist.service.reset_password
) else (
    uv run --no-sync python -m scuti_archivist.service.reset_password
)
pause
exit /b 0

rem ---- Release: the dry run builds both parts (wheel and service ZIP) and pushes nothing.
:release
python tools\publish_live.py --release --dry-run || (pause & exit /b 1)
choice /m "Publish this release to GitHub"
if errorlevel 2 exit /b 0
python tools\publish_live.py --release
echo Releases: https://github.com/ScutiToolServices/Archivist/releases
pause
exit /b 0
