#!/usr/bin/env bash
# Імпорт credentials і воркфлоу в n8n; секрет cinema-n8n береться з .env і в репозиторій не потрапляє
# Запуск: bash infra/n8n/setup.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

N8N_CLIENT_SECRET="${N8N_CLIENT_SECRET:-$({ grep -E '^N8N_CLIENT_SECRET=' .env || true; } | tail -n 1 | cut -d= -f2-)}"
if [ -z "$N8N_CLIENT_SECRET" ]; then
  echo "Set N8N_CLIENT_SECRET in .env" >&2
  exit 1
fi
export N8N_CLIENT_SECRET

docker compose exec -T -e N8N_CLIENT_SECRET n8n sh -s <<'N8N'
set -eu
umask 077
CRED=/tmp/cinema-credentials.json
trap 'rm -f "$CRED"' EXIT

# Credentials (у базі n8n шифруються): Keycloak service account, SMTP Mailpit, RabbitMQ
printf '[
 {"id":"KeycloakN8nCred1","name":"Keycloak cinema-n8n","type":"httpBasicAuth","data":{"user":"cinema-n8n","password":"%s"}},
 {"id":"MailpitSmtpCred1","name":"Mailpit SMTP","type":"smtp","data":{"user":"","password":"","host":"mailpit","port":1025,"secure":false,"disableStartTls":true}},
 {"id":"RabbitCinemaCred","name":"RabbitMQ cinema","type":"rabbitmq","data":{"hostname":"rabbitmq","port":5672,"username":"guest","password":"guest","vhost":"/","ssl":false}}
]' "$N8N_CLIENT_SECRET" > "$CRED"
n8n import:credentials --input="$CRED"

# Воркфлоу з репозиторію і їх публікація (розклад і RabbitMQ Trigger працюють лише в опублікованих)
n8n import:workflow --input=/workflows/digest-workflow.json
n8n import:workflow --input=/workflows/retention-workflow.json
n8n publish:workflow --id=CinemaDigest0001
n8n publish:workflow --id=PaymentRetention
N8N

# Перезапуск: тригери опублікованих воркфлоу
docker compose restart n8n
echo "n8n workflows imported and published: http://localhost:5678"
