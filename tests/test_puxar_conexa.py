"""Botão "Puxar do Conexa": sempre lê de novo e sempre roda a divisão e o tratamento das mudanças —
mesmo com a divisão automática desligada, com outra leitura em andamento ou com o Conexa fora do ar."""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa, main  # noqa: E402


@pytest.fixture
def divisao(monkeypatch):
    chamadas = []

    def falsa(usuario_id=None):
        chamadas.append(usuario_id)
        return [{"atribuidos": [1, 2], "sem_operador": [3], "estado": "sugerida"}]
    monkeypatch.setattr(main, "distribuir_proximos_dias", falsa)
    return chamadas


def test_botao_divide_mesmo_com_divisao_automatica_desligada(chefe, divisao):
    ajustes.gravar({"distribuir_ao_sincronizar": "0"})
    try:
        r = chefe.post("/api/conexa/sincronizar").json()
    finally:
        ajustes.gravar({"distribuir_ao_sincronizar": "1"})
    assert r["ok"] and len(divisao) == 1
    assert r["atribuidos"] == 2 and r["sem_operador"] == 1


def test_botao_espera_a_leitura_em_andamento_e_le_de_novo(chefe, divisao):
    conexa.estado["rodando"] = True
    threading.Timer(0.6, lambda: conexa.estado.update(rodando=False)).start()
    t0 = time.monotonic()
    r = chefe.post("/api/conexa/sincronizar").json()
    assert r["ok"], r  # não devolve "já em andamento": esperou e leu
    assert time.monotonic() - t0 >= 0.5 and len(divisao) == 1


def test_conexa_fora_do_ar_ainda_divide_com_o_que_ja_tem(chefe, divisao, monkeypatch):
    async def falha(**_k):
        return {"ok": False, "erro": "gwapi não respondeu"}
    monkeypatch.setattr(conexa, "sincronizar", falha)
    r = chefe.post("/api/conexa/sincronizar").json()
    assert r["ok"] is False and "não respondeu" in r["erro"]
    assert len(divisao) == 1 and r["atribuidos"] == 2
