# Economical Docker deployment

The default is **one application container**, serving React, FastAPI, the role-scoped assistants and speech APIs. It can use an existing Neon database or a persistent local SQLite volume. Continuous chat does not require an always-running LiveKit worker, Evolution, Redis or another database container. The optional HTTPS profile adds one Caddy container.

The `web` Docker build target installs Chromium for PDFs and browser checks, without Firefox, WebKit or the LiveKit worker dependency set. The default `runtime` target still includes the worker for the existing deployment. Build on a development machine or CI, then run the tested image on the small cloud host; do not size the host for a simultaneous frontend build.

## Start locally

From the repository root:

```sh
docker compose -f deploy/economy/compose.yaml up -d --build --wait app
```

Open **http://localhost:8751**. This uses its own Compose project and data volume, so it can run beside the existing port-8741 development stack. With no configuration, it uses local fallback answers and browser speech where supported. Actual multilingual provider speech and generative answers require a provider key.

Copy `app.env.example` to `app.env` in this directory and configure the desired provider, database and existing admin authentication. The private file is ignored by Git and Docker build context. Then run:

```sh
docker compose -f deploy/economy/compose.yaml up -d --force-recreate --wait app
```

Do not print `docker compose config` with a populated private env file; `config --quiet` validates without showing its contents. Never supply credentials as Docker build arguments. No migrations from the existing Neon database are performed by this setup.

## Run on a small cloud host

Use a Linux VM with Docker Compose supporting `env_file.format: raw`. Start with **2 GB RAM** for low-volume office use; the app is limited to 1 GB and one CPU, with 128 MB for the optional proxy. These are starting settings, not a measured concurrency guarantee. PDF rendering can increase memory usage. Keep one application replica while using SQLite and in-process background jobs.

1. Build and publish `docker build --target web -t <registry>/cheppu:<version> .` in CI or locally. Use the resulting immutable digest as `CHEPPU_IMAGE` on the server.
2. Copy this directory's Compose and Caddy files to the host and create its private `app.env`. Create backups of the persistent volume, and test restoration before real records are collected.
3. Point your domain to the host. Allow ports 80 and 443; keep the app's 8751 port on loopback. Set the **nonsecret** Compose variables in a `.env` file beside `compose.yaml`:

   ```dotenv
   CHEPPU_IMAGE=registry.example/cheppu@sha256:REPLACE_WITH_TESTED_DIGEST
   APP_HOST=cheppu.example.org
   APP_URL=https://cheppu.example.org
   ```

4. In that directory run `docker compose --profile https up -d --no-build --wait`. Caddy obtains HTTPS for the configured domain. Add this exact HTTPS origin to the existing admin auth trusted origins. Browser microphone access requires HTTPS outside localhost.
5. Check `/api/health`, admin sign-in, PDF generation and a two-turn spoken conversation. A healthy container does not prove that a provider key or microphone works.

The localhost hostname default is only for local configuration validation. Configure a real domain before cloud HTTPS. This configuration is a single-host installation, with a brief interruption during replacement; it is not high availability.

## Cost and operation

As checked on 13 December 2026, AWS lists the Linux/public-IPv4 **2 GB Lightsail bundle at $12/month**, and 4 GB at $24/month. The 2 GB tier is a candidate for the one-app setup, subject to a workload test. AI speech/model calls, Neon, snapshots, taxes and transfer overages are separate. See the [AWS bundle table](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html) and [Lightsail pricing](https://aws.amazon.com/lightsail/pricing/). This PR creates no cloud resources and changes no existing AWS instance.

The app runs as UID 1000, persists `/data`, rotates logs, uses a restart policy and exposes a health check. Three roles—speech recognition, the assistant/RAG answer and speech playback—operate per turn; they are not three always-on model servers. New live-chat sessions pause after a minute of silence or 15 minutes in total; Stop, closing the dialog, hiding the tab or changing language cancels the current work. These client limits reduce accidental idle use, but do not cap provider bills.

Use `docker compose -f deploy/economy/compose.yaml stats --no-stream` to inspect actual memory and CPU. Raising limits alone does not solve provider quotas. Use `stop` to pause this local stack and `start` to resume. Do not use `down -v` on a volume containing records. SQLite plus `/data/letters` needs a consistent backup while the app is stopped; an external Neon database also needs its own backup policy. On cloud hosts, stopped VM storage/IP charges can remain.

The existing [AWS demo deployment](../aws/README.md) remains available for the larger WhatsApp/LiveKit stack. Choose that when those components are actually required; do not run both stacks on the same public ports.
