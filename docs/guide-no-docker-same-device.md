# Archivist: without Docker, on Windows

One process on `127.0.0.1:29407`.

## Requirements

- uv (`winget install astral-sh.uv`) and Python 3.12 or newer.

## Start

Double-click `run.bat` and choose **Run here** (or `run.bat run`). By hand:

```bash
uv sync --extra service --extra builtin
uv run python -m scuti_archivist.service
```

The service reads environment variables, not `.env`: set `SERVICE_PORT` or `SERVICE_DATA_DIR` in the terminal to change the port or the data folder (default `.data`).

## Check

```bash
curl http://127.0.0.1:29407/health
```

Then open `http://127.0.0.1:29407`, enter the setup code printed in the terminal and download the models.

## Stop

Ctrl+C. Do not run this and the Docker stack together: both use port 29407. Forgotten password: `run.bat reset`.

## Tests

```bash
uv run python -m pytest tests -q
```
