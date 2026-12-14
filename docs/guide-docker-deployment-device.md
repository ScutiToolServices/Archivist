# Archivist: Docker on another machine

Archivist has no Deploy option in `run.bat`: the machine builds from the `release` branch itself.

## Requirements on the machine

- Docker with Compose v2 and git.
- An NVIDIA GPU if you start it with `docker-compose.gpu.yml`.

## First-time setup

```bash
git clone -b release https://github.com/ScutiToolServices/Archivist.git
cd Archivist
docker compose up -d --build
docker compose logs archivist
```

Open `http://<host>:29407`, enter the setup code from the log and choose an admin password. The variables are listed under [Settings](guide-docker-same-device.md#settings).

## Updating

```bash
git pull
docker compose up -d --build
```

## Releasing

On your PC, run `run.bat` and choose **Publish a release** (or `run.bat release`). It does a dry run, asks, then publishes the version in `VERSION`. The `release` branch moves only then.

## Problems

See [Problems](guide-docker-same-device.md#problems) in the Docker-on-this-PC guide.
