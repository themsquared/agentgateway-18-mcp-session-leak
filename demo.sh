#!/usr/bin/env bash
# Runs both sides of GHSA-gghm-86rw-mm23: vulnerable (v1.7.0) then fixed (v1.8.0).
# Every command here was actually run to produce this repo's README output.
set -euo pipefail
cd "$(dirname "$0")"

docker compose up -d mock-mcp
sleep 2

echo "=== v1.7.0 (vulnerable) ==="
AGW_TAG=v1.7.0 docker compose up -d --force-recreate gateway
sleep 3
python3 client.py http://localhost:43000

echo
echo "=== v1.8.0 (fixed) ==="
AGW_TAG=v1.8.0 docker compose up -d --force-recreate gateway
sleep 3
python3 client.py http://localhost:43000

docker compose down
