"""Disponibilidade dos operadores e distribuição automática das gravações.

Regras da sugestão (passo 8 do mapeamento: a disponibilidade é automática, o chefe decide):
- o operador precisa estar disponível de (início − preparação) até (fim + pós-gravação);
- não pode ter outra gravação que se sobreponha a essa janela;
- o nível dele precisa ser ≥ ao nível exigido pela gravação (lives/transmissões pedem mais);
- reserva mais longa que turno_max_horas vira turnos seguidos (sobrepostos turno_passagem_min para a
  passagem); cada turno tem seu operador e ninguém pega dois turnos seguidos (eles se sobrepõem);
- entre os aptos, ganha quem segue no mesmo estúdio logo antes/depois (menos troca de operador),
  depois quem tem menos horas no dia, quem tem o nível mais próximo do exigido (guarda os
  seniores para o que é difícil) e quem tem menos horas na semana.
"""
import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select

from . import ajustes
from .db import (Agendamento, Atribuicao, DisponibilidadeSemanal, Excecao, Historico, Saida, Usuario, foto_reserva,
                 agora, sessao)


def _hm(d: date, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    if h == 24:
        return datetime.combine(d, datetime.min.time()) + timedelta(days=1)
    return datetime.combine(d, datetime.min.time()).replace(hour=h, minute=m)


def _subtrair(janelas, ini, fim):
    out = []
    for a, b in janelas:
        if fim <= a or ini >= b:
            out.append((a, b))
            continue
        if a < ini:
            out.append((a, ini))
        if fim < b:
            out.append((fim, b))
    return out


def disponibilidade_padrao(s, usuario_id: int):
    """Seg–sex 07:30–22:30 (estúdio 8h–22h + preparação e pós-gravação); cada um ajusta depois."""
    for d in range(5):
        s.add(DisponibilidadeSemanal(usuario_id=usuario_id, dia_semana=d, inicio="07:30", fim="22:30"))


def janelas_do_dia(s, usuario_id: int, dia: date) -> list[tuple[datetime, datetime]]:
    """Janelas de disponibilidade: semana padrão, com as exceções do dia aplicadas por cima."""
    semanais = s.scalars(select(DisponibilidadeSemanal).where(
        DisponibilidadeSemanal.usuario_id == usuario_id,
        DisponibilidadeSemanal.dia_semana == dia.weekday())).all()
    janelas = [(_hm(dia, j.inicio), _hm(dia, j.fim)) for j in semanais]
    excecoes = s.scalars(select(Excecao).where(
        Excecao.usuario_id == usuario_id, Excecao.data == dia.isoformat())).all()
    for e in excecoes:
        if not e.disponivel:
            if not e.inicio:
                return []  # folga o dia todo
            janelas = _subtrair(janelas, _hm(dia, e.inicio), _hm(dia, e.fim))
    for e in excecoes:
        if e.disponivel and e.inicio:
            janelas.append((_hm(dia, e.inicio), _hm(dia, e.fim)))
    janelas.sort()
    unidas: list[tuple[datetime, datetime]] = []
    for a, b in janelas:
        if unidas and a <= unidas[-1][1]:
            unidas[-1] = (unidas[-1][0], max(b, unidas[-1][1]))
        else:
            unidas.append((a, b))
    return unidas


@dataclass(frozen=True)
class Turno:
    indice: int
    total: int
    inicio: datetime
    fim: datetime


def turnos(ag: Agendamento, max_min: int | None = None, passagem_min: int | None = None) -> list[Turno]:
    """Divide a reserva em turnos de tamanho parecido (múltiplos de 5 min); o último termina no fim da reserva."""
    if max_min is None:
        try:
            max_min = int(float(ajustes.ler("turno_max_horas").replace(",", ".")) * 60)
        except ValueError:
            max_min = 240
    if passagem_min is None:
        passagem_min = ajustes.ler_int("turno_passagem_min")
    dur = int((ag.fim - ag.inicio).total_seconds() // 60)
    if max_min <= 0 or dur <= max_min:
        return [Turno(1, 1, ag.inicio, ag.fim)]
    n = math.ceil(dur / max_min)
    base = timedelta(minutes=(dur // n) // 5 * 5)
    out = []
    for i in range(n):
        ini = ag.inicio + base * i
        out.append(Turno(i + 1, n, ini, ag.fim if i == n - 1 else ini + base + timedelta(minutes=passagem_min)))
    return out


def imprevisto(s, usuario_id: int, inicio: datetime, fim: datetime) -> str:
    """Texto do imprevisto (indisponibilidade lançada) que bate com o horário, ou "" se não houver."""
    for e in s.scalars(select(Excecao).where(Excecao.usuario_id == usuario_id, Excecao.disponivel.is_(False),
                                             Excecao.data == inicio.date().isoformat())):
        if e.inicio:
            if not (_hm(inicio.date(), e.inicio) < fim and inicio < _hm(inicio.date(), e.fim)):
                continue
            txt = f"indisponível das {e.inicio} às {e.fim}"
        else:
            txt = "indisponível o dia todo"
        return txt + (f" ({e.motivo})" if e.motivo else "")
    return ""


def imprevisto_da_atribuicao(s, at: Atribuicao) -> str:
    """Só vale para gravação confirmada e ativa: é a que o admin precisa trocar."""
    ag = at.agendamento
    if at.estado != "confirmada" or ag.cancelado:
        return ""
    t = turno_de(ag, at.turno or 1)
    return imprevisto(s, at.operador_id, t.inicio, t.fim) if t else ""


def turno_de(ag: Agendamento, indice: int) -> Turno | None:
    ts = turnos(ag)
    return ts[indice - 1] if 1 <= indice <= len(ts) else None


def _periodo(ini: datetime, fim: datetime) -> str:
    return f"{ini:%d/%m} {ini:%H:%M}–{fim:%H:%M}"


def mudancas(antes: dict, depois: dict) -> list[str]:
    """O que mudou entre o que a pessoa viu e a reserva agora (fotos de db.foto_reserva). Nunca cita a descrição."""
    if antes["cancelado"] and depois["cancelado"]:
        return []  # cancelada que ela já viu: o resto não importa mais
    if depois["cancelado"]:
        if depois.get("removida"):
            return ["A reserva não aparece mais no Conexa — confirme com o admin"]
        return ["Cancelada no Conexa" if depois.get("conexa", True) else "Cancelada pelo admin"]
    out = ["A reserva foi reativada"] if antes["cancelado"] else []
    hora = lambda f: f"{datetime.fromisoformat(f['inicio']):%d/%m %H:%M}–{datetime.fromisoformat(f['fim']):%H:%M}"  # noqa: E731
    if (antes["inicio"], antes["fim"]) != (depois["inicio"], depois["fim"]):
        out.append(f"Horário mudou: era {hora(antes)}, agora {hora(depois)}")
    if antes["sala"] != depois["sala"]:
        out.append(f"Estúdio mudou: era {antes['sala']}, agora {depois['sala']}")
    if antes["desc"] != depois["desc"]:
        out.append("A descrição da reserva mudou — leia de novo")
    return out


def aviso_de(at: Atribuicao) -> str:
    """Aviso ao operador: diferença entre o que ele confirmou/deu ciente e a reserva agora."""
    if at.estado != "confirmada" or not at.visto:
        return ""
    return " · ".join(mudancas(json.loads(at.visto), json.loads(foto_reserva(at.agendamento))))


def sair(s, at: Atribuicao, ag: Agendamento, motivo: str):
    """Quem estava confirmado e sai da gravação recebe um aviso próprio (fica até ele dar 'visto')."""
    if at.estado == "confirmada":
        s.add(Saida(usuario_id=at.operador_id, texto=(
            f"Você saiu de {ag.sala_nome} {ag.inicio:%d/%m %H:%M}–{ag.fim:%H:%M}: {motivo}")[:300]))


def podar_turnos(s, ag: Agendamento, usuario_id: int | None = None) -> int:
    """Remove atribuições que não valem mais: turno que deixou de existir (reserva encurtou ou o limite mudou)
    ou reserva que passou a não precisar de operador ("só espaço", bloqueio)."""
    if necessarios(ag) == 0 and ag.atribuicoes:
        nomes = ", ".join(at.operador.nome for at in ag.atribuicoes)
        for at in ag.atribuicoes:
            sair(s, at, ag, "a reserva não precisa mais de operador")
        ag.atribuicoes.clear()
        s.add(Historico(usuario_id=usuario_id, texto=(
            f"{ag.sala_nome} {ag.inicio:%d/%m %H:%M} não precisa mais de operador; saiu: {nomes}")))
        return 1
    total = len(turnos(ag))
    sobra = [at for at in ag.atribuicoes if (at.turno or 1) > total]
    for at in sobra:
        sair(s, at, ag, f"a reserva mudou e agora tem {total} turno(s)")
        ag.atribuicoes.remove(at)
        s.add(Historico(usuario_id=usuario_id, texto=(
            f"{at.operador.nome} saiu do turno {at.turno} de {ag.sala_nome} {ag.inicio:%d/%m %H:%M}: "
            f"a reserva agora tem {total} turno(s)")))
    return len(sobra)


@dataclass
class Situacao:
    """Fotografia de um dia para decidir/explicar a escala."""
    dia: date
    folga_antes: timedelta
    folga_depois: timedelta
    operadores: list[Usuario]
    janelas: dict[int, list] = field(default_factory=dict)
    ocupacao: dict[int, list] = field(default_factory=dict)  # operador → [(ini, fim, agendamento_id, sala, turno)]
    gravando: dict[int, list] = field(default_factory=dict)  # operador → [(ini, fim, agendamento_id, sala)] sem folgas
    minutos_semana: dict[int, int] = field(default_factory=dict)

    def janela_trabalho(self, ag: Agendamento, t: Turno | None = None):
        """Preparação só antes do 1º turno e pós-gravação só depois do último; no meio, a passagem."""
        t = t or Turno(1, 1, ag.inicio, ag.fim)
        return (t.inicio - (self.folga_antes if t.indice == 1 else timedelta()),
                t.fim + (self.folga_depois if t.indice == t.total else timedelta()))

    def outra_sala(self, op_id: int, ag: Agendamento, t: Turno | None = None) -> str:
        """Outra gravação em que a pessoa já está no mesmo horário de gravação (sem contar preparação).
        Regra fixa: ninguém opera duas salas ao mesmo tempo — nem o admin pode forçar."""
        t = t or turnos(ag)[0]
        for o_ini, o_fim, ag_id, sala in self.gravando.get(op_id, []):
            if ag_id != ag.id and sala != ag.sala_nome and o_ini < t.fim and t.inicio < o_fim:
                return f"já opera {sala} das {o_ini:%H:%M} às {o_fim:%H:%M}"
        return ""

    def motivo_inapto(self, op: Usuario, ag: Agendamento, t: Turno | None = None) -> str | None:
        t = t or turnos(ag)[0]
        ini, fim = self.janela_trabalho(ag, t)
        if op.nivel < ag.nivel_exigido:
            return f"nível {op.nivel} < {ag.nivel_exigido}"
        outra = self.outra_sala(op.id, ag, t)
        if outra:
            return outra
        if not any(a <= ini and fim <= b for a, b in self.janelas.get(op.id, [])):
            return "fora da disponibilidade"
        for o_ini, o_fim, ag_id, _, o_turno in self.ocupacao.get(op.id, []):
            if (ag_id, o_turno) != (ag.id, t.indice) and o_ini < fim and ini < o_fim:
                return "turno seguido na mesma gravação" if ag_id == ag.id else "já escalado no horário"
        return None

    def minutos_dia(self, op_id: int) -> int:
        return sum(int((f - i).total_seconds() // 60) for i, f, _, _, _ in self.ocupacao.get(op_id, []))

    def emendado(self, op_id: int, ag: Agendamento, t: Turno | None = None) -> bool:
        ini, fim = self.janela_trabalho(ag, t)
        for o_ini, o_fim, ag_id, sala, _ in self.ocupacao.get(op_id, []):
            if ag_id == ag.id:
                continue  # outro turno da mesma gravação não conta como "emendar"
            if sala == ag.sala_nome and (abs((o_fim - ini).total_seconds()) <= 3600 * 1.5
                                          or abs((fim - o_ini).total_seconds()) <= 3600 * 1.5):
                return True
        return False

    def ocupar(self, op_id: int, ag: Agendamento, t: Turno | None = None):
        t = t or turnos(ag)[0]
        ini, fim = self.janela_trabalho(ag, t)
        self.ocupacao.setdefault(op_id, []).append((ini, fim, ag.id, ag.sala_nome, t.indice))
        self.gravando.setdefault(op_id, []).append((t.inicio, t.fim, ag.id, ag.sala_nome))


def montar_situacao(s, dia: date, filtro=None) -> Situacao:
    """filtro(at) -> bool: quais escalações ocupam a agenda nesta fotografia (padrão: todas)."""
    ops = s.scalars(select(Usuario).where(Usuario.ativo.is_(True), Usuario.opera.is_(True))
                    .order_by(Usuario.nome)).all()
    sit = Situacao(dia, timedelta(minutes=ajustes.ler_int("folga_antes_min")),
                   timedelta(minutes=ajustes.ler_int("folga_depois_min")), list(ops))
    for op in ops:
        sit.janelas[op.id] = janelas_do_dia(s, op.id, dia)
    ini_dia = datetime.combine(dia, datetime.min.time())
    for ag in agendamentos_do_periodo(s, ini_dia, ini_dia + timedelta(days=1)):
        for at in ag.atribuicoes:
            t = turno_de(ag, at.turno or 1)
            if t and (filtro is None or filtro(at)):
                sit.ocupar(at.operador_id, ag, t)
    seg = ini_dia - timedelta(days=dia.weekday())
    for ag in agendamentos_do_periodo(s, seg, seg + timedelta(days=7)):
        for at in ag.atribuicoes:
            t = turno_de(ag, at.turno or 1)
            if t:
                sit.minutos_semana[at.operador_id] = sit.minutos_semana.get(at.operador_id, 0) + \
                    int((t.fim - t.inicio).total_seconds() // 60)
    return sit


def agendamentos_do_periodo(s, de: datetime, ate: datetime, incluir_cancelados=False):
    q = select(Agendamento).where(Agendamento.inicio >= de, Agendamento.inicio < ate)
    if not incluir_cancelados:
        q = q.where(Agendamento.cancelado.is_(False))
    return s.scalars(q.order_by(Agendamento.inicio, Agendamento.sala_nome)).all()


def necessarios(ag: Agendamento) -> int:
    """Quantos operadores a gravação pede: zero para 'só espaço' e bloqueio, salvo se o chefe forçou."""
    if ag.sem_operador_motivo and not ag.forcar_operador:
        return 0
    return ag.operadores_necessarios


def candidatos(sit: Situacao, ag: Agendamento, t: Turno | None = None) -> list[dict]:
    """Todos os operadores com a indicação de aptidão e a ordem de preferência (para um turno)."""
    t = t or turnos(ag)[0]
    teto = int(float(ajustes.ler("teto_horas_dia") or 0) * 60)
    j_ini, j_fim = sit.janela_trabalho(ag, t)
    dur = int((j_fim - j_ini).total_seconds() // 60)  # como em "h escaladas (com preparação)"
    out = []
    for op in sit.operadores:
        motivo = sit.motivo_inapto(op, ag, t)
        outras = sum(int((f - i).total_seconds() // 60) for i, f, ag_id, _, tr in sit.ocupacao.get(op.id, [])
                     if (ag_id, tr) != (ag.id, t.indice))  # a própria vaga não conta duas vezes
        if motivo is None and teto and outras + dur > teto:
            # ninguém é sobrecarregado pela distribuição; o admin ainda pode escalar à mão (com confirmação)
            motivo = f"passaria do teto de {teto / 60:g} h no dia"
        # operadores na ordem da fila; admins (que também operam) só depois de todos os operadores
        chave = (op.papel == "chefe", op.prioridade or 0, not sit.emendado(op.id, ag, t), sit.minutos_dia(op.id),
                 abs(op.nivel - ag.nivel_exigido), sit.minutos_semana.get(op.id, 0), op.nome)
        out.append({"op": op, "apto": motivo is None, "motivo": motivo or "", "chave": chave,
                    "outra_sala": sit.outra_sala(op.id, ag, t)})
    # equilíbrio na semana: quem já tem `faixa` horas a mais que o operador apto com menos horas passa a vez
    try:
        faixa = int(float(ajustes.ler("equilibrio_semana_horas") or 0) * 60)
    except ValueError:
        faixa = 0
    semana = [sit.minutos_semana.get(c["op"].id, 0) for c in out if c["apto"] and c["op"].papel != "chefe"]
    menor = min(semana, default=0)
    for c in out:
        a_frente = bool(faixa) and sit.minutos_semana.get(c["op"].id, 0) - menor >= faixa
        c["chave"] = c["chave"][:1] + (a_frente,) + c["chave"][1:]
    out.sort(key=lambda c: (not c["apto"], c["chave"]))
    return out


# última volta da divisão automática do servidor (mostrada em Configurações)
estado_automatico = {"ultima": None, "atribuidos": 0, "sem_operador": 0, "estado": "", "erro": ""}


def registrar_automatico(resultados: list[dict] | None = None, erro: str = ""):
    estado_automatico["ultima"] = agora().isoformat()
    estado_automatico["erro"] = erro
    if resultados is not None:
        estado_automatico["atribuidos"] = sum(len(r["atribuidos"]) for r in resultados)
        estado_automatico["sem_operador"] = sum(len(r["sem_operador"]) for r in resultados)
        estado_automatico["estado"] = resultados[0]["estado"] if resultados else ""


def distribuir_dia(dia: date, usuario_id: int | None = None, refazer_sugestoes=False) -> dict:
    """Preenche as gravações sem operador suficiente. Devolve o que foi atribuído e o que ficou sem ninguém."""
    modo = ajustes.ler("modo_distribuicao")
    estado = "confirmada" if modo == "automatico" else "sugerida"
    atribuidos, sem_operador = [], []
    with sessao() as s:
        ini_dia = datetime.combine(dia, datetime.min.time())
        ags = agendamentos_do_periodo(s, ini_dia, ini_dia + timedelta(days=1))
        for ag in ags:
            podar_turnos(s, ag, usuario_id)
        if not refazer_sugestoes:  # refazer tira todas as sugestões logo abaixo
            refazer_sugestoes_invalidas(s, ags, dia, usuario_id)
        if refazer_sugestoes:
            for ag in ags:
                for at in list(ag.atribuicoes):
                    if at.estado == "sugerida":
                        ag.atribuicoes.remove(at)
            s.flush()
        sit = montar_situacao(s, dia)
        # cada turno é uma vaga; mais difíceis primeiro (nível), depois pela hora
        pendentes = []
        for ag in ags:
            for t in turnos(ag):
                no_turno = [at for at in ag.atribuicoes if (at.turno or 1) == t.indice]
                if len(no_turno) < necessarios(ag):
                    pendentes.append((ag, t, necessarios(ag) - len(no_turno), {at.operador_id for at in no_turno}))
        pendentes.sort(key=lambda p: (-p[0].nivel_exigido, p[1].inicio))
        for ag, t, faltam, ja in pendentes:
            for c in candidatos(sit, ag, t):
                if faltam == 0:
                    break
                if not c["apto"] or c["op"].id in ja:
                    continue
                ag.atribuicoes.append(Atribuicao(operador_id=c["op"].id, estado=estado, origem="automatica",
                                                 turno=t.indice))
                sit.ocupar(c["op"].id, ag, t)
                sit.minutos_semana[c["op"].id] = sit.minutos_semana.get(c["op"].id, 0) + \
                    int((t.fim - t.inicio).total_seconds() // 60)
                atribuidos.append({"agendamento_id": ag.id, "operador": c["op"].nome, "turno": t.indice})
                faltam -= 1
            if faltam:
                sem_operador.append({"agendamento_id": ag.id, "sala": ag.sala_nome, "turno": t.indice,
                                     "inicio": t.inicio.isoformat(), "cliente": ag.cliente_nome})
        if atribuidos or sem_operador:
            s.add(Historico(usuario_id=usuario_id, texto=(
                f"Distribuição automática {dia:%d/%m}: {len(atribuidos)} atribuída(s) ({estado}), "
                f"{len(sem_operador)} sem operador disponível")))
    return {"atribuidos": atribuidos, "sem_operador": sem_operador, "estado": estado}


def _sugestao_automatica(at: Atribuicao) -> bool:
    return at.estado == "sugerida" and at.origem == "automatica"


def so_confirmadas(at: Atribuicao) -> bool:
    return at.estado == "confirmada"


def motivo_invalida(at: Atribuicao, sit: Situacao) -> str:
    """Por que uma escalação CONFIRMADA não vale mais ("" se vale). Só o que não é escolha do admin:
    duas salas ao mesmo tempo, pessoa desativada, turno que sumiu; nível e disponibilidade só para o que a
    divisão automática pôs (quando ela pôs, estava certo: se agora não está, algo mudou, ex. no Conexa).
    Não usa as folgas de preparação entre gravações: o admin pode emendar de propósito.
    `sit` deve ser montada só com confirmadas (montar_situacao(..., filtro=so_confirmadas))."""
    ag, op = at.agendamento, at.operador
    if not op.ativo:
        return "foi desativada na equipe"
    t = turno_de(ag, at.turno or 1)
    if not t:
        return "o turno não existe mais"
    outra = sit.outra_sala(op.id, ag, t)
    if outra:
        return outra
    if at.origem == "automatica":
        if op.nivel < ag.nivel_exigido:
            return f"nível {op.nivel} < {ag.nivel_exigido}"
        if op.id in sit.janelas:
            ini, fim = sit.janela_trabalho(ag, t)
            if not any(a <= ini and fim <= b for a, b in sit.janelas[op.id]):
                return "fora da disponibilidade"
    return ""


def refazer_sugestoes_invalidas(s, ags, dia: date, usuario_id: int | None = None) -> int:
    """Sugestões automáticas que deixaram de valer (ex.: o Conexa mudou o horário e a pessoa ficaria em duas
    salas) saem; a divisão logo em seguida põe o próximo da fila. Confirmadas não saem: vão para o painel.
    Confere em ordem de horário contra o que já está firme, então num conflito entre duas sugestões só a de
    depois sai."""
    sit = montar_situacao(s, dia, filtro=lambda at: not _sugestao_automatica(at))
    ids = {o.id for o in sit.operadores}
    sugestoes = []
    for ag in ags:
        for at in ag.atribuicoes:
            t = turno_de(ag, at.turno or 1)
            if _sugestao_automatica(at):
                sugestoes.append((t.inicio if t else ag.inicio, ag, at, t))
    saiu = 0
    for _, ag, at, t in sorted(sugestoes, key=lambda x: (x[0], x[1].id)):
        m = ("não está ativa na escala" if at.operador_id not in ids else
             "o turno não existe mais" if not t else sit.motivo_inapto(at.operador, ag, t))
        if m:
            ag.atribuicoes.remove(at)
            saiu += 1
            s.add(Historico(usuario_id=usuario_id, texto=(
                f"Sugestão de {at.operador.nome} em {ag.sala_nome} {ag.inicio:%d/%m %H:%M} saiu: {m}")[:500]))
        else:
            sit.ocupar(at.operador_id, ag, t)
    if saiu:
        s.flush()
    return saiu


def conflitos(s, ag: Agendamento, sit: Situacao) -> list[str]:
    """Avisos para o chefe sobre operadores já escalados (horário mudou, folga lançada etc.)."""
    avisos = []
    for at in ag.atribuicoes:
        op = next((o for o in sit.operadores if o.id == at.operador_id), None)
        if op is None:
            avisos.append(f"{at.operador.nome} não está ativo na escala")
            continue
        t = turno_de(ag, at.turno or 1)
        m = sit.motivo_inapto(op, ag, t) if t else "turno não existe mais"
        if m:
            avisos.append(f"{op.nome}{f' (turno {t.indice})' if t and t.total > 1 else ''}: {m}")
    return avisos
