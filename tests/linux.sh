#!/bin/sh
# Dieselben Tests unter Linux mit Python 3.9 (docs/testkonzept.md, „Testumgebung Client“).
# Das alte Paket (Vergleich für H1, Claude-Einträge) wird mitgegeben, wenn vorhanden.
set -e
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
CLIENT="$(cd "$(dirname "$0")/.." && pwd)"
ALT="${KI_PING_ALT_PAKET:-$HOME/dev/repos/ki-ping-schulung/methode/paket/ki-ping}"
MOUNT_ALT=""
[ -d "$ALT" ] && MOUNT_ALT="-v $ALT:/alt:ro"
# shellcheck disable=SC2086
docker run --rm -v "$CLIENT:/src:ro" $MOUNT_ALT -e KI_PING_ALT_PAKET=/alt \
  -e PYTHONDONTWRITEBYTECODE=1 -e DEBIAN_FRONTEND=noninteractive python:3.9-slim sh -c '
    apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends openssh-client git >/dev/null
    pip install -q --root-user-action=ignore pytest
    cp -r /src /client && cd /client && python -m pytest -q -p no:cacheprovider "$@"' sh "$@"
