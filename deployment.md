# Deployment

## Docker

From a clone of the repo, on the `release` branch for the latest release:

```bash
git clone -b release https://github.com/ScutiToolServices/Archivist.git
cd Archivist
docker network create citadel_core
docker compose up -d --build
docker compose logs archivist
```

Skip the network line if it already exists. Open `http://<host>:29407`, enter the setup code from the log and choose an admin password.

With an NVIDIA GPU:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

The image with built-in models is about 13 GB (torch and PaddlePaddle), before the downloaded weights. With `BUILTIN=0` it holds no models, and each job needs a server or must be off.

## Settings before start

`.env` is optional. See `.env.example`.

| Name | Default | Meaning |
|---|---|---|
| `SERVICE_PORT` | `29407` | Host port |
| `SERVICE_BIND` | `0.0.0.0` | Address the port is published on. A loopback address hides Archivist from ServiceHub |
| `BUILTIN` | `1` | `0` builds without the built-in models |

Everything else is set on the [admin page](docs/guide-web-ui.md).

## Update

```bash
git pull
docker compose up -d --build
```

## Inside another Compose project

Build the latest release straight from GitHub:

```yaml
build: https://github.com/ScutiToolServices/Archivist.git#release
```

A container on the same network can share a token through `ARCHIVIST_INTERNAL_TOKEN_FILE`: Archivist writes a random token there on first start and accepts it like any other. It is not listed on the admin page and cannot name users.

## Data

Documents, settings, tokens, the key file and downloaded models are in the `archivist_data` volume. Back it up as one unit. `docker compose down -v` deletes it.
