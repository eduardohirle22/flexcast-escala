"""Divisão automática no servidor: o ciclo divide os próximos dias sozinho, mesmo sem o Conexa respondendo."""
import asyncio
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa, escala, main  # noqa: E402

from app.db import Agendamento, DisponibilidadeSemanal, Usuario, agora, criar_tabelas, sessao  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
DIA = agora().date() + timedelta(days=2)


@pytest.fixture(scope="module", autouse=True)
def _base():
    criar_tabelas()
    antes = {k: ajustes.ler(k) for k in ("sync_dias", "modo_distribuicao", "distribuir_ao_sincronizar")}
    ajustes.gravar({"sync_dias": "3", "modo_distribuicao": "automatico", "distribuir_ao_sincronizar": "1"})
    with sessao() as s:
        if not s.query(Usuario).filter_by(nome="Auto Op").first():
            u = Usuario(sub="auto:op", nome="Auto Op", papel="operador", nivel=3)
            s.add(u)
            s.flush()
            for d in range(7):
                s.add(DisponibilidadeSemanal(usuario_id=u.id, dia_semana=d, inicio="00:00", fim="24:00"))
    yield
    ajustes.gravar(antes)


def _reserva(bid, ini="03:00", fim="05:00"):
    d = DIA.isoformat()
    return {"bookingId": bid, "roomId": 2138, "roomName": "Sala 2138", "customerId": 1, "customerName": "Auto",
            "notes": "TIPO: Gravação", "status": "paid", "isActive": True,
            "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}


def _atribuicoes(bid):
    with sessao() as s:
        return [(at.operador.nome, at.estado) for at in s.query(Agendamento).filter_by(conexa_id=bid).one().atribuicoes]


def test_ciclo_divide_mesmo_sem_conexa(monkeypatch):
    conexa._gravar([_reserva(97501)], {}, None, None, marcar_sumidas=False)
    monkeypatch.setattr(ajustes, "fonte_configurada", lambda: False)  # sem token/grant: o Conexa não é lido
    asyncio.run(main.rodar_ciclo())
    quem = _atribuicoes(97501)
    assert len(quem) == 1 and quem[0][1] == "confirmada"  # modo automático: já entra confirmada
    st = escala.estado_automatico
    assert st["ultima"] and st["erro"] == "" and st["atribuidos"] >= 1


def test_ciclo_desligado_nao_divide(monkeypatch):
    conexa._gravar([_reserva(97502, "06:00", "07:00")], {}, None, None, marcar_sumidas=False)
    monkeypatch.setattr(ajustes, "fonte_configurada", lambda: False)
    ajustes.gravar({"distribuir_ao_sincronizar": "0"})
    try:
        asyncio.run(main.rodar_ciclo())
    finally:
        ajustes.gravar({"distribuir_ao_sincronizar": "1"})
    assert _atribuicoes(97502) == []


def test_erro_na_divisao_fica_registrado_e_o_ciclo_segue(monkeypatch):
    def quebra(*_a, **_k):
        raise RuntimeError("banco fora")
    monkeypatch.setattr(ajustes, "fonte_configurada", lambda: False)
    monkeypatch.setattr(main, "distribuir_proximos_dias", quebra)
    asyncio.run(main.rodar_ciclo())  # não levanta
    assert "banco fora" in escala.estado_automatico["erro"]
    monkeypatch.undo()
    monkeypatch.setattr(ajustes, "fonte_configurada", lambda: False)
    asyncio.run(main.rodar_ciclo())
    assert escala.estado_automatico["erro"] == ""


def test_config_mostra_status_da_divisao(chefe):
    d = chefe.get("/api/config").json()["distribuicao"]
    assert {"ultima", "atribuidos", "sem_operador", "erro"} <= d.keys()


def _importar_config(modo):
    env = {**os.environ, "ENVIRONMENT": "DEV", "MODO_DISTRIBUICAO": modo}
    return subprocess.run([sys.executable, "-c", "from app import ajustes; print(ajustes.PADROES['modo_distribuicao'])"],
                          cwd=RAIZ, env=env, capture_output=True, text=True)


def test_modo_padrao_vem_do_ambiente():
    r = _importar_config("automatico")
    assert r.returncode == 0 and r.stdout.strip() == "automatico", r.stderr
    r = _importar_config("qualquer")
    assert r.returncode != 0 and "MODO_DISTRIBUICAO" in (r.stderr + r.stdout)


def test_env_exemplo_do_servidor_ja_vem_automatico():
    texto = (RAIZ / ".env.example").read_text(encoding="utf-8")
    assert any(linha.split("#")[0].strip() == "MODO_DISTRIBUICAO=automatico" for linha in texto.splitlines())


def test_sincronizar_agora_tambem_registra_a_divisao(chefe, monkeypatch):
    escala.estado_automatico["ultima"] = None

    async def ok(*_a, **_k):
        return {"ok": True}
    monkeypatch.setattr(conexa, "sincronizar", ok)
    assert chefe.post("/api/conexa/sincronizar").status_code == 200
    assert escala.estado_automatico["ultima"]
