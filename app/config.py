"""Configuração por variáveis de ambiente (nuvem) com padrões para desenvolvimento."""
import os
import secrets
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ESCALA_DATA_DIR", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'escala.db').as_posix()}")
# Render/Heroku entregam "postgres://" ou "postgresql://"; usamos o driver psycopg 3
for _prefixo in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(_prefixo):
        DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len(_prefixo):]


def _secret_key() -> str:
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    # desenvolvimento: chave persistida no disco para as sessões sobreviverem a reinícios
    f = DATA_DIR / ".secret_key"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()


SECRET_KEY = _secret_key()
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "30"))

# primeiro acesso: cria o chefe/gestor se o banco estiver vazio
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "")
ADMIN_SENHA = os.environ.get("ADMIN_SENHA", "")
ADMIN_NOME = os.environ.get("ADMIN_NOME", "Operador chefe")

# o token do Conexa pode vir do ambiente (preferível na nuvem) ou da tela de configurações
CONEXA_TOKEN_ENV = os.environ.get("CONEXA_TOKEN", "")
CONEXA_BASE_URL_ENV = os.environ.get("CONEXA_BASE_URL", "")

TZ = ZoneInfo(os.environ.get("TZ_ESTUDIO", "America/Sao_Paulo"))
SYNC_DESLIGADO = os.environ.get("SYNC_DESLIGADO", "0") == "1"
