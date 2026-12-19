#!/usr/bin/env bash
set -euo pipefail
umask 077
cd /opt/cheppu
exec 9>/var/lock/cheppu-deploy.lock
flock -n 9 || { echo 'Another deployment is running'; exit 1; }
: "${APP_IMAGE:?}" "${APP_URL:?}" "${APP_ENV_PARAMETER:?}" "${AWS_REGION:?}"
export APP_HOST="${APP_URL#https://}"

# Keep WhatsApp pairing and credentials stable across app releases and server stops.
if [[ ! -f runtime.env ]]; then
  for key in EVOLUTION_API_KEY WHATSAPP_WEBHOOK_SECRET POSTGRES_PASSWORD; do
    printf '%s=%s\n' "$key" "$(openssl rand -hex 32)"
  done > runtime.env
fi
set -a
source runtime.env
set +a

aws ssm get-parameter --name "$APP_ENV_PARAMETER" --with-decryption \
  --region "$AWS_REGION" --query Parameter.Value --output text > app.env.next
test -s app.env.next
docker run --rm --entrypoint cat "$APP_IMAGE" /opt/cheppu-deploy/compose.yaml > compose.yaml.next
docker run --rm --entrypoint cat "$APP_IMAGE" /opt/cheppu-deploy/Caddyfile > Caddyfile.next

if [[ -f release.env ]]; then
  cp release.env release.env.previous
  cp compose.yaml compose.yaml.previous
  cp app.env app.env.previous
  cp Caddyfile Caddyfile.previous
fi
mv app.env.next app.env
mv compose.yaml.next compose.yaml
# Preserve the inode of the existing bind mount so Caddy reload sees the new file.
cat Caddyfile.next > Caddyfile
rm Caddyfile.next
printf 'APP_IMAGE=%s\nAPP_URL=%s\nAPP_HOST=%s\n' "$APP_IMAGE" "$APP_URL" "$APP_HOST" > release.env
compose=(docker compose --env-file runtime.env --env-file release.env -f compose.yaml)

# Read only whether the four required values exist. Never source or print app.env.
voice_profile() {
  export COMPOSE_PROFILES=''
  if docker run --rm --env-file app.env --entrypoint python "$1" -c \
    'import os,sys; sys.exit(not all(os.getenv(k, "").strip() for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "GEMINI_API_KEY")))'; then
    export COMPOSE_PROFILES=livekit
  fi
}
voice_profile "$APP_IMAGE"

if "${compose[@]}" up -d --wait --wait-timeout 300 && "${compose[@]}" exec -T caddy caddy reload --config /etc/caddy/Caddyfile; then
  curl --fail --silent --show-error http://127.0.0.1:8741/api/health
  echo
  echo 'Deployment healthy; persistent volumes preserved.'
  # Each release adds a multi-GB image, and a full disk stops the next pull.
  # Keep images that running containers use plus the previous release (held by a
  # stopped placeholder container so rollback stays local), and remove the rest.
  docker rm -f cheppu-rollback-image >/dev/null 2>&1 || true
  previous_image="$(sed -n 's/^APP_IMAGE=//p' release.env.previous 2>/dev/null || true)"
  if [[ -n "$previous_image" && "$previous_image" != "$APP_IMAGE" ]]; then
    docker create --name cheppu-rollback-image "$previous_image" >/dev/null 2>&1 || true
  fi
  docker image prune --all --force >/dev/null 2>&1 || echo 'Old image cleanup skipped.'
  echo 'Old images removed; current and previous releases kept.'
else
  echo 'Deployment failed health checks.'
  "${compose[@]}" ps || true
  if [[ -f release.env.previous ]]; then
    cp release.env.previous release.env
    cp compose.yaml.previous compose.yaml
    cp app.env.previous app.env
    cp Caddyfile.previous Caddyfile
    # Compose must read the prior image instead of exported values from this deployment.
    unset APP_IMAGE APP_URL APP_HOST
    voice_profile "$(sed -n 's/^APP_IMAGE=//p' release.env)"
    "${compose[@]}" up -d --remove-orphans --wait --wait-timeout 300
    "${compose[@]}" exec -T caddy caddy reload --config /etc/caddy/Caddyfile
    echo 'Restored the previous app release.'
  fi
  exit 1
fi
