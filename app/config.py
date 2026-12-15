"""Configuração por variáveis de ambiente (segredos só aqui — nunca no banco, no repositório ou no navegador)."""
import os
import secrets
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ESCALA_DATA_DIR", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

# DEV (máquina local) | HML | PROD. Em HML/PROD todo segredo obrigatório precisa vir do ambiente:
# se faltar, o app aborta na subida em vez de degradar em silêncio (runbook §10.4).
AMBIENTE = os.environ.get("ENVIRONMENT", "DEV").upper()
if AMBIENTE not in ("DEV", "HML", "PROD"):
    raise SystemExit(f"ENVIRONMENT inválido: {AMBIENTE!r} (use DEV, HML ou PROD)")

# Banco próprio do app (no runbook: um banco "escala" no PG18 central 10.20.1.33). Sem ela: SQLite local.
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'escala.db').as_posix()}")
for _prefixo in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(_prefixo):
        DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len(_prefixo):]


def _secret_key() -> str:
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    if AMBIENTE != "DEV":
        raise SystemExit("SECRET_KEY ausente (gere com: openssl rand -hex 32)")
    # desenvolvimento: chave hex persistida no disco (padrão da casa: segredos sempre hex)
    f = DATA_DIR / ".secret_key"
    if not f.exists():
        f.write_text(secrets.token_hex(32), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()


SECRET_KEY = _secret_key()
APP_URL = os.environ.get("APP_URL", "http://localhost:8000").rstrip("/")  # endereço público do app
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "1" if APP_URL.startswith("https://") else "0") == "1"
SESSAO_MAX_HORAS = int(os.environ.get("SESSAO_MAX_HORAS", "10"))  # = SSO Session Max do realm

# ---------------------------------------------------------------- login
# local    = login e senha por pessoa, definidos pelo chefe (em uso agora — ADR-007)
# keycloak = BR Conecta (padrão da casa), quando o client for liberado
AUTH_MODO = os.environ.get("AUTH_MODO", "local").lower()
if AUTH_MODO not in ("local", "keycloak"):
    raise SystemExit(f"AUTH_MODO inválido: {AUTH_MODO!r} (use local ou keycloak)")
# primeiro chefe do login local: criado na subida se ainda não houver nenhum chefe com senha
ADMIN_LOGIN = os.environ.get("ADMIN_LOGIN", "").strip().lower()
ADMIN_SENHA = os.environ.get("ADMIN_SENHA", "")
ADMIN_NOME = os.environ.get("ADMIN_NOME", "Admin")

# ---------------------------------------------------------------- Keycloak (guia "padrão BR Conecta")
OIDC_ISSUER = os.environ.get("OIDC_ISSUER", "").rstrip("/")  # https://authhml.broffices.com.br/realms/brconnecta
OIDC_CLIENT_ID = os.environ.get("OIDC_CLIENT_ID", "flexcast-escala")
OIDC_CLIENT_SECRET = os.environ.get("OIDC_CLIENT_SECRET", "")
ROLE_CHEFE = os.environ.get("OIDC_ROLE_CHEFE", "escala:chefe")
ROLE_OPERADOR = os.environ.get("OIDC_ROLE_OPERADOR", "escala:operador")

# ---------------------------------------------------------------- gwapi (guia de integração v3)
GWAPI_BASE_URL = os.environ.get("GWAPI_BASE_URL", "")  # https://gwapi-hml.broffices.com.br (sem barra final)
GWAPI_CLIENT = os.environ.get("GWAPI_CLIENT", "")  # slug do ConsumerClient
GWAPI_SECRET_HEX = os.environ.get("GWAPI_SECRET_HEX", "")
GWAPI_OP_RESERVAS = os.environ.get("GWAPI_OP_RESERVAS", "conexa.reservas_estudio")
GWAPI_OP_RESERVAS_VERSAO = int(os.environ.get("GWAPI_OP_RESERVAS_VERSAO", "1"))
GWAPI_OP_CLIENTE = os.environ.get("GWAPI_OP_CLIENTE", "conexa.cliente_nome")
GWAPI_OP_CLIENTE_VERSAO = int(os.environ.get("GWAPI_OP_CLIENTE_VERSAO", "1"))
GWAPI_MAX_ROWS = int(os.environ.get("GWAPI_MAX_ROWS", "500"))  # maxRows combinado no onboarding

# ---------------------------------------------------------------- Conexa direto (alternativa ao gwapi, ADR-006)
CONEXA_BASE_URL = os.environ.get("CONEXA_BASE_URL", "").rstrip("/")  # https://SUBDOMINIO.conexa.app/index.php/api/v2
CONEXA_TOKEN = os.environ.get("CONEXA_TOKEN", "")
# De onde vêm as reservas: "gwapi" (padrão da casa) ou "api" (token direto no Conexa).
CONEXA_FONTE = os.environ.get("CONEXA_FONTE", "gwapi" if GWAPI_SECRET_HEX else ("api" if CONEXA_TOKEN else "gwapi")).lower()
# nenhuma = sobe sem ler o Conexa (escolha explícita, para validar o servidor antes de a leitura ser liberada)
if CONEXA_FONTE not in ("gwapi", "api", "nenhuma"):
    raise SystemExit(f"CONEXA_FONTE inválido: {CONEXA_FONTE!r} (use gwapi, api ou nenhuma)")

TZ = ZoneInfo(os.environ.get("TZ_ESTUDIO", "America/Sao_Paulo"))
SYNC_DESLIGADO = os.environ.get("SYNC_DESLIGADO", "0") == "1"
# Modo da divisão quando o admin ainda não escolheu em Configurações:
#   automatico = o servidor divide e já confirma · sugestao = o admin confirma cada dia
MODO_DISTRIBUICAO = os.environ.get("MODO_DISTRIBUICAO", "sugestao").strip().lower()
if MODO_DISTRIBUICAO not in ("sugestao", "automatico"):
    raise SystemExit(f"MODO_DISTRIBUICAO inválido: {MODO_DISTRIBUICAO!r} (use automatico ou sugestao)")

if AMBIENTE != "DEV":
    _fonte = {"gwapi": ("GWAPI_BASE_URL", "GWAPI_CLIENT", "GWAPI_SECRET_HEX"),
              "api": ("CONEXA_BASE_URL", "CONEXA_TOKEN"), "nenhuma": ()}[CONEXA_FONTE]
    _login = ("OIDC_ISSUER", "OIDC_CLIENT_SECRET") if AUTH_MODO == "keycloak" else ()
    _faltando = [n for n in ("DATABASE_URL", "APP_URL", *_login, *_fonte)
                 if not os.environ.get(n)]
    if _faltando:
        raise SystemExit("Variáveis obrigatórias ausentes: " + ", ".join(_faltando))
    if not APP_URL.startswith("https://"):
        raise SystemExit("APP_URL precisa ser https:// em HML/PROD")
