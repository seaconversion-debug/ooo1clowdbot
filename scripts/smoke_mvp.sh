#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

SMOKE_DIR="${SMOKE_DIR:-output/smoke_mvp}"
WEB_HOST="${WEB_HOST:-127.0.0.1}"
WEB_PORT="${WEB_PORT:-18000}"
WEB_PID=""

log_step() {
  printf "\n[STEP] %s\n" "$1"
}

log_ok() {
  printf "[OK] %s\n" "$1"
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    printf "[ERROR] Required command not found: %s\n" "$1"
    exit 1
  fi
}

assert_file() {
  if [[ ! -f "$1" ]]; then
    printf "[ERROR] Expected file is missing: %s\n" "$1"
    exit 1
  fi
}

cleanup() {
  if [[ -n "$WEB_PID" ]] && kill -0 "$WEB_PID" 2>/dev/null; then
    kill "$WEB_PID" >/dev/null 2>&1 || true
    wait "$WEB_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

check_admin_endpoint() {
  local mode
  mode="$(printf "%s" "${ADMIN_AUTH_MODE:-token}" | tr '[:upper:]' '[:lower:]')"
  local url="http://${WEB_HOST}:${WEB_PORT}/admin"

  case "$mode" in
    off)
      curl -fsS "$url" >/dev/null
      ;;
    token)
      if [[ -z "${ADMIN_AUTH_TOKEN:-}" ]]; then
        printf "[ERROR] ADMIN_AUTH_MODE=token but ADMIN_AUTH_TOKEN is empty.\n"
        exit 1
      fi
      curl -fsS "${url}?admin_token=${ADMIN_AUTH_TOKEN}" >/dev/null
      ;;
    basic)
      if [[ -z "${ADMIN_BASIC_USERNAME:-}" || -z "${ADMIN_BASIC_PASSWORD:-}" ]]; then
        printf "[ERROR] ADMIN_AUTH_MODE=basic but username/password are empty.\n"
        exit 1
      fi
      curl -fsS -u "${ADMIN_BASIC_USERNAME}:${ADMIN_BASIC_PASSWORD}" "$url" >/dev/null
      ;;
    either)
      if [[ -n "${ADMIN_AUTH_TOKEN:-}" ]]; then
        curl -fsS "${url}?admin_token=${ADMIN_AUTH_TOKEN}" >/dev/null
      elif [[ -n "${ADMIN_BASIC_USERNAME:-}" && -n "${ADMIN_BASIC_PASSWORD:-}" ]]; then
        curl -fsS -u "${ADMIN_BASIC_USERNAME}:${ADMIN_BASIC_PASSWORD}" "$url" >/dev/null
      else
        printf "[ERROR] ADMIN_AUTH_MODE=either but token/basic creds are missing.\n"
        exit 1
      fi
      ;;
    *)
      printf "[ERROR] Unsupported ADMIN_AUTH_MODE: %s\n" "$mode"
      exit 1
      ;;
  esac
}

log_step "Checking prerequisites"
require_cmd python3
require_cmd curl
log_ok "python3 and curl are available"

log_step "Preparing virtual environment and dependencies"
if [[ -f ".venv/bin/activate" ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
  printf "[INFO] Using existing .venv\n"
elif python3 -m venv .venv >/dev/null 2>&1; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
  printf "[INFO] Created and activated .venv\n"
else
  printf "[WARN] Could not create .venv (python3-venv may be missing). Continuing with system python.\n"
fi
python3 -m pip install --upgrade pip >/dev/null
python3 -m pip install -e . >/dev/null
log_ok "Environment is ready"

log_step "Loading .env configuration"
if [[ ! -f ".env" ]]; then
  cp .env.example .env
  printf "[INFO] .env was created from .env.example\n"
fi
set -a
# shellcheck disable=SC1091
source .env
set +a
if [[ -z "${ADMIN_AUTH_MODE:-}" ]]; then
  ADMIN_AUTH_MODE="token"
fi
if [[ -z "${ADMIN_AUTH_TOKEN:-}" && "$ADMIN_AUTH_MODE" != "basic" ]]; then
  ADMIN_AUTH_TOKEN="change-me"
fi
log_ok ".env loaded"

mkdir -p "$SMOKE_DIR"

log_step "Running unit tests"
python3 -m unittest discover -s tests -p "test_*.py"
log_ok "All tests passed"

DEMO_DIR="$SMOKE_DIR/demo"
QUEUE_DIR="$SMOKE_DIR/queue"
REVIEW_DIR="$SMOKE_DIR/review_bot"
mkdir -p "$DEMO_DIR" "$QUEUE_DIR" "$REVIEW_DIR"

log_step "Generating content plan from example transcript"
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --pipeline-profile pipeline_profile.yaml \
  --output-dir "$DEMO_DIR"
assert_file "$DEMO_DIR/content_plan.json"
assert_file "$DEMO_DIR/review_tasks.csv"
log_ok "Generation flow is working"

log_step "Testing queue flow with process-once"
python3 -m ai_content_engine.cli \
  --input examples/long_form_transcript.txt \
  --output-dir "$QUEUE_DIR" \
  --queue-platforms instagram,tiktok,linkedin,x \
  --queue-db "$QUEUE_DIR/publish_queue.db" \
  --queue-log "$QUEUE_DIR/publish_queue.log" \
  --queue-max-attempts 1 \
  --queue-process-once
assert_file "$QUEUE_DIR/publish_queue.db"
assert_file "$QUEUE_DIR/publish_queue.log"
log_ok "Queue flow is working"

log_step "Running 24h review bot with auto Variant B"
python3 -m ai_content_engine.review_worker \
  --content-plan "$DEMO_DIR/content_plan.json" \
  --metrics examples/metrics.csv \
  --output-dir "$REVIEW_DIR" \
  --as-of 2099-01-01T00:00:00Z \
  --auto-enqueue-variant-b \
  --queue-db "$REVIEW_DIR/publish_queue.db"
assert_file "$REVIEW_DIR/review_report.json"
assert_file "$REVIEW_DIR/variant_assets.json"
assert_file "$REVIEW_DIR/variant_assets.csv"
assert_file "$REVIEW_DIR/content_plan_with_variants.json"
log_ok "Review bot flow is working"

log_step "Launching web app and checking endpoints"
python3 -m ai_content_engine.webapp --host "$WEB_HOST" --port "$WEB_PORT" >"$SMOKE_DIR/webapp.log" 2>&1 &
WEB_PID=$!
sleep 2
curl -fsS "http://${WEB_HOST}:${WEB_PORT}/health" >/dev/null
check_admin_endpoint
log_ok "Web UI and admin endpoints are reachable"

cat <<EOF

=======================================
MVP smoke test finished successfully.
=======================================

Output folder:
  $SMOKE_DIR

Key artifacts:
  - $DEMO_DIR/content_plan.json
  - $QUEUE_DIR/publish_queue.db
  - $REVIEW_DIR/review_report.json
  - $SMOKE_DIR/webapp.log

You can now open UI manually with:
  source .venv/bin/activate
  set -a && source .env && set +a
  python3 -m ai_content_engine.webapp --host 0.0.0.0 --port 8000
EOF
