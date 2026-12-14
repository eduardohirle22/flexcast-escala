"""Fila de prioridade com teto de horas/dia, avisos de mudança ao operador e o nome "admin" nas telas."""
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa, escala  # noqa: E402
from app.db import Agendamento, Usuario, criar_tabelas, sessao  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module", autouse=True)
def _tabelas():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "teto_horas_dia": "8"})


# ------------------------------------------------------------------ Task 1: admin
def test_textos_dizem_admin(chefe):
    js = (RAIZ / "web/js/app.js").read_text(encoding="utf-8")
    # o valor interno do papel continua 'chefe' (banco/Keycloak); só o que aparece na tela muda
    sem_codigo = re.sub(r"['\"]chefe['\"]|nota_chefe|so_chefe|eChefe|ehChefe|\(chefe\)|// .*", "", js)
    textos = re.findall(r"'[^'\n]*'|`[^`]*`|\"[^\"\n]*\"|>[^<>]*<", sem_codigo)
    visiveis = [s for s in textos if re.search(r"\bchef", s, re.I)]
    assert visiveis == [], visiveis
    r = entrar("ana").get("/api/usuarios")
    assert r.status_code == 403 and "admin" in r.json()["detail"].lower()
