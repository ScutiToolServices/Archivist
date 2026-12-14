# Archivist: Docker on this PC

## Requirements

- Docker with Compose v2.
- Disk space: the image with built-in models is about 13 GB, before the weights (about 2.4 GB).

## Settings

`.env` is optional and sits next to `docker-compose.yml` (see `.env.example`).

| Variable | Default | Effect |
|---|---|---|
| `SERVICE_PORT` | `29407` | Published port. |
| `SERVICE_BIND` | `0.0.0.0` | Address the port is published on. A loopback address hides Archivist from ServiceHub. |
| `BUILTIN` | `1` | `0` builds without the built-in models; each job then needs a server or must be off. |

Everything else is set on the admin page. See [guide-web-ui.md](guide-web-ui.md).

## Start

```bash
docker compose up -d --build
docker compose logs archivist
```

With an NVIDIA GPU, use this instead of the first command:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

Open `http://localhost:29407`, enter the setup code from the log and choose an admin password. Download the models (or point each job at a server), then make an access token.

## Updating

`docker compose up -d --build`, with the GPU file too if you started with it. Documents, settings, tokens, the key file and models are in the `archivist_data` volume. Back it up as one unit. `docker compose down -v` deletes it.

## Inside another Compose project

Build the latest release straight from GitHub:

```yaml
build: https://github.com/ScutiToolServices/Archivist.git#release
```

A container that shares the token file can share a token through `ARCHIVIST_INTERNAL_TOKEN_FILE`: Archivist writes a random token there on first start and accepts it like any other. It is not listed on the admin page and cannot name users.

## Problems

| Symptom | What to do |
|---|---|
| "weights are missing" | Press Download for that job on the admin page. |
| Images are rejected, or a scanned PDF has no text | Turn OCR on. |
| Forgotten admin password | `docker compose exec archivist python -m scuti_archivist.service.reset_password` |
