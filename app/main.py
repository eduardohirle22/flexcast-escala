"""FlexCast Agenda — agenda dos estúdios (Conexa) e escala dos operadores.

Login: local (login e senha por pessoa, definidos pelo chefe) ou Keycloak — AUTH_MODO."""
import asyncio
import base64
import binascii
import logging
import hashlib
import math
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import object_session

from . import ajustes, auth, checklist, ciente, conexa, escala
from .auth import COOKIE, COOKIE_OIDC, ErroLogin, so_chefe, usuario_atual
from .config import AUTH_MODO, COOKIE_SECURE, ROOT, SESSAO_MAX_HORAS, SYNC_DESLIGADO
from .db import (Agendamento, Atribuicao, DisponibilidadeSemanal, Excecao, Historico, Saida, Usuario, agora,
                 foto_reserva,
                 criar_tabelas, sessao)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("escala")


# ------------------------------------------------------------------ inicialização
async def rodar_ciclo():
    """Uma volta do servidor: lê o Conexa (se configurado) e divide os próximos dias (se ligado).
    A divisão roda mesmo se o Conexa não responder: usa as reservas que já estão no banco."""
    if ajustes.fonte_configurada():
        try:
            await conexa.sincronizar()
        except Exception:
            log.exception("erro ao ler o Conexa")
    if ajustes.ler("distribuir_ao_sincronizar") == "1":
        try:
            escala.registrar_automatico(await asyncio.to_thread(distribuir_proximos_dias))
        except Exception as e:
            log.exception("erro na divisão automática")
            escala.registrar_automatico(erro=f"{type(e).__name__}: {e}")


async def ciclo_sincronizacao():
    await asyncio.sleep(3)
    while True:
        try:
            await rodar_ciclo()
        except Exception:  # o ciclo nunca pode morrer
            log.exception("erro no ciclo de sincronização")
        await asyncio.sleep(max(2, ajustes.ler_int("sync_intervalo_min")) * 60)


def distribuir_proximos_dias(usuario_id=None):
    hoje = agora().date()
    return [escala.distribuir_dia(hoje + timedelta(days=i), usuario_id)
            for i in range(ajustes.ler_int("sync_dias") + 1)]


@asynccontextmanager
async def ciclo_de_vida(_app):
    criar_tabelas()
    auth.garantir_primeiro_chefe()
    if AUTH_MODO == "keycloak" and not auth.configurado():
        log.warning("Keycloak não configurado (OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET): ninguém consegue entrar.")
    if not ajustes.fonte_configurada():
        log.warning("Leitura do Conexa não configurada (gwapi: GWAPI_*; direto: CONEXA_BASE_URL e CONEXA_TOKEN).")
    tarefa = None if SYNC_DESLIGADO else asyncio.create_task(ciclo_sincronizacao())
    yield
    if tarefa:
        tarefa.cancel()


app = FastAPI(title="FlexCast Agenda", lifespan=ciclo_de_vida, docs_url=None, redoc_url=None, openapi_url=None)

CSP = ("default-src 'self'; img-src 'self' data:; script-src 'self'; "
       "style-src 'self' 'unsafe-inline'; font-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


@app.middleware("http")
async def cabecalhos(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Content-Security-Policy", CSP)
    if COOKIE_SECURE:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.url.path.startswith(("/api/", "/auth/")):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ------------------------------------------------------------------ serialização
def _usuario(u: Usuario) -> dict:
    return {"id": u.id, "nome": u.nome, "email": u.email, "papel": u.papel, "opera": u.opera,
            "nivel": u.nivel, "telefone": u.telefone, "ativo": u.ativo, "login": u.login or "",
            "tem_senha": bool(u.senha_hash), "prioridade": u.prioridade or 0,
            "foto": hashlib.sha1(u.foto.encode()).hexdigest()[:10] if u.foto else ""}


def _agendamento(ag: Agendamento, sit: escala.Situacao | None = None, s=None) -> dict:
    d = {
        "id": ag.id, "origem": ag.origem, "conexa_id": ag.conexa_id, "sala": ag.sala_nome,
        "sala_id": ag.sala_id, "cliente": ag.cliente_nome, "inicio": ag.inicio.isoformat(),
        "fim": ag.fim.isoformat(), "status_conexa": ag.status_conexa, "cancelado": ag.cancelado,
        "tipo": ag.tipo, "pessoas": ag.pessoas, "observacoes": ag.observacoes,
        "descricao": [list(p) for p in conexa.partes_descricao(ag.observacoes)], "visitantes": ag.visitantes or "",
        "nivel_exigido": ag.nivel_exigido, "operadores_necessarios": ag.operadores_necessarios,
        "nota_chefe": ag.nota_chefe, "sem_operador_motivo": ag.sem_operador_motivo or "",
        "forcar_operador": bool(ag.forcar_operador), "necessarios": escala.necessarios(ag),
        "atribuicoes": [_atribuicao(at) for at in ag.atribuicoes],
        "checklist": checklist.status(ag, ag.checklist),
    }
    ts = escala.turnos(ag)
    nec = escala.necessarios(ag)
    d["falta_operador"] = not ag.cancelado and any(
        sum(1 for at in ag.atribuicoes if (at.turno or 1) == t.indice) < nec for t in ts)
    d["turnos"] = [{"indice": t.indice, "total": t.total, "inicio": t.inicio.isoformat(), "fim": t.fim.isoformat(),
                    "atribuicoes": [_atribuicao(at) for at in ag.atribuicoes if (at.turno or 1) == t.indice]}
                   for t in ts]
    if sit is not None:
        for t, dt in zip(ts, d["turnos"]):
            dt["candidatos"] = [{"id": c["op"].id, "nome": c["op"].nome, "nivel": c["op"].nivel,
                                 "apto": c["apto"], "motivo": c["motivo"], "bloqueado": bool(c["outra_sala"]),
                                 "outra_sala": c["outra_sala"]}
                                for c in escala.candidatos(sit, ag, t)]
        d["candidatos"] = d["turnos"][0]["candidatos"]
        d["avisos"] = escala.conflitos(s, ag, sit)
    return d


def _atribuicao(at: Atribuicao) -> dict:
    return {"id": at.id, "operador_id": at.operador_id, "operador": at.operador.nome, "turno": at.turno or 1,
            "aviso": escala.aviso_de(at),
            "imprevisto": escala.imprevisto_da_atribuicao(object_session(at), at),
            "telefone": at.operador.telefone, "estado": at.estado, "origem": at.origem,
            # ciente só vale para o que a pessoa viu: se a reserva mudou depois, volta a ser pedido
            "ciente": at.ciente_em.isoformat() if at.ciente_em and not escala.aviso_de(at) else None,
            **{f"ciente_{k}": v for k, v in ciente.estado(at).items()}}  # ciente_prazo, ciente_atrasado


def _meus_turnos(ag: Agendamento, operador_id: int) -> list[dict]:
    ts = escala.turnos(ag)
    nomes = {t.indice: ", ".join(at.operador.nome for at in ag.atribuicoes if (at.turno or 1) == t.indice) or None
             for t in ts}
    return [{"indice": t.indice, "total": t.total, "inicio": t.inicio.isoformat(), "fim": t.fim.isoformat(),
             "recebe_de": nomes.get(t.indice - 1), "passa_para": nomes.get(t.indice + 1),
             # a passagem começa quando o próximo turno chega (antes do fim deste)
             "passa_as": ts[t.indice].inicio.isoformat() if t.indice < len(ts) else None}
            for t in ts for at in ag.atribuicoes
            if at.operador_id == operador_id and (at.turno or 1) == t.indice and at.estado == "confirmada"]


def _dia(valor: str | None) -> date:
    try:
        return date.fromisoformat(valor) if valor else agora().date()
    except ValueError:
        raise HTTPException(400, "Data inválida (use AAAA-MM-DD).")


# ------------------------------------------------------------------ login
def _pagina_erro(msg: str, status=403) -> HTMLResponse:
    import html
    return HTMLResponse(f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>FlexCast Agenda</title><link rel="stylesheet" href="/static/css/app.css">
<div class="login"><h1>Não foi possível entrar</h1><p class="muted">{html.escape(msg)}</p>
<a class="btn" href="/auth/login">Tentar de novo</a></div>""", status_code=status)


def _com_cookie(r, sid: str):
    r.set_cookie(COOKIE, sid, max_age=SESSAO_MAX_HORAS * 3600, httponly=True, secure=COOKIE_SECURE,
                 samesite="lax")
    return r


@app.get("/api/auth/modo")
async def auth_modo():
    return {"modo": AUTH_MODO}


class Entrar(BaseModel):
    login: str = Field(max_length=60)
    senha: str = Field(max_length=128)


@app.post("/auth/entrar")
async def auth_entrar(dados: Entrar, request: Request):
    if AUTH_MODO != "local":
        raise HTTPException(404, "Login por senha desligado neste servidor.")
    ip = request.client.host if request.client else "?"
    try:
        sid = await asyncio.to_thread(auth.login_local, dados.login, dados.senha, ip)
    except ErroLogin as e:
        status = 429 if str(e).startswith("Muitas") else 401
        raise HTTPException(status, str(e))
    return _com_cookie(JSONResponse({"ok": True}), sid)


@app.get("/auth/login")
async def auth_login():
    if AUTH_MODO == "local":
        return RedirectResponse("/", status_code=302)
    if not auth.configurado():
        return _pagina_erro("O login pelo Keycloak ainda não foi configurado neste servidor.", 503)
    url, tmp = await auth.url_login()
    r = RedirectResponse(url, status_code=302)
    r.set_cookie(COOKIE_OIDC, tmp, max_age=600, httponly=True, secure=COOKIE_SECURE, samesite="lax",
                 path="/auth")
    return r


@app.get("/auth/callback")
async def auth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error:
        return _pagina_erro(f"O Keycloak devolveu: {error}")
    try:
        sid = await auth.concluir_login(code, state, request.cookies.get(COOKIE_OIDC))
    except ErroLogin as e:
        log.warning("login recusado: %s", e)
        return _pagina_erro(str(e).capitalize() + ".")
    r = _com_cookie(RedirectResponse("/", status_code=302), sid)
    r.delete_cookie(COOKIE_OIDC, path="/auth")
    return r


@app.get("/auth/logout")
async def auth_logout(request: Request):
    r = RedirectResponse(await auth.url_logout(request.cookies.get(COOKIE)), status_code=302)
    r.delete_cookie(COOKIE)
    return r


@app.get("/api/me")
async def me(u: Usuario = Depends(usuario_atual)):
    criado = u.criado_em.isoformat() if u.criado_em else None
    return {**_usuario(u), "auth_modo": AUTH_MODO, "criado_em": criado}


class MeuContato(BaseModel):
    email: str | None = Field(None, max_length=200)
    telefone: str | None = Field(None, max_length=40)


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TELEFONE = re.compile(r"^[0-9 ()+.\-]+$")


@app.put("/api/me")
async def editar_meu_contato(dados: MeuContato, u: Usuario = Depends(usuario_atual)):
    """A própria pessoa corrige e-mail e telefone; nome, perfil, nível e login continuam com o admin."""
    email = dados.email.strip().lower() if dados.email is not None else None
    telefone = dados.telefone.strip() if dados.telefone is not None else None
    if email is not None and AUTH_MODO != "local":
        raise HTTPException(400, "Com o BR Conecta, o e-mail vem da sua conta corporativa e não muda por aqui.")
    if email and not _EMAIL.match(email):
        raise HTTPException(400, "E-mail inválido.")
    if telefone and (not _TELEFONE.match(telefone) or not 10 <= len(re.sub(r"\D", "", telefone)) <= 13):
        raise HTTPException(400, "Telefone inválido: use DDD e número, por exemplo 62 99999-0000.")
    with sessao() as s:
        eu = s.get(Usuario, u.id)
        mudou = False
        if email is not None and email != eu.email:
            eu.email, mudou = email, True
        if telefone is not None and telefone != eu.telefone:
            eu.telefone, mudou = telefone, True
        if mudou:  # o histórico registra que mudou, sem guardar o contato
            s.add(Historico(usuario_id=u.id, texto=f"{eu.nome} atualizou o próprio contato"))
        s.flush()
        return {**_usuario(eu), "auth_modo": AUTH_MODO,
                "criado_em": eu.criado_em.isoformat() if eu.criado_em else None}


class MinhaFoto(BaseModel):
    foto: str = Field(max_length=400_000)


# tipo declarado -> como os bytes começam (SVG fica de fora: pode carregar script)
_FOTO_TIPOS = {"image/jpeg": (b"\xff\xd8\xff",), "image/png": (b"\x89PNG\r\n\x1a\n",),
               "image/webp": (b"RIFF",)}
FOTO_MAX_BYTES = 200_000


def _ler_foto(data_url: str) -> tuple[str, bytes]:
    m = re.fullmatch(r"data:(image/[a-z]+);base64,([A-Za-z0-9+/=]+)", data_url or "")
    if not m or m.group(1) not in _FOTO_TIPOS:
        raise ValueError("Envie uma foto JPG, PNG ou WebP.")
    try:
        dados = base64.b64decode(m.group(2), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Não consegui ler essa foto.")
    if len(dados) > FOTO_MAX_BYTES:
        raise ValueError("A foto ficou grande demais. Tente outra.")
    if not dados.startswith(_FOTO_TIPOS[m.group(1)]) or (m.group(1) == "image/webp" and dados[8:12] != b"WEBP"):
        raise ValueError("Esse arquivo não é uma foto válida.")
    return m.group(1), dados


@app.put("/api/me/foto")
async def trocar_minha_foto(dados: MinhaFoto, u: Usuario = Depends(usuario_atual)):
    try:
        _ler_foto(dados.foto)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with sessao() as s:
        eu = s.get(Usuario, u.id)
        eu.foto = dados.foto
        s.flush()
        return {"foto": _usuario(eu)["foto"]}


@app.delete("/api/me/foto")
async def remover_minha_foto(u: Usuario = Depends(usuario_atual)):
    with sessao() as s:
        s.get(Usuario, u.id).foto = ""
    return {"foto": ""}


@app.get("/api/usuarios/{uid}/foto")
async def foto_do_usuario(uid: int, u: Usuario = Depends(usuario_atual)):
    """A pessoa vê a própria foto; o admin vê a de todos."""
    if uid != u.id and u.papel != "chefe":
        raise HTTPException(403, "Sem acesso.")
    with sessao() as s:
        alvo = s.get(Usuario, uid)
        foto = alvo.foto if alvo else ""
    if not foto:
        raise HTTPException(404, "Sem foto.")
    tipo, dados = _ler_foto(foto)
    return Response(dados, media_type=tipo, headers={"Cache-Control": "private, max-age=86400",
                                                      "X-Content-Type-Options": "nosniff"})


class TrocaSenha(BaseModel):
    atual: str = Field(max_length=128)
    nova: str = Field(max_length=128)


@app.post("/api/me/senha")
async def trocar_minha_senha(dados: TrocaSenha, request: Request, u: Usuario = Depends(usuario_atual)):
    if AUTH_MODO != "local":
        raise HTTPException(400, "A senha é gerenciada pelo BR Conecta.")
    with sessao() as s:
        eu = s.get(Usuario, u.id)
        if not auth.confere_senha(dados.atual, eu.senha_hash):
            raise HTTPException(400, "A senha atual não confere.")
        try:
            auth.validar_senha(dados.nova)
        except ValueError as e:
            raise HTTPException(400, str(e))
        eu.senha_hash = auth.hash_senha(dados.nova)
        auth.encerrar_sessoes(s, eu.id, exceto=request.cookies.get(COOKIE))  # sai dos outros aparelhos
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} trocou a própria senha"))
    return {"ok": True}

# ------------------------------------------------------------------ agenda
@app.get("/api/agenda")
async def agenda(data: str | None = None, u: Usuario = Depends(so_chefe)):
    # só chefes: a agenda traz a descrição inteira (com contatos) de todas as gravações (ADR-008)
    dia = _dia(data)
    with sessao() as s:
        ini = datetime.combine(dia, datetime.min.time())
        ags = escala.agendamentos_do_periodo(s, ini, ini + timedelta(days=1), incluir_cancelados=True)
        sit = escala.montar_situacao(s, dia) if u.papel == "chefe" else None
        itens = [_agendamento(ag, sit if not ag.cancelado else None, s) for ag in ags]
        equipe = []
        if sit:
            for op in sit.operadores:
                equipe.append({"id": op.id, "nome": op.nome, "nivel": op.nivel, "telefone": op.telefone,
                               "janelas": [[a.strftime("%H:%M"), b.strftime("%H:%M")]
                                           for a, b in sit.janelas.get(op.id, [])],
                               "minutos_dia": sit.minutos_dia(op.id)})
    return {"data": dia.isoformat(), "agendamentos": itens, "equipe": equipe,
            "sync": conexa.estado, "modo": ajustes.ler("modo_distribuicao")}


@app.get("/api/minha-escala")
async def minha_escala(dias: int = 14, u: Usuario = Depends(usuario_atual)):
    ini = datetime.combine(agora().date(), datetime.min.time())
    with sessao() as s:
        q = (select(Agendamento).join(Atribuicao)
             .where(Atribuicao.operador_id == u.id, Atribuicao.estado == "confirmada",
                    Agendamento.inicio >= ini, Agendamento.inicio < ini + timedelta(days=dias))
             .order_by(Agendamento.inicio))
        itens = []
        for ag in s.scalars(q).unique():
            minhas = [at for at in ag.atribuicoes if at.operador_id == u.id and at.estado == "confirmada"]
            if not any((at.turno or 1) <= len(escala.turnos(ag)) for at in minhas):
                continue  # turno que deixou de existir não mostra a gravação (nem a descrição)
            avisos = [escala.aviso_de(at) for at in minhas]
            if ag.cancelado and not any(avisos):
                continue  # cancelada que a pessoa já viu (ou de antes desta versão)
            d = _agendamento(ag)
            d["meu_aviso"] = " · ".join(dict.fromkeys(a for a in avisos if a))
            d["meus_turnos"] = _meus_turnos(ag, u.id)
            d["meu_turno"] = d["meus_turnos"][0] if d["meus_turnos"] else None
            prazos = sorted((e for e in (ciente.estado(at) for at in minhas) if e["prazo"]), key=lambda e: e["prazo"])
            d["meu_ciente"] = prazos[0] if prazos else {"prazo": None, "atrasado": False}
            itens.append(d)
        agora_ck = checklist.agora()
        qp = (select(Agendamento).join(Atribuicao)
              .where(Atribuicao.operador_id == u.id, Atribuicao.estado == "confirmada",
                     Agendamento.fim <= agora_ck, Agendamento.fim >= agora_ck - timedelta(days=30))
              .order_by(Agendamento.inicio))
        pendentes = []
        for ag in s.scalars(qp).unique():
            st = checklist.status(ag, ag.checklist, agora_ck)
            if st["estado"] in ("pendente", "atrasada"):
                pendentes.append({"id": ag.id, "conexa_id": ag.conexa_id, "sala": ag.sala_nome,
                                  "cliente": ag.cliente_nome, "inicio": ag.inicio.isoformat(),
                                  "fim": ag.fim.isoformat(), "checklist": st})
        saidas = s.scalars(select(Saida).where(Saida.usuario_id == u.id, Saida.visto_em.is_(None))
                           .order_by(Saida.criado_em)).all()
        return {"agendamentos": itens, "saidas": [{"id": x.id, "texto": x.texto,
                                                   "criado_em": x.criado_em.isoformat()} for x in saidas],
                "checklist_pendente": pendentes}


@app.get("/api/escala-equipe")
async def escala_equipe(inicio: str | None = None, dias: int = 7, pessoa: int | None = None,
                        u: Usuario = Depends(so_chefe)):
    """Gravações de cada pessoa no período (por turno), com as horas confirmadas, e o que está sem operador."""
    try:
        dia = date.fromisoformat(inicio) if inicio else agora().date()
    except ValueError:
        raise HTTPException(400, "Data inválida.")
    if not 1 <= dias <= 62:
        raise HTTPException(400, "Escolha um período de 1 a 62 dias.")
    ini = datetime.combine(dia, datetime.min.time())
    with sessao() as s:
        ags = escala.agendamentos_do_periodo(s, ini, ini + timedelta(days=dias), incluir_cancelados=True)
        por_pessoa: dict[int, list[dict]] = {}
        minutos: dict[int, int] = {}
        sem_operador, trocar, pendentes, sem_ciente = [], [], [], []
        sits: dict[date, escala.Situacao] = {}
        agora_ = agora()
        for ag in ags:
            ts = {t.indice: t for t in escala.turnos(ag)}
            st = checklist.status(ag, ag.checklist)
            base = {"agendamento_id": ag.id, "conexa_id": ag.conexa_id, "sala": ag.sala_nome,
                    "cliente": ag.cliente_nome, "cancelado": ag.cancelado}
            for at in ag.atribuicoes:
                t = ts.get(at.turno or 1)
                if not t:
                    continue
                at_d = _atribuicao(at)
                item = {**base, "inicio": t.inicio.isoformat(), "fim": t.fim.isoformat(), "turno": t.indice,
                        "total_turnos": t.total, "estado": at.estado, "ciente": at_d["ciente"],
                        "aviso": at_d["aviso"], "imprevisto": at_d["imprevisto"], "checklist": st,
                        "ciente_prazo": at_d["ciente_prazo"], "ciente_atrasado": at_d["ciente_atrasado"]}
                por_pessoa.setdefault(at.operador_id, []).append(item)
                if item["ciente_atrasado"] and (pessoa is None or pessoa == at.operador_id):
                    sem_ciente.append({**item, "operador": at.operador.nome, "operador_id": at.operador_id,
                                       "atribuicao_id": at.id, "prazo": item["ciente_prazo"]})
                # precisa trocar: imprevisto lançado depois, ou a reserva mudou e a pessoa não pode mais
                # (quem já está em "Sem ciente no prazo" não repete aqui)
                if (pessoa is None or pessoa == at.operador_id) and at.estado == "confirmada" \
                        and not ag.cancelado and agora_ < t.fim and not item["ciente_atrasado"]:
                    motivo = item["imprevisto"]
                    if not motivo:
                        dia_ag = ag.inicio.date()  # turno que passa da meia-noite é do dia em que a gravação começa
                        if dia_ag not in sits:
                            sits[dia_ag] = escala.montar_situacao(s, dia_ag, filtro=escala.so_confirmadas)
                        motivo = escala.motivo_invalida(at, sits[dia_ag])
                    if motivo:
                        trocar.append({**item, "operador": at.operador.nome, "operador_id": at.operador_id,
                                       "atribuicao_id": at.id, "motivo": motivo})
                if at.estado == "confirmada" and not ag.cancelado:
                    minutos[at.operador_id] = minutos.get(at.operador_id, 0) + int(
                        (t.fim - t.inicio).total_seconds() // 60)
            if st["estado"] in ("pendente", "atrasada"):
                ops = sorted({at.operador.nome for at in ag.atribuicoes if at.estado == "confirmada"})
                ids_ops = {at.operador_id for at in ag.atribuicoes if at.estado == "confirmada"}
                if pessoa is None or pessoa in ids_ops:
                    pendentes.append({**base, "inicio": ag.inicio.isoformat(), "fim": ag.fim.isoformat(),
                                      "checklist": st, "operadores": ops})
            if not ag.cancelado:
                nec = escala.necessarios(ag)
                faltam = [t.indice for t in ts.values()
                          if sum(1 for at in ag.atribuicoes if (at.turno or 1) == t.indice) < nec]
                if faltam:
                    sem_operador.append({**base, "inicio": ag.inicio.isoformat(), "fim": ag.fim.isoformat(),
                                         "turnos_faltando": faltam, "total_turnos": len(ts)})
        q = select(Usuario).where(Usuario.ativo.is_(True))
        pessoas = [p for p in s.scalars(q).all() if p.opera or p.id in por_pessoa]
        if pessoa is not None:
            pessoas = [p for p in pessoas if p.id == pessoa]
        pessoas.sort(key=lambda p: (p.papel == "chefe", p.prioridade, p.nome))
        return {"inicio": dia.isoformat(), "dias": dias,
                "pessoas": [{"id": p.id, "nome": p.nome, "papel": p.papel, "nivel": p.nivel, "foto": _usuario(p)["foto"],
                             "minutos": minutos.get(p.id, 0), "itens": por_pessoa.get(p.id, [])} for p in pessoas],
                "sem_operador": sem_operador if pessoa is None else [], "trocar": trocar,
                "checklist_pendente": pendentes, "sem_ciente": sem_ciente}


# ------------------------------------------------------------------ troca de quem não deu ciente
class Troca(BaseModel):
    operador_id: int


def _atribuicao_ou_404(s, at_id: int) -> Atribuicao:
    at = s.get(Atribuicao, at_id)
    if not at:
        raise HTTPException(404, "Essa escalação não existe mais (talvez já tenha sido trocada).")
    return at


@app.get("/api/atribuicoes/{at_id}/troca")
async def sugerir_troca(at_id: int, u: Usuario = Depends(so_chefe)):
    """Quem pode assumir no lugar: o próximo da fila que está apto (mesmas regras da divisão)."""
    with sessao() as s:
        at = _atribuicao_ou_404(s, at_id)
        ag, t = at.agendamento, escala.turno_de(at.agendamento, at.turno or 1)
        if not t:
            raise HTTPException(400, "Esse turno não existe mais nesta gravação.")
        no_turno = {a.operador_id for a in ag.atribuicoes if (a.turno or 1) == (at.turno or 1)}
        sit = escala.montar_situacao(s, t.inicio.date())
        cands = [{"id": c["op"].id, "nome": c["op"].nome, "nivel": c["op"].nivel, "apto": c["apto"],
                  "motivo": c["motivo"], "bloqueado": bool(c["outra_sala"]), "outra_sala": c["outra_sala"]}
                 for c in escala.candidatos(sit, ag, t) if c["op"].id not in no_turno]
        sug = next((c for c in cands if c["apto"] and not c["bloqueado"]), None)
        return {"atual": at.operador.nome, "atribuicao_id": at.id, "sala": ag.sala_nome, "cliente": ag.cliente_nome,
                "motivo": _motivo_troca(s, at, t),
                "inicio": t.inicio.isoformat(), "fim": t.fim.isoformat(), "sugestao": sug, "candidatos": cands}


def _motivo_troca(s, at: Atribuicao, t) -> str:
    """Por que o admin pode trocar essa pessoa pelo botão: sem ciente no prazo, imprevisto ou a escalação deixou
    de valer (ex.: a reserva mudou no Conexa). Só confirmadas, de gravação ativa, antes do fim do turno."""
    if at.estado != "confirmada" or at.agendamento.cancelado or agora() >= t.fim:
        return ""
    if ciente.estado(at)["atrasado"]:
        return "sem ciente no prazo"
    imp = escala.imprevisto_da_atribuicao(s, at)
    if imp:
        return imp
    return escala.motivo_invalida(at, escala.montar_situacao(s, at.agendamento.inicio.date(),
                                                              filtro=escala.so_confirmadas))


@app.post("/api/atribuicoes/{at_id}/troca")
async def trocar_operador(at_id: int, dados: Troca, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        at = _atribuicao_ou_404(s, at_id)
        ag, turno = at.agendamento, at.turno or 1
        t = escala.turno_de(ag, turno)
        if not t:
            raise HTTPException(400, "Esse turno não existe mais nesta gravação.")
        motivo = _motivo_troca(s, at, t)
        if not motivo:
            raise HTTPException(400, "Por aqui só se troca quem está sem ciente no prazo ou não pode mais fazer a "
                                     "gravação (e antes do fim dela). Para outras trocas, use a Agenda.")
        novo = s.get(Usuario, dados.operador_id)
        if not novo or not novo.ativo:
            raise HTTPException(400, "Essa pessoa não existe ou está desativada.")
        if any(a.operador_id == novo.id and (a.turno or 1) == turno for a in ag.atribuicoes):
            raise HTTPException(400, f"{novo.nome} já está nesta gravação.")
        outra = escala.montar_situacao(s, t.inicio.date()).outra_sala(novo.id, ag, t)
        if outra:
            raise HTTPException(409, f"{novo.nome} {outra}: ninguém opera duas salas ao mesmo tempo.")
        antigo = at.operador.nome
        # o texto do imprevisto é pessoal (pode ser motivo de saúde): no histórico vai só "imprevisto"
        motivo_hist = "imprevisto" if motivo == escala.imprevisto_da_atribuicao(s, at) else motivo
        escala.sair(s, at, ag, f"{motivo} — o admin passou para outra pessoa")
        ag.atribuicoes.remove(at)
        ag.atribuicoes.append(Atribuicao(operador_id=novo.id, estado="confirmada", origem="manual", turno=turno))
        s.flush()
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} trocou {antigo} por {novo.nome} em {ag.sala_nome} "
                                               f"{t.inicio:%d/%m %H:%M} ({motivo_hist})"[:500]))
        return _agendamento(ag)


# ------------------------------------------------------------------ gravação (tela completa + checklist)
def _gravacao(s, ag_id: int, u: Usuario) -> Agendamento:
    """Admins abrem qualquer gravação; o operador, só as em que está confirmado (a tela tem contatos)."""
    ag = s.get(Agendamento, ag_id)
    if ag and (u.papel == "chefe" or any(at.operador_id == u.id and at.estado == "confirmada"
                                         for at in ag.atribuicoes)):
        return ag
    raise HTTPException(404, "Gravação não encontrada.")


def _gravacao_dict(ag: Agendamento, u: Usuario) -> dict:
    d = _agendamento(ag)
    d["checklist"] = checklist.detalhe(ag, ag.checklist)
    d["meus_turnos"] = _meus_turnos(ag, u.id)
    d["email_envio"], d["email_lembrete"] = ajustes.ler("email_envio"), ajustes.ler("email_lembrete")
    return d


def _acao_checklist(ag_id: int, u: Usuario, fn) -> dict:
    with sessao() as s:
        ag = _gravacao(s, ag_id, u)
        try:
            fn(s, ag)
        except checklist.ListaMudou as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        s.flush()
        return _gravacao_dict(ag, u)


@app.get("/api/gravacoes/{ag_id}")
async def ver_gravacao(ag_id: int, u: Usuario = Depends(usuario_atual)):
    with sessao() as s:
        return _gravacao_dict(_gravacao(s, ag_id, u), u)


class Marca(BaseModel):
    marcado: bool
    texto: str | None = Field(None, max_length=1000)  # o item que a pessoa viu (confere se a lista não mudou)


@app.put("/api/gravacoes/{ag_id}/checklist/{indice}")
async def marcar_item(ag_id: int, indice: int, dados: Marca, u: Usuario = Depends(usuario_atual)):
    return _acao_checklist(ag_id, u, lambda s, ag: checklist.marcar(s, ag, indice, dados.marcado, u, dados.texto))


class Links(BaseModel):
    storage: str = Field("", max_length=600)
    drive: str = Field("", max_length=600)


@app.put("/api/gravacoes/{ag_id}/links")
async def gravar_links(ag_id: int, dados: Links, u: Usuario = Depends(usuario_atual)):
    return _acao_checklist(ag_id, u, lambda s, ag: checklist.links(s, ag, dados.storage, dados.drive))


@app.post("/api/gravacoes/{ag_id}/concluir")
async def concluir_checklist(ag_id: int, u: Usuario = Depends(usuario_atual)):
    return _acao_checklist(ag_id, u, lambda s, ag: checklist.concluir(s, ag, u))


@app.post("/api/gravacoes/{ag_id}/reabrir")
async def reabrir_checklist(ag_id: int, u: Usuario = Depends(so_chefe)):
    return _acao_checklist(ag_id, u, lambda s, ag: checklist.reabrir(s, ag, u))


@app.post("/api/minha-escala/saidas/{saida_id}/visto")
async def saida_vista(saida_id: int, u: Usuario = Depends(usuario_atual)):
    with sessao() as s:
        x = s.get(Saida, saida_id)
        if not x or x.usuario_id != u.id:
            raise HTTPException(404, "Aviso não encontrado.")
        x.visto_em = agora()
    return {"ok": True}


class Ciente(BaseModel):
    agendamento_id: int


@app.post("/api/minha-escala/ciente")
async def marcar_ciente(dados: Ciente, u: Usuario = Depends(usuario_atual)):
    with sessao() as s:
        ats = s.scalars(select(Atribuicao).where(Atribuicao.agendamento_id == dados.agendamento_id,
                                                 Atribuicao.operador_id == u.id)).all()
        if not ats:
            raise HTTPException(404, "Essa gravação não está na sua agenda.")
        for at in ats:  # todos os turnos da pessoa nessa gravação
            at.ciente_em, at.visto = agora(), foto_reserva(at.agendamento)
    return {"ok": True}


class NovoAgendamento(BaseModel):
    sala: str = Field("", max_length=120)
    sala_id: int | None = None  # estúdio do Conexa (o nome oficial vem de lá); None = outro local
    cliente: str = Field("", max_length=200)
    inicio: datetime
    fim: datetime
    tipo: str = Field("", max_length=80)
    pessoas: str = Field("", max_length=120)
    observacoes: str = Field("", max_length=20000)
    nivel_exigido: int | None = Field(None, ge=1, le=3)
    operadores_necessarios: int | None = Field(None, ge=1, le=4)


def _estudios(s) -> dict[int, str]:
    """Estúdios conhecidos do Conexa: id → nome mais recente visto numa reserva."""
    out: dict[int, str] = {}
    for sid, nome in (s.query(Agendamento.sala_id, Agendamento.sala_nome)
                      .filter(Agendamento.origem == "conexa", Agendamento.sala_id.isnot(None))
                      .order_by(Agendamento.inicio)):  # o nome da reserva mais recente vale
        out[sid] = nome
    return out


def _validar_horario(inicio: datetime, fim: datetime):
    if fim <= inicio:
        raise HTTPException(400, "O fim precisa ser depois do início.")
    if fim - inicio > timedelta(hours=24):
        raise HTTPException(400, "Uma gravação manual dura no máximo 24 horas.")


def _sala_manual(s, sala: str, sala_id: int | None, atual: Agendamento | None = None) -> tuple[int | None, str]:
    if sala_id is not None:
        if atual is not None and sala_id == atual.sala_id:  # mantém o estúdio, mesmo que saiu da lista
            return sala_id, _estudios(s).get(sala_id, atual.sala_nome)
        estudios = _estudios(s)
        if sala_id not in estudios:
            raise HTTPException(400, "Estúdio não encontrado. Escolha da lista ou use \"Outro local\".")
        return sala_id, estudios[sala_id]
    sala = (sala or "").strip()
    if not sala:
        raise HTTPException(400, "Informe o local da gravação.")
    return None, sala


@app.get("/api/estudios")
async def estudios(u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        return [{"id": i, "nome": n} for i, n in sorted(_estudios(s).items(), key=lambda x: x[1].lower())]


@app.get("/api/estudio-ocupado")
async def estudio_ocupado(inicio: datetime, fim: datetime, sala: str = "", sala_id: int | None = None,
                          ignorar: int | None = None, u: Usuario = Depends(so_chefe)):
    """Reservas no mesmo estúdio que se sobrepõem ao horário (aviso antes de salvar uma gravação manual)."""
    ini, fi = inicio.replace(tzinfo=None), fim.replace(tzinfo=None)
    with sessao() as s:
        if sala_id is None and not sala.strip():
            return []
        q = s.query(Agendamento).filter(Agendamento.cancelado.is_(False), Agendamento.inicio < fi,
                                        Agendamento.fim > ini)
        q = q.filter(Agendamento.sala_id == sala_id) if sala_id is not None else \
            q.filter(Agendamento.sala_nome == sala.strip())
        if ignorar:
            q = q.filter(Agendamento.id != ignorar)
        return [{"id": a.id, "cliente": a.cliente_nome, "sala": a.sala_nome, "origem": a.origem,
                 "inicio": a.inicio.isoformat(), "fim": a.fim.isoformat()} for a in q.order_by(Agendamento.inicio)]


class EdicaoAgendamento(BaseModel):
    nivel_exigido: int | None = Field(None, ge=1, le=3)
    operadores_necessarios: int | None = Field(None, ge=1, le=4)
    nota_chefe: str | None = None
    forcar_operador: bool | None = None  # "precisa de operador" numa reserva só espaço/bloqueio
    # só para os lançados à mão
    sala: str | None = Field(None, max_length=120)
    sala_id: int | None = None  # enviar null explicitamente = outro local
    cliente: str | None = Field(None, max_length=200)
    observacoes: str | None = Field(None, max_length=20000)
    inicio: datetime | None = None
    fim: datetime | None = None
    tipo: str | None = None
    cancelado: bool | None = None


@app.post("/api/agendamentos")
async def criar_agendamento(dados: NovoAgendamento, u: Usuario = Depends(so_chefe)):
    """Gravação fora do Conexa (evento do prédio, demanda interna, gravação externa)."""
    inicio, fim = dados.inicio.replace(tzinfo=None), dados.fim.replace(tzinfo=None)
    _validar_horario(inicio, fim)
    with sessao() as s:
        sala_id, sala = _sala_manual(s, dados.sala, dados.sala_id)
        ag = Agendamento(origem="manual", sala_id=sala_id, sala_nome=sala, cliente_nome=dados.cliente.strip(),
                         inicio=inicio, fim=fim, tipo=dados.tipo.strip(), pessoas=dados.pessoas,
                         observacoes=dados.observacoes)
        ag.nivel_exigido = conexa.nivel_para_tipo(ag.tipo, ag.sala_nome)
        if dados.nivel_exigido is not None:
            ag.nivel_exigido, ag.nivel_manual = dados.nivel_exigido, True
        if dados.operadores_necessarios is not None:
            ag.operadores_necessarios = dados.operadores_necessarios
        s.add(ag)
        s.flush()
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} lançou {ag.sala_nome} {ag.inicio:%d/%m %H:%M}"))
        return _agendamento(ag)


@app.patch("/api/agendamentos/{ag_id}")
async def editar_agendamento(ag_id: int, dados: EdicaoAgendamento, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        ag = s.get(Agendamento, ag_id)
        if not ag:
            raise HTTPException(404, "Agendamento não encontrado.")
        if dados.nivel_exigido is not None:
            ag.nivel_exigido, ag.nivel_manual = dados.nivel_exigido, True
        if dados.operadores_necessarios is not None:
            ag.operadores_necessarios = dados.operadores_necessarios
        if dados.nota_chefe is not None:
            ag.nota_chefe = dados.nota_chefe
        if dados.forcar_operador is not None:
            ag.forcar_operador = dados.forcar_operador
        manuais = {"sala": ("sala_nome", "estúdio"), "cliente": ("cliente_nome", "cliente"),
                   "inicio": ("inicio", "horário"), "fim": ("fim", "horário"), "tipo": ("tipo", "tipo"),
                   "cancelado": ("cancelado", "cancelamento"), "observacoes": ("observacoes", "descrição")}
        mexeu = [c for c in (*manuais, "sala_id") if c in dados.model_fields_set
                 and (getattr(dados, c) is not None or c == "sala_id")]
        if mexeu and ag.origem != "manual":
            raise HTTPException(400, "Dados de reservas do Conexa são alterados no Conexa.")
        mudou = []
        if "sala_id" in mexeu or "sala" in mexeu:
            sid, nome = _sala_manual(s, dados.sala if dados.sala is not None else ag.sala_nome,
                                     dados.sala_id if "sala_id" in mexeu else ag.sala_id, ag)
            if (sid, nome) != (ag.sala_id, ag.sala_nome):
                ag.sala_id, ag.sala_nome = sid, nome
                mudou.append("estúdio")
        for campo in mexeu:
            if campo in ("sala", "sala_id"):
                continue
            col, rotulo = manuais[campo]
            v = getattr(dados, campo)
            v = v.replace(tzinfo=None) if isinstance(v, datetime) else v.strip() if campo in ("cliente", "tipo") else v
            if getattr(ag, col) != v:
                setattr(ag, col, v)
                if rotulo not in mudou:
                    mudou.append(rotulo)
        if mexeu:
            _validar_horario(ag.inicio, ag.fim)
        if mudou:
            s.add(Historico(usuario_id=u.id, texto=f"{u.nome} editou a gravação manual {ag.sala_nome} "
                                                   f"{ag.inicio:%d/%m %H:%M}: {', '.join(mudou)}"))
        escala.podar_turnos(s, ag, u.id)
        return _agendamento(ag)


@app.delete("/api/agendamentos/{ag_id}")
async def apagar_agendamento(ag_id: int, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        ag = s.get(Agendamento, ag_id)
        if not ag:
            raise HTTPException(404, "Agendamento não encontrado.")
        if ag.origem != "manual":
            raise HTTPException(400, "Reservas do Conexa são canceladas no Conexa.")
        for at in ag.atribuicoes:
            escala.sair(s, at, ag, "o admin apagou a gravação")
        s.delete(ag)
    return {"ok": True}


class DefinirOperadores(BaseModel):
    operador_ids: list[int]
    estado: str = Field("confirmada", pattern="^(sugerida|confirmada)$")
    turno: int = Field(1, ge=1, le=24)


@app.put("/api/agendamentos/{ag_id}/operadores")
async def definir_operadores(ag_id: int, dados: DefinirOperadores, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        ag = s.get(Agendamento, ag_id)
        if not ag:
            raise HTTPException(404, "Agendamento não encontrado.")
        if dados.turno > len(escala.turnos(ag)):
            raise HTTPException(400, "Esse turno não existe nesta gravação.")
        atuais = {at.operador_id: at for at in ag.atribuicoes if (at.turno or 1) == dados.turno}
        t = escala.turno_de(ag, dados.turno)
        sit = escala.montar_situacao(s, t.inicio.date())
        for op_id in dados.operador_ids:
            outra = "" if op_id in atuais else sit.outra_sala(op_id, ag, t)
            if outra:
                alvo = s.get(Usuario, op_id)
                raise HTTPException(409, f"{alvo.nome if alvo else 'Esta pessoa'} {outra}: "
                                         "ninguém opera duas salas ao mesmo tempo.")
        for op_id, at in atuais.items():
            if op_id not in dados.operador_ids:
                escala.sair(s, at, ag, "o admin escalou outra pessoa")
                ag.atribuicoes.remove(at)
        for op_id in dados.operador_ids:
            if not s.get(Usuario, op_id):
                raise HTTPException(400, f"Operador {op_id} não existe.")
            if op_id in atuais:
                if atuais[op_id].estado != dados.estado:
                    atuais[op_id].estado = dados.estado
                    if dados.estado != "confirmada":  # ao reconfirmar, o ciente é pedido de novo, com prazo novo
                        atuais[op_id].ciente_pedido_em = atuais[op_id].ciente_em = None
            else:
                ag.atribuicoes.append(Atribuicao(operador_id=op_id, estado=dados.estado, origem="manual",
                                                 turno=dados.turno))
        s.flush()
        nomes = ", ".join(at.operador.nome for at in ag.atribuicoes) or "ninguém"
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} escalou {nomes} em {ag.sala_nome} "
                                               f"{ag.inicio:%d/%m %H:%M}"))
        return _agendamento(ag)


class Dia(BaseModel):
    data: str | None = None
    refazer: bool = False


@app.post("/api/distribuir")
async def distribuir(dados: Dia, u: Usuario = Depends(so_chefe)):
    return await asyncio.to_thread(escala.distribuir_dia, _dia(dados.data), u.id, dados.refazer)


@app.post("/api/confirmar-sugestoes")
async def confirmar_sugestoes(dados: Dia, u: Usuario = Depends(so_chefe)):
    dia = _dia(dados.data)
    ini = datetime.combine(dia, datetime.min.time())
    n = 0
    with sessao() as s:
        for ag in escala.agendamentos_do_periodo(s, ini, ini + timedelta(days=1)):
            for at in ag.atribuicoes:
                if at.estado == "sugerida":
                    at.estado, n = "confirmada", n + 1
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} confirmou {n} sugestão(ões) de {dia:%d/%m}"))
    return {"confirmadas": n}


# ------------------------------------------------------------------ disponibilidade
class Janela(BaseModel):
    dia_semana: int = Field(ge=0, le=6)
    inicio: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$")
    fim: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$")


class NovaExcecao(BaseModel):
    data: date
    disponivel: bool = False
    inicio: str = ""
    fim: str = ""
    motivo: str = ""


def _alvo(usuario_id: int | None, u: Usuario) -> int:
    if usuario_id and usuario_id != u.id:
        if u.papel != "chefe":
            raise HTTPException(403, "Você só pode mexer na sua disponibilidade.")
        return usuario_id
    return u.id


@app.get("/api/disponibilidade")
async def ver_disponibilidade(usuario_id: int | None = None, u: Usuario = Depends(usuario_atual)):
    alvo = _alvo(usuario_id, u)
    hoje = agora().date().isoformat()
    with sessao() as s:
        sem = s.scalars(select(DisponibilidadeSemanal).where(DisponibilidadeSemanal.usuario_id == alvo)
                        .order_by(DisponibilidadeSemanal.dia_semana, DisponibilidadeSemanal.inicio)).all()
        exc = s.scalars(select(Excecao).where(Excecao.usuario_id == alvo, Excecao.data >= hoje)
                        .order_by(Excecao.data, Excecao.inicio)).all()
        return {"usuario_id": alvo,
                "semanal": [{"dia_semana": j.dia_semana, "inicio": j.inicio, "fim": j.fim} for j in sem],
                "excecoes": [{"id": e.id, "data": e.data, "disponivel": e.disponivel, "inicio": e.inicio,
                              "fim": e.fim, "motivo": e.motivo} for e in exc]}


@app.put("/api/disponibilidade/semanal")
async def gravar_semanal(janelas: list[Janela], usuario_id: int | None = None,
                         u: Usuario = Depends(usuario_atual)):
    alvo = _alvo(usuario_id, u)
    for j in janelas:
        if j.fim <= j.inicio:
            raise HTTPException(400, "Em cada janela o fim precisa ser depois do início.")
    with sessao() as s:
        for j in s.scalars(select(DisponibilidadeSemanal).where(DisponibilidadeSemanal.usuario_id == alvo)):
            s.delete(j)
        for j in janelas:
            s.add(DisponibilidadeSemanal(usuario_id=alvo, **j.model_dump()))
    return {"ok": True}


@app.post("/api/disponibilidade/excecoes")
async def criar_excecao(dados: NovaExcecao, usuario_id: int | None = None, u: Usuario = Depends(usuario_atual)):
    alvo = _alvo(usuario_id, u)
    if bool(dados.inicio) != bool(dados.fim) or (dados.inicio and dados.fim <= dados.inicio):
        raise HTTPException(400, "Informe início e fim (ou nenhum, para o dia todo).")
    if dados.disponivel and not dados.inicio:
        raise HTTPException(400, "Para disponibilidade extra, informe o horário.")
    with sessao() as s:
        e = Excecao(usuario_id=alvo, data=dados.data.isoformat(), disponivel=dados.disponivel,
                    inicio=dados.inicio, fim=dados.fim, motivo=dados.motivo[:200])
        s.add(e)
        quem = s.get(Usuario, alvo)
        s.add(Historico(usuario_id=u.id, texto=(
            f"{quem.nome}: {'disponível extra' if dados.disponivel else 'indisponível'} em "
            f"{dados.data:%d/%m} {dados.inicio}–{dados.fim}".rstrip("–"))))
        s.flush()
        conflitos = []
        if not dados.disponivel:
            ini = datetime.combine(dados.data, datetime.min.time())
            q = (select(Atribuicao).join(Agendamento)
                 .where(Atribuicao.operador_id == alvo, Atribuicao.estado == "confirmada",
                        Agendamento.cancelado.is_(False),
                        Agendamento.inicio < ini + timedelta(days=1), Agendamento.fim > ini)
                 .order_by(Agendamento.inicio))
            for at in s.scalars(q):
                t = escala.turno_de(at.agendamento, at.turno or 1)
                if t and t.inicio.date() == dados.data and escala.imprevisto_da_atribuicao(s, at):
                    ag = at.agendamento
                    conflitos.append({"agendamento_id": ag.id, "sala": ag.sala_nome, "cliente": ag.cliente_nome,
                                      "inicio": t.inicio.isoformat(), "fim": t.fim.isoformat()})
                    s.add(Historico(usuario_id=u.id, texto=(
                        f"{quem.nome} lançou imprevisto sobre gravação confirmada: {ag.sala_nome} "
                        f"{t.inicio:%d/%m %H:%M}–{t.fim:%H:%M} ({ag.cliente_nome}) — precisa trocar")))
        return {"id": e.id, "conflitos": conflitos}


@app.delete("/api/disponibilidade/excecoes/{exc_id}")
async def apagar_excecao(exc_id: int, u: Usuario = Depends(usuario_atual)):
    with sessao() as s:
        e = s.get(Excecao, exc_id)
        if not e:
            raise HTTPException(404, "Não encontrada.")
        _alvo(e.usuario_id, u)
        s.delete(e)
    return {"ok": True}


# ------------------------------------------------------------------ equipe
# Login local: o chefe cadastra cada pessoa (login, senha inicial, papel) e pode redefinir senhas.
# Keycloak: pessoas e papéis vêm dos grupos; o chefe só ajusta nível, WhatsApp, se opera e se está ativo.
class EdicaoUsuario(BaseModel):
    nome: str | None = Field(None, min_length=1, max_length=120)
    papel: str | None = Field(None, pattern="^(chefe|operador)$")
    opera: bool | None = None
    nivel: int | None = Field(None, ge=1, le=3)
    telefone: str | None = Field(None, max_length=40)
    ativo: bool | None = None


class NovoUsuario(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    login: str = Field(max_length=60)
    senha: str = Field(max_length=128)
    papel: str = Field("operador", pattern="^(chefe|operador)$")
    nivel: int = Field(1, ge=1, le=3)
    telefone: str = Field("", max_length=40)
    email: str = Field("", max_length=200)
    opera: bool | None = None


class NovaSenha(BaseModel):
    senha: str = Field(max_length=128)
    login: str | None = Field(None, max_length=60)  # só para quem ainda não tem login


def _so_local():
    if AUTH_MODO != "local":
        raise HTTPException(400, "Com o BR Conecta, as pessoas e as senhas são gerenciadas no Keycloak.")


@app.post("/api/usuarios")
async def criar_usuario(dados: NovoUsuario, u: Usuario = Depends(so_chefe)):
    _so_local()
    try:
        login = auth.normalizar_login(dados.login)
        auth.validar_senha(dados.senha)
    except ValueError as e:
        raise HTTPException(400, str(e))
    import secrets
    with sessao() as s:
        if s.query(Usuario).filter_by(login=login).first():
            raise HTTPException(409, f"O login {login} já está em uso.")
        novo = Usuario(sub=f"local:{secrets.token_hex(8)}", nome=dados.nome.strip(), login=login,
                       senha_hash=await asyncio.to_thread(auth.hash_senha, dados.senha), papel=dados.papel,
                       nivel=dados.nivel, telefone=dados.telefone.strip(), email=dados.email.strip().lower(),
                       opera=dados.papel == "operador" if dados.opera is None else dados.opera)
        s.add(novo)
        s.flush()
        escala.disponibilidade_padrao(s, novo.id)
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} cadastrou {novo.nome} ({novo.papel}, login {login})"))
        return _usuario(novo)


@app.post("/api/usuarios/{uid}/senha")
async def redefinir_senha(uid: int, dados: NovaSenha, u: Usuario = Depends(so_chefe)):
    _so_local()
    try:
        auth.validar_senha(dados.senha)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with sessao() as s:
        alvo = s.get(Usuario, uid)
        if not alvo:
            raise HTTPException(404, "Usuário não encontrado.")
        if not alvo.login:
            if not dados.login:
                raise HTTPException(400, "Essa pessoa ainda não tem login: informe um.")
            try:
                login = auth.normalizar_login(dados.login)
            except ValueError as e:
                raise HTTPException(400, str(e))
            if s.query(Usuario).filter_by(login=login).first():
                raise HTTPException(409, f"O login {login} já está em uso.")
            alvo.login = login
        alvo.senha_hash = await asyncio.to_thread(auth.hash_senha, dados.senha)
        if alvo.id != u.id:
            auth.encerrar_sessoes(s, alvo.id)  # a pessoa precisa entrar de novo com a senha nova
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} redefiniu a senha de {alvo.nome}"))
    return {"ok": True}


@app.get("/api/usuarios")
async def listar_usuarios(u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        return [_usuario(x) for x in s.scalars(select(Usuario).order_by(  # admins sempre depois dos operadores
            Usuario.ativo.desc(), Usuario.papel == "chefe", Usuario.prioridade, Usuario.nome))]


class OrdemFila(BaseModel):
    ids: list[int]


@app.put("/api/equipe/ordem")
async def ordenar_fila(dados: OrdemFila, u: Usuario = Depends(so_chefe)):
    """Fila de prioridade: os ids na ordem pedida; quem não veio na lista mantém a ordem relativa, depois."""
    with sessao() as s:
        todos = s.scalars(select(Usuario).order_by(Usuario.prioridade, Usuario.nome)).all()
        por_id = {x.id: x for x in todos}
        pedidos = [por_id[i] for i in dict.fromkeys(dados.ids) if i in por_id]
        resto = [x for x in todos if x not in pedidos]
        # admins (que também operam) ficam sempre depois de todos os operadores
        pedidos = [x for x in pedidos if x.papel != "chefe"] + [x for x in pedidos if x.papel == "chefe"]
        resto = [x for x in resto if x.papel != "chefe"] + [x for x in resto if x.papel == "chefe"]
        for pos, x in enumerate(pedidos + resto, start=1):
            x.prioridade = pos
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} reordenou a fila de prioridade: "
                                               + ", ".join(x.nome for x in pedidos[:10])))
        return [_usuario(x) for x in pedidos + resto]


@app.patch("/api/usuarios/{uid}")
async def editar_usuario(uid: int, dados: EdicaoUsuario, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        alvo = s.get(Usuario, uid)
        if not alvo:
            raise HTTPException(404, "Usuário não encontrado.")
        if uid == u.id and dados.ativo is False:
            raise HTTPException(400, "Você não pode desativar o próprio acesso.")
        if (dados.papel is not None or dados.nome is not None) and AUTH_MODO != "local":
            raise HTTPException(400, "Com o BR Conecta, nome e papel vêm do Keycloak.")
        if uid == u.id and dados.papel == "operador":
            raise HTTPException(400, "Você não pode tirar o próprio papel de admin.")
        for k, v in dados.model_dump(exclude_none=True).items():
            setattr(alvo, k, v)
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} ajustou {alvo.nome}: "
                                               f"{', '.join(dados.model_dump(exclude_none=True))}"))
        return _usuario(alvo)


# ------------------------------------------------------------------ configurações e Conexa
@app.get("/api/config")
async def ver_config(u: Usuario = Depends(so_chefe)):
    return {**ajustes.todos_publicos(), "sync": conexa.estado, "distribuicao": escala.estado_automatico}


@app.put("/api/config")
async def gravar_config(dados: dict, u: Usuario = Depends(so_chefe)):
    if "modo_distribuicao" in dados and dados["modo_distribuicao"] not in ("sugestao", "automatico"):
        raise HTTPException(400, "Modo inválido.")
    if "teto_horas_dia" in dados:
        try:
            teto = float(str(dados["teto_horas_dia"]).replace(",", "."))
            if not math.isfinite(teto) or teto < 0 or 0 < teto < 1 or teto > 24:
                raise ValueError
        except ValueError:
            raise HTTPException(400, "Teto de horas por dia: 0 (desliga) ou entre 1 e 24.")
        dados["teto_horas_dia"] = f"{teto:g}"
    if "turno_max_horas" in dados:
        try:
            horas = float(str(dados["turno_max_horas"]).replace(",", "."))
            if not math.isfinite(horas) or horas < 0 or 0 < horas < 1:
                raise ValueError
        except ValueError:
            raise HTTPException(400, "Horas por turno: 0 (desliga o revezamento) ou pelo menos 1.")
        dados["turno_max_horas"] = f"{horas:g}"
    if "equilibrio_semana_horas" in dados:
        try:
            eq = float(str(dados["equilibrio_semana_horas"]).replace(",", "."))
            if not math.isfinite(eq) or eq < 0 or 0 < eq < 1 or eq > 60:
                raise ValueError
        except ValueError:
            raise HTTPException(400, "Equilíbrio na semana: 0 (desliga) ou entre 1 e 60 horas.")
        dados["equilibrio_semana_horas"] = f"{eq:g}"
    if "prazo_ciente_horas" in dados:
        try:
            ph = int(str(dados["prazo_ciente_horas"]).strip())
            if not 0 <= ph <= 168:
                raise ValueError
        except ValueError:
            raise HTTPException(400, "Prazo do ciente: de 0 (desliga) a 168 horas.")
        dados["prazo_ciente_horas"] = str(ph)
    if "checklist_itens" in dados:
        v = dados["checklist_itens"]
        linhas = v if isinstance(v, list) else str(v).splitlines()
        itens = [str(x).strip() for x in linhas if str(x).strip()]
        if not itens or len(itens) > 60 or any(len(x) > 400 for x in itens):
            raise HTTPException(400, "Checklist: de 1 a 60 itens, um por linha (até 400 caracteres cada).")
        dados["checklist_itens"] = itens
    for k in ("email_envio", "email_lembrete"):
        if k in dados and len(str(dados[k])) > 4000:
            raise HTTPException(400, "Texto de e-mail muito longo (até 4000 caracteres).")
    for k in ("sync_intervalo_min", "sync_dias", "folga_antes_min", "folga_depois_min", "turno_passagem_min"):
        if k in dados:
            try:
                if int(dados[k]) < 0:
                    raise ValueError
            except (TypeError, ValueError):
                raise HTTPException(400, f"{k} precisa ser um número inteiro ≥ 0.")
    horas = float(dados.get("turno_max_horas", ajustes.ler("turno_max_horas")) or 0)
    passagem = int(dados.get("turno_passagem_min", ajustes.ler_int("turno_passagem_min")))
    if horas and passagem * 2 >= horas * 60:
        raise HTTPException(400, "A passagem entre turnos precisa ser menor que metade do turno.")
    ajustes.gravar(dados)
    with sessao() as s:
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} alterou as configurações"))
        if {"turno_max_horas", "turno_passagem_min", "palavras_so_espaco", "palavras_bloqueio"} & dados.keys():
            hoje = datetime.combine(agora().date(), datetime.min.time())
            for ag in s.scalars(select(Agendamento).where(Agendamento.fim >= hoje)):
                if {"palavras_so_espaco", "palavras_bloqueio"} & dados.keys() and ag.origem == "conexa":
                    ag.sem_operador_motivo = conexa.classificar_sem_operador(ag.observacoes)
                escala.podar_turnos(s, ag, u.id)
    return ajustes.todos_publicos()


@app.post("/api/conexa/sincronizar")
async def sincronizar_agora(u: Usuario = Depends(so_chefe)):
    """Botão "Puxar do Conexa": sempre lê de novo (espera uma leitura em andamento) e sempre divide os próximos dias
    e trata as mudanças — mesmo com a divisão automática desligada ou o Conexa fora do ar (usa o que já tem)."""
    r = await conexa.sincronizar(esperar=True)
    try:
        dist = await asyncio.to_thread(distribuir_proximos_dias, u.id)
    except Exception as e:
        log.exception("erro na divisão pelo botão")
        escala.registrar_automatico(erro=f"{type(e).__name__}: {e}")
        r["erro_divisao"] = "A divisão falhou — veja os logs do servidor."
        return r
    escala.registrar_automatico(dist)
    r["atribuidos"] = sum(len(d["atribuidos"]) for d in dist)
    r["sem_operador"] = sum(len(d["sem_operador"]) for d in dist)
    return r


@app.get("/api/historico")
async def historico(u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        itens = s.scalars(select(Historico).order_by(Historico.id.desc()).limit(100)).all()
        return [{"quando": h.quando.isoformat(), "texto": h.texto} for h in itens]


@app.get("/health")
@app.get("/api/health")
async def health():
    # usado pelo healthcheck do deploy.sh (espera "status":"ok")
    return {"status": "ok"}


# ------------------------------------------------------------------ front-end
WEB = ROOT / "web"


@app.exception_handler(HTTPException)
async def erro_http(_req, exc: HTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


class _Estaticos(StaticFiles):
    """Sempre revalida (ETag): depois de um deploy, ninguém fica com a tela antiga em cache."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/static", _Estaticos(directory=WEB), name="static")


@app.get("/")
async def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
async def manifest():
    return FileResponse(WEB / "manifest.webmanifest", media_type="application/manifest+json")
