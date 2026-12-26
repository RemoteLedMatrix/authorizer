#!/bin/bash

set -euo pipefail

cd "$(dirname "$0")/.."

mkdir -p dist
rm -f dist/authorizer.zip
uv run python -m zipfile -c dist/authorizer.zip lambda_function.py

echo "dist/authorizer.zip"
