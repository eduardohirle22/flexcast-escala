"""FlexCast Escala — agenda dos estúdios (Conexa) e escala dos operadores."""
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import ajustes, conexa, escala
from .auth import (COOKIE, checar_limite, confere_senha, gerar_token, hash_senha, registrar_falha,
                   so_chefe, usuario_atual)
from .config import (ADMIN_EMAIL, ADMIN_NOME, ADMIN_SENHA, COOKIE_SECURE, ROOT, SESSION_DAYS,
                     SYNC_DESLIGADO)
from .db import (Agendamento, Atribuicao, DisponibilidadeSemanal, Excecao, Historico, Usuario, agora,
                 criar_tabelas, sessao)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("escala")


# ------------------------------------------------------------------ inicialização
def _primeiro_chefe():
    with sessao() as s:
        if s.scalar(select(func.count(Usuario.id))):
            return
        if not (ADMIN_EMAIL and ADMIN_SENHA):
            log.warning("Banco vazio: defina ADMIN_EMAIL e ADMIN_SENHA para criar o primeiro acesso.")
            return
        s.add(Usuario(nome=ADMIN_NOME, email=ADMIN_EMAIL.lower(), senha_hash=hash_senha(ADMIN_SENHA),
                      papel="chefe", nivel=3, opera=True))
        log.info("Primeiro acesso criado para %s", ADMIN_EMAIL)


async def ciclo_sincronizacao():
    await asyncio.sleep(3)
    while True:
        try:
            if ajustes.ler("conexa_base_url") and ajustes.ler("conexa_token"):
                r = await conexa.sincronizar()
                if r.get("ok") and ajustes.ler("distribuir_ao_sincronizar") == "1":
                    await asyncio.to_thread(distribuir_proximos_dias)
        except Exception:  # o ciclo nunca pode morrer
            log.exception("erro no ciclo de sincronização")
        await asyncio.sleep(max(2, ajustes.ler_int("sync_intervalo_min")) * 60)


def distribuir_proximos_dias(usuario_id=None):
    hoje = agora().date()
    out = []
    for i in range(ajustes.ler_int("sync_dias") + 1):
        r = escala.distribuir_dia(hoje + timedelta(days=i), usuario_id)
        out.append(r)
    return out


@asynccontextmanager
async def ciclo_de_vida(_app):
    criar_tabelas()
    _primeiro_chefe()
    tarefa = None if SYNC_DESLIGADO else asyncio.create_task(ciclo_sincronizacao())
    yield
    if tarefa:
        tarefa.cancel()


app = FastAPI(title="FlexCast Escala", lifespan=ciclo_de_vida)


@app.middleware("http")
async def cabecalhos(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ------------------------------------------------------------------ serialização
def _usuario(u: Usuario) -> dict:
    return {"id": u.id, "nome": u.nome, "email": u.email, "papel": u.papel, "opera": u.opera,
            "nivel": u.nivel, "telefone": u.telefone, "ativo": u.ativo}


def _agendamento(ag: Agendamento, sit: escala.Situacao | None = None, s=None) -> dict:
    d = {
        "id": ag.id, "origem": ag.origem, "conexa_id": ag.conexa_id, "sala": ag.sala_nome,
        "sala_id": ag.sala_id, "cliente": ag.cliente_nome, "inicio": ag.inicio.isoformat(),
        "fim": ag.fim.isoformat(), "status_conexa": ag.status_conexa, "cancelado": ag.cancelado,
        "tipo": ag.tipo, "pessoas": ag.pessoas, "observacoes": ag.observacoes,
        "nivel_exigido": ag.nivel_exigido, "operadores_necessarios": ag.operadores_necessarios,
        "nota_chefe": ag.nota_chefe,
        "atribuicoes": [{"id": at.id, "operador_id": at.operador_id, "operador": at.operador.nome,
                         "telefone": at.operador.telefone, "estado": at.estado, "origem": at.origem,
                         "ciente": at.ciente_em.isoformat() if at.ciente_em else None}
                        for at in ag.atribuicoes],
    }
    if sit is not None:
        d["candidatos"] = [{"id": c["op"].id, "nome": c["op"].nome, "nivel": c["op"].nivel,
                            "apto": c["apto"], "motivo": c["motivo"]} for c in escala.candidatos(sit, ag)]
        d["avisos"] = escala.conflitos(s, ag, sit)
    return d


def _dia(valor: str | None) -> date:
    try:
        return date.fromisoformat(valor) if valor else agora().date()
    except ValueError:
        raise HTTPException(400, "Data inválida (use AAAA-MM-DD).")


# ------------------------------------------------------------------ login
class Login(BaseModel):
    email: str
    senha: str


@app.post("/api/login")
async def login(dados: Login, request: Request, response: Response):
    chave = f"{dados.email.lower()}|{request.client.host if request.client else ''}"
    checar_limite(chave)
    with sessao() as s:
        u = s.scalar(select(Usuario).where(Usuario.email == dados.email.strip().lower()))
        if not u or not u.ativo or not confere_senha(dados.senha, u.senha_hash):
            registrar_falha(chave)
            raise HTTPException(401, "E-mail ou senha incorretos.")
        token = gerar_token(u)
        info = _usuario(u)
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                        secure=COOKIE_SECURE, samesite="lax")
    return info


@app.post("/api/logout")
async def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
async def me(u: Usuario = Depends(usuario_atual)):
    return _usuario(u)


class TrocaSenha(BaseModel):
    atual: str
    nova: str = Field(min_length=8)


@app.post("/api/me/senha")
async def trocar_senha(dados: TrocaSenha, response: Response, u: Usuario = Depends(usuario_atual)):
    with sessao() as s:
        db_u = s.get(Usuario, u.id)
        if not confere_senha(dados.atual, db_u.senha_hash):
            raise HTTPException(400, "Senha atual incorreta.")
        db_u.senha_hash = hash_senha(dados.nova)
        token = gerar_token(db_u)
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                        secure=COOKIE_SECURE, samesite="lax")
    return {"ok": True}


# ------------------------------------------------------------------ agenda
@app.get("/api/agenda")
async def agenda(data: str | None = None, u: Usuario = Depends(usuario_atual)):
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
        return {"agendamentos": [_agendamento(ag) for ag in s.scalars(q).unique()]}


class Ciente(BaseModel):
    agendamento_id: int


@app.post("/api/minha-escala/ciente")
async def marcar_ciente(dados: Ciente, u: Usuario = Depends(usuario_atual)):
    with sessao() as s:
        at = s.scalar(select(Atribuicao).where(Atribuicao.agendamento_id == dados.agendamento_id,
                                               Atribuicao.operador_id == u.id))
        if not at:
            raise HTTPException(404, "Você não está escalado nessa gravação.")
        at.ciente_em = agora()
    return {"ok": True}


class NovoAgendamento(BaseModel):
    sala: str
    cliente: str = ""
    inicio: datetime
    fim: datetime
    tipo: str = ""
    pessoas: str = ""
    observacoes: str = ""


class EdicaoAgendamento(BaseModel):
    nivel_exigido: int | None = Field(None, ge=1, le=3)
    operadores_necessarios: int | None = Field(None, ge=1, le=4)
    nota_chefe: str | None = None
    # só para os lançados à mão
    sala: str | None = None
    cliente: str | None = None
    inicio: datetime | None = None
    fim: datetime | None = None
    tipo: str | None = None
    cancelado: bool | None = None


@app.post("/api/agendamentos")
async def criar_agendamento(dados: NovoAgendamento, u: Usuario = Depends(so_chefe)):
    """Gravação fora do Conexa (evento do prédio, demanda interna, gravação externa)."""
    if dados.fim <= dados.inicio:
        raise HTTPException(400, "O fim precisa ser depois do início.")
    with sessao() as s:
        ag = Agendamento(origem="manual", sala_nome=dados.sala, cliente_nome=dados.cliente,
                         inicio=dados.inicio.replace(tzinfo=None), fim=dados.fim.replace(tzinfo=None),
                         tipo=dados.tipo, pessoas=dados.pessoas, observacoes=dados.observacoes)
        ag.nivel_exigido = conexa.nivel_para_tipo(ag.tipo, ag.sala_nome)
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
        manuais = {"sala": "sala_nome", "cliente": "cliente_nome", "inicio": "inicio", "fim": "fim",
                   "tipo": "tipo", "cancelado": "cancelado"}
        for campo, col in manuais.items():
            v = getattr(dados, campo)
            if v is None:
                continue
            if ag.origem != "manual":
                raise HTTPException(400, "Dados de reservas do Conexa são alterados no Conexa.")
            setattr(ag, col, v.replace(tzinfo=None) if isinstance(v, datetime) else v)
        return _agendamento(ag)


@app.delete("/api/agendamentos/{ag_id}")
async def apagar_agendamento(ag_id: int, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        ag = s.get(Agendamento, ag_id)
        if not ag:
            raise HTTPException(404, "Agendamento não encontrado.")
        if ag.origem != "manual":
            raise HTTPException(400, "Reservas do Conexa são canceladas no Conexa.")
        s.delete(ag)
    return {"ok": True}


class DefinirOperadores(BaseModel):
    operador_ids: list[int]
    estado: str = Field("confirmada", pattern="^(sugerida|confirmada)$")


@app.put("/api/agendamentos/{ag_id}/operadores")
async def definir_operadores(ag_id: int, dados: DefinirOperadores, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        ag = s.get(Agendamento, ag_id)
        if not ag:
            raise HTTPException(404, "Agendamento não encontrado.")
        atuais = {at.operador_id: at for at in ag.atribuicoes}
        for op_id, at in atuais.items():
            if op_id not in dados.operador_ids:
                ag.atribuicoes.remove(at)
        for op_id in dados.operador_ids:
            if not s.get(Usuario, op_id):
                raise HTTPException(400, f"Operador {op_id} não existe.")
            if op_id in atuais:
                if atuais[op_id].estado != dados.estado:
                    atuais[op_id].estado = dados.estado
            else:
                ag.atribuicoes.append(Atribuicao(operador_id=op_id, estado=dados.estado, origem="manual"))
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
        return {"id": e.id}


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
class NovoUsuario(BaseModel):
    nome: str = Field(min_length=2)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    senha: str = Field(min_length=8)
    papel: str = Field("operador", pattern="^(chefe|operador)$")
    opera: bool = True
    nivel: int = Field(1, ge=1, le=3)
    telefone: str = ""


class EdicaoUsuario(BaseModel):
    nome: str | None = None
    email: str | None = Field(None, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    senha: str | None = Field(None, min_length=8)
    papel: str | None = Field(None, pattern="^(chefe|operador)$")
    opera: bool | None = None
    nivel: int | None = Field(None, ge=1, le=3)
    telefone: str | None = None
    ativo: bool | None = None


@app.get("/api/usuarios")
async def listar_usuarios(u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        return [_usuario(x) for x in s.scalars(select(Usuario).order_by(Usuario.ativo.desc(), Usuario.nome))]


@app.post("/api/usuarios")
async def criar_usuario(dados: NovoUsuario, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        email = dados.email.strip().lower()
        if s.scalar(select(Usuario).where(Usuario.email == email)):
            raise HTTPException(400, "Já existe alguém com esse e-mail.")
        novo = Usuario(nome=dados.nome.strip(), email=email, senha_hash=hash_senha(dados.senha),
                       papel=dados.papel, opera=dados.opera, nivel=dados.nivel, telefone=dados.telefone)
        s.add(novo)
        s.flush()
        # padrão: seg–sex 07:30–22:30 (estúdio funciona 8h–22h + preparação e pós-gravação); cada um ajusta depois
        for d in range(5):
            s.add(DisponibilidadeSemanal(usuario_id=novo.id, dia_semana=d, inicio="07:30", fim="22:30"))
        return _usuario(novo)


@app.patch("/api/usuarios/{uid}")
async def editar_usuario(uid: int, dados: EdicaoUsuario, u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        alvo = s.get(Usuario, uid)
        if not alvo:
            raise HTTPException(404, "Usuário não encontrado.")
        if uid == u.id and (dados.ativo is False or dados.papel == "operador"):
            raise HTTPException(400, "Você não pode tirar o próprio acesso de chefe.")
        for k, v in dados.model_dump(exclude_none=True).items():
            if k == "senha":
                alvo.senha_hash = hash_senha(v)
            elif k == "email":
                alvo.email = v.strip().lower()
            else:
                setattr(alvo, k, v)
        return _usuario(alvo)


# ------------------------------------------------------------------ configurações e Conexa
@app.get("/api/config")
async def ver_config(u: Usuario = Depends(so_chefe)):
    return ajustes.todos_publicos()


@app.put("/api/config")
async def gravar_config(dados: dict, u: Usuario = Depends(so_chefe)):
    if "modo_distribuicao" in dados and dados["modo_distribuicao"] not in ("sugestao", "automatico"):
        raise HTTPException(400, "Modo inválido.")
    for k in ("sync_intervalo_min", "sync_dias", "folga_antes_min", "folga_depois_min"):
        if k in dados:
            try:
                if int(dados[k]) < 0:
                    raise ValueError
            except (TypeError, ValueError):
                raise HTTPException(400, f"{k} precisa ser um número inteiro ≥ 0.")
    ajustes.gravar(dados)
    with sessao() as s:
        s.add(Historico(usuario_id=u.id, texto=f"{u.nome} alterou as configurações"))
    return ajustes.todos_publicos()


@app.post("/api/conexa/sincronizar")
async def sincronizar_agora(u: Usuario = Depends(so_chefe)):
    r = await conexa.sincronizar()
    if r.get("ok") and ajustes.ler("distribuir_ao_sincronizar") == "1":
        dist = await asyncio.to_thread(distribuir_proximos_dias, u.id)
        r["atribuidos"] = sum(len(d["atribuidos"]) for d in dist)
        r["sem_operador"] = sum(len(d["sem_operador"]) for d in dist)
    return r


@app.get("/api/historico")
async def historico(u: Usuario = Depends(so_chefe)):
    with sessao() as s:
        itens = s.scalars(select(Historico).order_by(Historico.id.desc()).limit(100)).all()
        return [{"quando": h.quando.isoformat(), "texto": h.texto} for h in itens]


@app.get("/api/health")
async def health():
    return {"ok": True}


# ------------------------------------------------------------------ front-end
WEB = ROOT / "web"


@app.exception_handler(HTTPException)
async def erro_http(_req, exc: HTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/")
async def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
async def manifest():
    return FileResponse(WEB / "manifest.webmanifest", media_type="application/manifest+json")
