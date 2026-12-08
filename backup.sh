#!/bin/sh
set -eu
mkdir -p backups
docker compose exec -T db pg_dump -U suno suno > "backups/suno-$(date +%F-%H%M).sql"
docker compose cp web:/app/data/media "backups/media-$(date +%F-%H%M)"
