#!/bin/sh
set -eu
exec python3 "$(dirname "$0")/rollout.py" deploy "${1:?release SHA required}"
