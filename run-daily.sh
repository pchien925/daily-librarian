#!/usr/bin/env bash
# Run the daily job once in Docker, then publish its logs to the job-logs branch.
# The API key stays in .env: never put it on a command line or in the output.
set -uo pipefail
cd "$(dirname "$0")" || exit 1

IMAGE=main.py
CONTAINER=daily-librarian
TIME_LIMIT="${TIME_LIMIT:-60m}"  # a first full load takes about 20 minutes
export TRIGGER="${TRIGGER:-manual}"

now() { date -u +%Y-%m-%dT%H:%M:%S+00:00; }

# logs/ is a separate clone that holds only job-logs, so main is never touched.
open_logs() {
  [ -d logs/.git ] && return
  local url
  url=$(git remote get-url origin) || return
  git ls-remote --exit-code --heads origin job-logs > /dev/null
  case $? in
    0) git clone -q --single-branch --branch job-logs "$url" logs ;;
    2) # The branch does not exist yet: start it with no shared history.
      git init -q logs &&
        git -C logs symbolic-ref HEAD refs/heads/job-logs &&
        git -C logs remote add origin "$url" ;;
    *) return 1 ;;  # GitHub is unreachable: do not guess
  esac
}

publish_logs() {
  open_logs &&
    cp out/last_run.json out/last_run.log logs/ &&
    cat out/last_run.json >> logs/history.jsonl &&
    git -C logs add last_run.json last_run.log history.jsonl &&
    git -C logs -c user.name=daily-librarian -c user.email=daily-librarian@localhost \
      commit -qm "Log $TRIGGER run $(now)" &&
    # If a push fails, the commit stays here and goes out with the next run.
    git -C logs push -q origin job-logs
}

# Two runs at once could upload the same article twice.
exec 9> .lock || exit 1
flock -n 9 || { echo "Another run is in progress"; exit 1; }

# Remove old results so they are never published as new.
mkdir -p out && rm -f out/last_run.json out/last_run.log || exit 1
# Remove a container left behind by a crash or a reboot.
docker rm -f "$CONTAINER" > /dev/null 2>&1

started_at=$(now)
# --init lets the stop signal reach Python; --pull=never uses only the image built here.
timeout --foreground --kill-after=30s "$TIME_LIMIT" \
  docker run --rm --init --pull=never --name "$CONTAINER" --memory=512m \
  --user "$(id -u):$(id -g)" --env-file .env -e TRIGGER \
  -v "$PWD/out:/app/out" "$IMAGE" 2>&1 | tee out/last_run.log
code=${PIPESTATUS[0]}
# timeout only stops the docker client, so make sure the container is gone too.
docker rm -f "$CONTAINER" > /dev/null 2>&1

# The job was stopped before it could write its result: write one for it.
if [ ! -s out/last_run.json ]; then
  error="stopped with exit code $code before writing a result"
  [ "$code" -eq 124 ] && error="stopped after the $TIME_LIMIT time limit"
  [ "$code" -eq 0 ] && code=1
  echo "Job failed: $error" | tee -a out/last_run.log
  printf '{"started_at": "%s", "trigger": "%s", "status": "failed", "error": "%s", "finished_at": "%s"}\n' \
    "$started_at" "$TRIGGER" "$error" "$(now)" > out/last_run.json
fi

if ! publish_logs; then
  echo "Could not publish the logs"
  [ "$code" -eq 0 ] && code=1
fi
exit "$code"
