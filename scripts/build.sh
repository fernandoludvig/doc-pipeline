#!/usr/bin/env bash
# Builds the Lambda package Terraform zips: runtime dependencies (pure Python) + src/docpipe.
set -euo pipefail
cd "$(dirname "$0")/.."
out=infra/build/pkg
rm -rf "$out" && mkdir -p "$out"
uv export --no-dev --no-hashes --no-emit-project -q > infra/build/requirements.txt
uv pip install -q --target "$out" -r infra/build/requirements.txt
cp -R src/docpipe "$out/"
find "$out" -name __pycache__ -prune -exec rm -rf {} +
echo "built $out"
