#!/usr/bin/env bash
# Start the backend (:8000) and frontend (:5173) together. Stop both with Ctrl+C.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"


# Keep the lock on the checkout directory so editing dev.sh cannot replace it.
exec 9<"$ROOT"
flock -n -E 75 9 || {
  status=$?
  if [ "$status" -eq 75 ]; then
    echo "YNAB Flow is already starting or running from this checkout."
    echo "Frontend: http://localhost:5173"
    exit 0
  fi
  exit "$status"
}

# Check both ports before installing dependencies or running migrations.
if ! listeners=$(ss -H -ltn '( sport = :8000 or sport = :5173 )'); then
  echo "Could not check YNAB Flow's local ports." >&2
  exit 1
fi
if [ -n "$listeners" ]; then
  printf 'YNAB Flow needs ports 8000 and 5173. Existing listeners:\n%s\n' "$listeners" >&2
  echo "Use the running instance at http://localhost:5173 if it is YNAB Flow, or stop the conflicting service and retry." >&2
  exit 1
fi

if [ ! -d "$ROOT/backend/venv" ]; then
  echo "Creating backend virtualenv..."
  python3 -m venv "$ROOT/backend/venv"
  "$ROOT/backend/venv/bin/pip" install -q -r "$ROOT/backend/requirements.txt"
fi
# Keep pnpm installs and script execution on the public npm registry.
export npm_config_registry=https://registry.npmjs.org/

if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "Installing frontend dependencies..."
  (cd "$ROOT/frontend" && pnpm install)
fi
if [ ! -f "$ROOT/backend/.env" ]; then
  echo "Note: backend/.env is missing (copy backend/.env.example and set YNAB_API_KEY)." >&2
fi

echo "Applying database migrations..."
(cd "$ROOT/backend" && ./venv/bin/alembic upgrade head)

pids=()
cleanup() {
  trap - EXIT
  trap '' HUP INT TERM
  echo; echo "Stopping..."
  for pid in "${pids[@]}"; do
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM -- "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# setsid: own session (stoppable as a group, never suspended by the terminal); stdin detached
(cd "$ROOT/backend" && exec setsid ./venv/bin/fastapi dev src/main.py 9<&- < /dev/null) &
pids+=($!)
(cd "$ROOT/frontend" && exec setsid pnpm run dev --port 5173 --strictPort 9<&- < /dev/null) &
pids+=($!)

echo "Backend:  http://localhost:8000  (docs at /docs)"
echo "Frontend: http://localhost:5173"
# Exit as soon as either server stops
wait -n
