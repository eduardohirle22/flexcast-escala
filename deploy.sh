#!/usr/bin/env bash
# Deploy do FlexCast Escala no appstack — modelo do runbook (§10.3):
# pré-checagem fail-fast → build → up → healthcheck com retry.
#   ./deploy.sh --env-file .env.hml [--expect-branch main] [--expect-sha <sha>] [--skip-build]
set -euo pipefail
cd "$(dirname "$0")"

ENV_FILE=""; EXPECT_BRANCH=""; EXPECT_SHA=""; SKIP_BUILD=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --expect-branch) EXPECT_BRANCH="$2"; shift 2 ;;
    --expect-sha) EXPECT_SHA="$2"; shift 2 ;;
    --skip-build) SKIP_BUILD=1; shift ;;
    *) echo "opção desconhecida: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$ENV_FILE" && -f "$ENV_FILE" ]] || { echo "use --env-file .env.hml ou .env.prod (arquivo existente)" >&2; exit 2; }

# 1) código: confere branch/sha esperados (o pull não é fatal sozinho — runbook do gwapi)
git pull --ff-only || echo "AVISO: git pull --ff-only falhou" >&2
BRANCH=$(git rev-parse --abbrev-ref HEAD); SHA=$(git rev-parse HEAD)
[[ -z "$EXPECT_BRANCH" || "$BRANCH" == "$EXPECT_BRANCH" ]] || { echo "branch $BRANCH ≠ $EXPECT_BRANCH" >&2; exit 1; }
[[ -z "$EXPECT_SHA" || "$SHA" == "$EXPECT_SHA"* ]] || { echo "sha $SHA ≠ $EXPECT_SHA" >&2; exit 1; }

# 2) pré-checagem: variáveis obrigatórias, permissão do arquivo, segredos hex
faltando=()
# fonte das reservas: api (token direto no Conexa) ou gwapi (padrão da casa)
FONTE=$(grep -E '^CONEXA_FONTE=' "$ENV_FILE" | cut -d= -f2 | cut -d' ' -f1 || true)
# (nenhuma = sobe sem ler o Conexa, para validar o servidor antes de a leitura ser liberada)
if [[ "${FONTE:-gwapi}" == "api" ]]; then FONTE_VARS="CONEXA_BASE_URL CONEXA_TOKEN"; HEX_VARS="SECRET_KEY"
elif [[ "${FONTE:-gwapi}" == "nenhuma" ]]; then FONTE_VARS=""; HEX_VARS="SECRET_KEY"
  echo "AVISO: CONEXA_FONTE=nenhuma — o app sobe sem ler o Conexa (agenda só com gravações cadastradas à mão)." >&2
else FONTE_VARS="GWAPI_BASE_URL GWAPI_CLIENT GWAPI_SECRET_HEX"; HEX_VARS="SECRET_KEY GWAPI_SECRET_HEX"; fi
# login: local (login e senha por pessoa — padrão) ou keycloak (BR Conecta)
MODO=$(grep -E '^AUTH_MODO=' "$ENV_FILE" | cut -d= -f2 | cut -d' ' -f1 || true)
if [[ "${MODO:-local}" == "keycloak" ]]; then LOGIN_VARS="OIDC_ISSUER OIDC_CLIENT_ID OIDC_CLIENT_SECRET"
else LOGIN_VARS=""; fi
for v in ENVIRONMENT ENV_SLUG APP_HTTP_PORT APP_URL DATABASE_URL SECRET_KEY $LOGIN_VARS $FONTE_VARS; do
  grep -Eq "^${v}=.+" "$ENV_FILE" || faltando+=("$v")
done
(( ${#faltando[@]} == 0 )) || { echo "faltando em $ENV_FILE: ${faltando[*]}" >&2; exit 1; }
for v in $HEX_VARS; do
  grep -Eq "^${v}=[0-9a-f]{48,}$" "$ENV_FILE" || { echo "$v precisa ser hex (openssl rand -hex 32)" >&2; exit 1; }
done
chmod 600 "$ENV_FILE"
export ENV_FILE
set -a; source <(grep -E '^(ENV_SLUG|APP_HTTP_PORT|ENVIRONMENT)=' "$ENV_FILE"); set +a
echo "deploy $ENVIRONMENT · $BRANCH@${SHA:0:10} · porta $APP_HTTP_PORT"

# 3) build e subida (tabelas novas são criadas na subida; mudanças de banco sempre aditivas)
(( SKIP_BUILD )) || docker compose --env-file "$ENV_FILE" build
docker compose --env-file "$ENV_FILE" up -d --remove-orphans

# 4) healthcheck: 12 tentativas × 3 s, esperando "status":"ok" pelo Caddy
for i in $(seq 1 12); do
  if curl -fsS "http://127.0.0.1:${APP_HTTP_PORT}/health" | grep -q '"status":"ok"'; then
    echo "OK: FlexCast Escala no ar ($ENVIRONMENT, ${SHA:0:10})"; exit 0
  fi
  sleep 3
done
echo "FALHOU o healthcheck — veja: docker compose --env-file $ENV_FILE logs --tail 100 app" >&2
exit 1
