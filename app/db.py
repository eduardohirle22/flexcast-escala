"""Modelos e sessão do banco (SQLite local ou Postgres na nuvem)."""
from datetime import datetime
from contextlib import contextmanager

from sqlalchemy import (Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
                        create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import DATABASE_URL

_kw = {"connect_args": {"check_same_thread": False}} if DATABASE_URL.startswith("sqlite") else {"pool_pre_ping": True}
# hide_parameters: um erro de banco não pode levar a descrição da reserva (contatos) para o log
engine = create_engine(DATABASE_URL, hide_parameters=True, **_kw)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _fk_on(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def agora() -> datetime:
    from .config import TZ
    return datetime.now(TZ).replace(tzinfo=None, microsecond=0)


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    sub: Mapped[str] = mapped_column(String(80), unique=True, index=True)  # Keycloak; "local:..." no login local
    # login local (AUTH_MODO=local): o chefe define login e senha; guardamos só o hash PBKDF2
    login: Mapped[str | None] = mapped_column(String(60), nullable=True)
    senha_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    nome: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200), default="")
    # vem das roles do Keycloak a cada login (escala:chefe / escala:operador)
    papel: Mapped[str] = mapped_column(String(20), default="operador")  # chefe | operador
    opera: Mapped[bool] = mapped_column(Boolean, default=True)  # entra na escala (o chefe também pode operar)
    nivel: Mapped[int] = mapped_column(Integer, default=1)  # 1 iniciante · 2 pleno · 3 sênior
    telefone: Mapped[str] = mapped_column(String(40), default="")
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    # fila do admin: 1 = primeiro a receber gravações; quem entra vai para o fim
    prioridade: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # foto de perfil como data URL (o navegador já manda reduzida, 256x256); vazio = só as iniciais
    foto: Mapped[str] = mapped_column(Text, default="", server_default="")


class DisponibilidadeSemanal(Base):
    """Janela fixa da semana (ex.: seg 08:00–14:00)."""
    __tablename__ = "disponibilidade_semanal"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    dia_semana: Mapped[int] = mapped_column(Integer)  # 0 = segunda … 6 = domingo
    inicio: Mapped[str] = mapped_column(String(5))  # HH:MM
    fim: Mapped[str] = mapped_column(String(5))


class Excecao(Base):
    """Exceção de um dia: folga/indisponível (o dia todo ou um horário) ou disponibilidade extra."""
    __tablename__ = "excecoes"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    data: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD
    disponivel: Mapped[bool] = mapped_column(Boolean, default=False)
    inicio: Mapped[str] = mapped_column(String(5), default="")  # vazio = dia todo
    fim: Mapped[str] = mapped_column(String(5), default="")
    motivo: Mapped[str] = mapped_column(String(200), default="")


class Agendamento(Base):
    __tablename__ = "agendamentos"
    id: Mapped[int] = mapped_column(primary_key=True)
    origem: Mapped[str] = mapped_column(String(20), default="manual")  # conexa | manual
    conexa_id: Mapped[int | None] = mapped_column(Integer, unique=True, nullable=True)
    sala_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sala_nome: Mapped[str] = mapped_column(String(120), default="")
    cliente_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cliente_nome: Mapped[str] = mapped_column(String(200), default="")
    inicio: Mapped[datetime] = mapped_column(DateTime, index=True)  # horário local do estúdio
    fim: Mapped[datetime] = mapped_column(DateTime)
    status_conexa: Mapped[str] = mapped_column(String(40), default="")
    cancelado: Mapped[bool] = mapped_column(Boolean, default=False)
    tipo: Mapped[str] = mapped_column(String(80), default="")
    pessoas: Mapped[str] = mapped_column(String(120), default="")
    observacoes: Mapped[str] = mapped_column(Text, default="")  # descrição da reserva, íntegra (ADR-008)
    visitantes: Mapped[str] = mapped_column(Text, default="")
    nivel_exigido: Mapped[int] = mapped_column(Integer, default=1)
    nivel_manual: Mapped[bool] = mapped_column(Boolean, default=False)  # chefe fixou o nível
    operadores_necessarios: Mapped[int] = mapped_column(Integer, default=1)
    # "" = gravação normal · "espaco" = só aluguel da sala · "bloqueio" = ausência da equipe (sem operador)
    sem_operador_motivo: Mapped[str] = mapped_column(String(20), default="")
    forcar_operador: Mapped[bool] = mapped_column(Boolean, default=False)  # chefe anulou o "sem operador"
    nota_chefe: Mapped[str] = mapped_column(Text, default="")
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)

    atribuicoes: Mapped[list["Atribuicao"]] = relationship(
        back_populates="agendamento", cascade="all, delete-orphan", lazy="selectin")
    checklist: Mapped["Checklist | None"] = relationship(cascade="all, delete-orphan", lazy="selectin",
                                                         uselist=False)


class Atribuicao(Base):
    __tablename__ = "atribuicoes"
    # a mesma pessoa pode ter dois turnos não seguidos da mesma gravação (ex.: 1 e 3)
    __table_args__ = (UniqueConstraint("agendamento_id", "operador_id", "turno", name="uq_atribuicao_turno"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    agendamento_id: Mapped[int] = mapped_column(ForeignKey("agendamentos.id", ondelete="CASCADE"), index=True)
    operador_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    estado: Mapped[str] = mapped_column(String(20), default="sugerida")  # sugerida | confirmada
    turno: Mapped[int] = mapped_column(Integer, default=1)  # 1..n quando a reserva é dividida em turnos
    origem: Mapped[str] = mapped_column(String(20), default="manual")  # automatica | manual
    ciente_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # quando o ciente foi pedido (ao confirmar): o prazo para "Estou ciente" conta daqui (app/ciente.py)
    ciente_pedido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    aviso: Mapped[str] = mapped_column(String(300), default="", server_default="")  # (não usado; versão anterior)
    # como a reserva estava quando a pessoa confirmou/deu ciente (JSON); o aviso é a diferença para agora
    visto: Mapped[str] = mapped_column(Text, default="", server_default="")

    agendamento: Mapped[Agendamento] = relationship(back_populates="atribuicoes")
    operador: Mapped[Usuario] = relationship(lazy="joined")


class Cliente(Base):
    """Cache de nomes de clientes do Conexa (evita estourar o limite de 60 req/min)."""
    __tablename__ = "clientes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    nome: Mapped[str] = mapped_column(String(200), default="")
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class Sessao(Base):
    """Sessão do app depois do login no Keycloak. O cookie guarda só o id; aqui fica o hash dele."""
    __tablename__ = "sessoes"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 do id do cookie
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    id_token: Mapped[str] = mapped_column(Text, default="")  # para o logout no Keycloak
    expira_em: Mapped[datetime] = mapped_column(DateTime, index=True)


class Ajuste(Base):
    __tablename__ = "ajustes"
    chave: Mapped[str] = mapped_column(String(80), primary_key=True)
    valor: Mapped[str] = mapped_column(Text, default="")


class Saida(Base):
    """Aviso para quem saiu de uma gravação (turno sumiu, virou "só espaço", admin trocou ou apagou)."""
    __tablename__ = "saidas"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    texto: Mapped[str] = mapped_column(String(300))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    visto_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


def foto_reserva(ag) -> str:
    """O que importa ao operador, para comparar depois; a descrição entra só como hash (nunca o texto)."""
    import hashlib
    import json
    return json.dumps({"inicio": ag.inicio.isoformat(), "fim": ag.fim.isoformat(), "sala": ag.sala_nome or "",
                       "desc": hashlib.sha256((ag.observacoes or "").encode()).hexdigest()[:16],
                       "cancelado": bool(ag.cancelado), "removida": ag.status_conexa == "removida",
                       "conexa": ag.origem == "conexa"})


@event.listens_for(SessionLocal, "before_flush")
def _registra_visto(sessao_, _ctx, _inst):
    # ao confirmar (por qualquer caminho), guarda como a reserva estava: base dos avisos futuros
    for obj in list(sessao_.new) + list(sessao_.dirty):
        if isinstance(obj, Atribuicao) and obj.estado == "confirmada" and not obj.visto and obj.agendamento:
            obj.visto = foto_reserva(obj.agendamento)
        if isinstance(obj, Atribuicao) and obj.estado == "confirmada" and obj.ciente_pedido_em is None:
            obj.ciente_pedido_em = agora()


class Checklist(Base):
    """Checklist do trabalho de uma gravação (um por gravação, preenchido pelos operadores escalados).
    Os links (storage/Drive) são do cliente: só admins e o operador escalado veem; nunca em log/histórico."""
    __tablename__ = "checklists"
    id: Mapped[int] = mapped_column(primary_key=True)
    agendamento_id: Mapped[int] = mapped_column(ForeignKey("agendamentos.id", ondelete="CASCADE"), unique=True)
    itens: Mapped[str] = mapped_column(Text, default="[]")  # JSON: cópia dos itens de Configurações
    marcas: Mapped[str] = mapped_column(Text, default="{}")  # JSON: {"índice": {"por", "por_id", "em"}}
    link_storage: Mapped[str] = mapped_column(String(500), default="")
    link_drive: Mapped[str] = mapped_column(String(500), default="")
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    concluido_por: Mapped[str] = mapped_column(String(120), default="")


class Historico(Base):
    __tablename__ = "historico"
    id: Mapped[int] = mapped_column(primary_key=True)
    quando: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    texto: Mapped[str] = mapped_column(Text)


def criar_tabelas():
    Base.metadata.create_all(engine)
    _migrar()


@event.listens_for(Usuario, "before_insert")
def _fim_da_fila(_mapper, conexao, alvo):
    if not alvo.prioridade:
        from sqlalchemy import func, select as _select
        alvo.prioridade = (conexao.execute(_select(func.max(Usuario.prioridade))).scalar() or 0) + 1


def _migrar():
    """Migrações aditivas em bancos que já existiam (create_all não altera tabelas)."""
    from sqlalchemy import inspect, text
    colunas = {c["name"] for c in inspect(engine).get_columns("usuarios")}
    col_ag = {c["name"] for c in inspect(engine).get_columns("agendamentos")}
    col_at = {c["name"] for c in inspect(engine).get_columns("atribuicoes")}
    with engine.begin() as con:
        if "prioridade" not in colunas:  # fila começa na ordem de cadastro
            con.execute(text("ALTER TABLE usuarios ADD COLUMN prioridade INTEGER DEFAULT 0"))
            con.execute(text("UPDATE usuarios SET prioridade = id"))
        if "visto" not in col_at:
            con.execute(text("ALTER TABLE atribuicoes ADD COLUMN visto TEXT DEFAULT ''"))
        if "aviso" not in col_at:
            con.execute(text("ALTER TABLE atribuicoes ADD COLUMN aviso VARCHAR(300) DEFAULT ''"))
        if "ciente_pedido_em" not in col_at:
            # quem já estava confirmado ganha o prazo a partir de agora (ninguém começa atrasado)
            con.execute(text("ALTER TABLE atribuicoes ADD COLUMN ciente_pedido_em TIMESTAMP"))
            con.execute(text("UPDATE atribuicoes SET ciente_pedido_em = :agora WHERE estado = 'confirmada'"),
                        {"agora": agora()})
        if "turno" not in col_at:
            con.execute(text("ALTER TABLE atribuicoes ADD COLUMN turno INTEGER DEFAULT 1"))
        if "sem_operador_motivo" not in col_ag:
            con.execute(text("ALTER TABLE agendamentos ADD COLUMN sem_operador_motivo VARCHAR(20) DEFAULT ''"))
        if "visitantes" not in col_ag:
            con.execute(text("ALTER TABLE agendamentos ADD COLUMN visitantes TEXT DEFAULT ''"))
        if "forcar_operador" not in col_ag:
            con.execute(text("ALTER TABLE agendamentos ADD COLUMN forcar_operador BOOLEAN DEFAULT FALSE"))
        if "foto" not in colunas:
            con.execute(text("ALTER TABLE usuarios ADD COLUMN foto TEXT DEFAULT ''"))
        if "login" not in colunas:
            con.execute(text("ALTER TABLE usuarios ADD COLUMN login VARCHAR(60)"))
        if "senha_hash" not in colunas:
            con.execute(text("ALTER TABLE usuarios ADD COLUMN senha_hash VARCHAR(200)"))
        con.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_usuarios_login ON usuarios (login)"))
    _migrar_unicidade_por_turno()


def _migrar_unicidade_por_turno():
    """Bancos antigos: a unicidade (agendamento, operador) vira (agendamento, operador, turno)."""
    from sqlalchemy import inspect, text
    ins = inspect(engine)
    antiga = [u for u in ins.get_unique_constraints("atribuicoes")
              if set(u["column_names"]) == {"agendamento_id", "operador_id"}]
    if not antiga:
        return
    with engine.begin() as con:
        if engine.dialect.name != "sqlite":
            for u in antiga:
                con.execute(text(f'ALTER TABLE atribuicoes DROP CONSTRAINT "{u["name"]}"'))
            con.execute(text("ALTER TABLE atribuicoes ADD CONSTRAINT uq_atribuicao_turno "
                             "UNIQUE (agendamento_id, operador_id, turno)"))
            return
        # SQLite não altera restrições: recria a tabela e copia os dados
        colunas = [c["name"] for c in ins.get_columns("atribuicoes")]
        for idx in ins.get_indexes("atribuicoes"):
            con.execute(text(f'DROP INDEX IF EXISTS "{idx["name"]}"'))
        con.execute(text("ALTER TABLE atribuicoes RENAME TO atribuicoes_antiga"))
        Atribuicao.__table__.create(con)
        comuns = ", ".join(c for c in colunas if c in Atribuicao.__table__.c)
        con.execute(text(f"INSERT INTO atribuicoes ({comuns}) SELECT {comuns} FROM atribuicoes_antiga"))
        con.execute(text("DROP TABLE atribuicoes_antiga"))


@contextmanager
def sessao():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
