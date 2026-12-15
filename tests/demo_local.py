"""Demonstração local, sem VPN: sobe o Keycloak simulado (8021), o gwapi simulado (8020) e o app (8030).
Dados ficam em data-demo/ (ignorado pelo git). Abra http://localhost:8030.

Login local (padrão): entre com o admin de demonstração abaixo (DEMO_CHEFE_*) e cadastre a equipe em Equipe.
Para ver o login pelo Keycloak simulado: defina DEMO_AUTH=keycloak antes de rodar.

    .venv\\Scripts\\python.exe tests\\demo_local.py
"""
import os
import sys
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# credenciais SÓ da demonstração local (DEV, banco em data-demo/); nunca use em HML/PROD
DEMO_CHEFE_LOGIN, DEMO_CHEFE_SENHA = "admin", "demo-admin-2026"
os.environ.update(
    AUTH_MODO=os.environ.get("DEMO_AUTH", "local"), ADMIN_LOGIN=DEMO_CHEFE_LOGIN, ADMIN_SENHA=DEMO_CHEFE_SENHA,
    ADMIN_NOME="Admin Demonstração", ENVIRONMENT="DEV", SYNC_DESLIGADO="1", ESCALA_DATA_DIR=str(RAIZ / "data-demo"), APP_URL="http://localhost:8030",
    OIDC_ISSUER="http://127.0.0.1:8021/realms/brconnecta", OIDC_CLIENT_ID="flexcast-escala",
    OIDC_CLIENT_SECRET="segredo-teste", GWAPI_BASE_URL="http://127.0.0.1:8020", GWAPI_CLIENT="flexcast-escala",
    GWAPI_SECRET_HEX="a3f5" * 16)
os.environ.pop("DATABASE_URL", None)
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

# Conexa ao vivo: data-demo/conexa.env (fora do git) com CONEXA_BASE_URL e CONEXA_TOKEN (token só de leitura).
# Com ele, a demonstração lê a API do Conexa de verdade e atualiza sozinha; sem ele, usa as reservas copiadas.
CONEXA_ENV = RAIZ / "data-demo" / "conexa.env"
AO_VIVO = False
if CONEXA_ENV.exists():
    valores = {}
    for linha in CONEXA_ENV.read_text(encoding="utf-8").splitlines():
        if "=" in linha and not linha.lstrip().startswith("#"):
            k, v = linha.split("=", 1)
            valores[k.strip()] = v.strip().strip('"')
    if valores.get("CONEXA_BASE_URL", "").startswith("https://") and valores.get("CONEXA_TOKEN", "") not in ("", "COLE_AQUI"):
        os.environ.update(CONEXA_FONTE="api", CONEXA_BASE_URL=valores["CONEXA_BASE_URL"],
                          CONEXA_TOKEN=valores["CONEXA_TOKEN"], SYNC_DESLIGADO="0")
        AO_VIVO = True

import uvicorn  # noqa: E402

import mock_gwapi  # noqa: E402
import mock_keycloak  # noqa: E402


def rodar(app, porta):
    uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=porta, log_level="warning")).run()


# Reservas reais: se existir data-demo/conexa-real.json (lido do Conexa, fora do git), o gwapi simulado usa ele.
REAIS = RAIZ / "data-demo" / "conexa-real.json"
if AO_VIVO:
    print("Lendo o Conexa AO VIVO (data-demo/conexa.env) — atualiza sozinho e no botão Puxar do Conexa", flush=True)
elif REAIS.exists():
    import json
    mock_gwapi.dados["reservas"] = json.loads(REAIS.read_text(encoding="utf-8"))
    print(f"Usando {len(mock_gwapi.dados['reservas'])} reservas reais de {REAIS.name}", flush=True)

threading.Thread(target=rodar, args=(mock_keycloak.app, 8021), daemon=True).start()
threading.Thread(target=rodar, args=(mock_gwapi.app, 8020), daemon=True).start()
print("Demo em http://localhost:8030 (Keycloak simulado :8021, gwapi simulado :8020)", flush=True)
uvicorn.run("app.main:app", host="127.0.0.1", port=8030)
