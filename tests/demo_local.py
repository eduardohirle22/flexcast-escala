"""Demonstração local, sem VPN: sobe o Keycloak simulado (8021), o gwapi simulado (8020) e o app (8030).
Dados ficam em data-demo/ (ignorado pelo git). Abra http://localhost:8030 e escolha um usuário de exemplo.

    .venv\\Scripts\\python.exe tests\\demo_local.py
"""
import os
import sys
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
os.environ.update(
    ENVIRONMENT="DEV", ESCALA_DATA_DIR=str(RAIZ / "data-demo"), APP_URL="http://localhost:8030",
    OIDC_ISSUER="http://127.0.0.1:8021/realms/brconnecta", OIDC_CLIENT_ID="flexcast-escala",
    OIDC_CLIENT_SECRET="segredo-teste", GWAPI_BASE_URL="http://127.0.0.1:8020", GWAPI_CLIENT="flexcast-escala",
    GWAPI_SECRET_HEX="a3f5" * 16)
os.environ.pop("DATABASE_URL", None)
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import uvicorn  # noqa: E402

import mock_gwapi  # noqa: E402
import mock_keycloak  # noqa: E402


def rodar(app, porta):
    uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=porta, log_level="warning")).run()


threading.Thread(target=rodar, args=(mock_keycloak.app, 8021), daemon=True).start()
threading.Thread(target=rodar, args=(mock_gwapi.app, 8020), daemon=True).start()
print("Demo em http://localhost:8030 (Keycloak simulado :8021, gwapi simulado :8020)", flush=True)
uvicorn.run("app.main:app", host="127.0.0.1", port=8030)
