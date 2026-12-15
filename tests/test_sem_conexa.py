"""CONEXA_FONTE=nenhuma: dá para subir HML/PROD e validar o servidor antes de a leitura do Conexa ser liberada
(chave do gwapi ou token). É uma escolha explícita: com gwapi/api e segredo faltando, continua abortando."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe  # noqa: E402,F401

import asyncio  # noqa: E402

from app import ajustes, conexa  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent


def _importar(env):
    return subprocess.run([sys.executable, "-c", "import app.config, app.ajustes; "
                           "print('fonte', app.ajustes.fonte_configurada())"],
                          env=env, capture_output=True, text=True, cwd=RAIZ)


def test_hml_sobe_sem_conexa_so_com_fonte_nenhuma(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GWAPI_", "CONEXA_"))}
    env.update(ENVIRONMENT="HML", ESCALA_DATA_DIR=str(tmp_path), APP_URL="https://escala.teste",
               DATABASE_URL="sqlite:///x.db", SECRET_KEY="b" * 64, AUTH_MODO="local")
    r = _importar({**env, "CONEXA_FONTE": "nenhuma"})
    assert r.returncode == 0, r.stderr
    assert "fonte False" in r.stdout
    # sem dizer "nenhuma", faltar a chave continua sendo erro (não sobe calado)
    r = _importar({**env, "CONEXA_FONTE": "gwapi"})
    assert r.returncode != 0 and "GWAPI_SECRET_HEX" in r.stderr


def test_puxar_do_conexa_com_fonte_nenhuma_explica(monkeypatch):
    monkeypatch.setattr(conexa, "CONEXA_FONTE", "nenhuma")
    monkeypatch.setattr(ajustes, "CONEXA_FONTE", "nenhuma")
    r = asyncio.run(conexa.sincronizar())
    assert r["ok"] is False and "CONEXA_FONTE=nenhuma" in r["erro"]
    assert ajustes.fonte_configurada() is False
    assert ajustes.todos_publicos()["fonte"]["tipo"] == "nenhuma"


def test_deploy_aceita_fonte_nenhuma_e_avisa():
    sh = (RAIZ / "deploy.sh").read_text(encoding="utf-8")
    assert '"nenhuma"' in sh and "AVISO" in sh and "Conexa" in sh


def test_tela_de_ajustes_explica_fonte_nenhuma():
    js = (RAIZ / "web/js/app.js").read_text(encoding="utf-8")
    assert "fonte.tipo === 'nenhuma'" in js
