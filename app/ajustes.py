"""Ajustes operacionais editáveis pelo chefe (guardados no banco). Segredos NÃO ficam aqui: vêm do ambiente."""
import json

from .config import (CONEXA_BASE_URL, CONEXA_FONTE, CONEXA_TOKEN, GWAPI_BASE_URL, GWAPI_CLIENT, GWAPI_OP_CLIENTE,
                     GWAPI_OP_RESERVAS, GWAPI_SECRET_HEX, MODO_DISTRIBUICAO)
from .db import Ajuste, sessao

PADROES: dict[str, str] = {
    # IDs das salas do Conexa que viram gravação (Studio MesaCast, HexaCast, Flex e Sala Panorama).
    # O grant do gwapi já restringe; aqui é a segunda barreira.
    "conexa_salas": "2138,2139,2140,2130",
    "sync_intervalo_min": "10",
    "sync_dias": "14",
    # sugestao: o app sugere e o chefe confirma · automatico: já entra confirmado
    # (padrão vem de MODO_DISTRIBUICAO no .env; no servidor da BR.Offices, automatico)
    "modo_distribuicao": MODO_DISTRIBUICAO,
    # o servidor divide sozinho os próximos dias a cada ciclo (mesmo se o Conexa não responder)
    "distribuir_ao_sincronizar": "1",
    # preparação da sala antes e limpeza de disco/upload depois (Figura 2 do mapeamento)
    "folga_antes_min": "30",
    "folga_depois_min": "30",
    # palavra no "TIPO:" das observações do Conexa → nível mínimo do operador
    "niveis_por_tipo": json.dumps({"live": 2, "transmiss": 2, "vertical": 2, "externa": 3}),
    # palavras na descrição da reserva que dispensam operador (vírgula separa; sem diferença de acento/caixa)
    "palavras_so_espaco": "somente o espaço,só o espaço,apenas o espaço",
    "palavras_bloqueio": "ausência da equipe",
    # revezamento: reserva mais longa que isso vira turnos; os turnos se sobrepõem para a passagem
    "turno_max_horas": "4",
    "teto_horas_dia": "8",  # acima disso no dia, a gravação vai para o próximo da fila (0 desliga)
    "turno_passagem_min": "15",
    # quem já tem essas horas a mais na semana que o colega disponível com menos horas passa a vez (0 desliga)
    "equilibrio_semana_horas": "4",
    "prazo_ciente_horas": "24",  # prazo para o operador dar "Estou ciente" (0 desliga)
    # checklist do trabalho em cada gravação (copiado para a gravação na primeira marcação)
    "checklist_itens": json.dumps([
        "Confirmar data e horário (via Conexa)",
        "Confirmar briefing (via WhatsApp)",
        "Organizar o estúdio baseado nas informações passadas no grupo de WhatsApp (imagem para a TV, quantidade "
        "de cadeiras e microfones e cores dos RGB). Em caso de dúvidas, consulte a recepcionista",
        "Perguntar se o cliente deseja água, cappuccino ou café",
        "Configurar vMix (Recorder e Multicoder)",
        "Ajustar microfones",
        "Fazer uma gravação teste",
        "Testar áudio e retorno",
        "Iniciar gravação ou transmissão",
        "Salvar arquivo da gravação no Storage com o nome do cliente no Conexa (nas pastas designadas)",
        "Colocar o arquivo no Drive, enviar para o cliente (compartilhar com os e-mails solicitados) e enviar o "
        "e-mail de confirmação",
        "Adicionar link do storage/drive",
        "Apagar do disco D da máquina em que a gravação foi realizada ou do SSD (Studio Flex)",
        "Enviar o link do drive aqui na demanda",
    ], ensure_ascii=False),
    # modelos de e-mail para o cliente (botão "Copiar" na tela da gravação preenche {cliente}, {data} e {link})
    "email_envio": ("Olá, {cliente}!\n\n"
                    "Obrigado por gravar com a FlexCast. O material da gravação de {data} já está disponível "
                    "neste link:\n{link}\n\n"
                    "Os arquivos ficam disponíveis por 15 dias. Recomendamos fazer o download o quanto antes.\n\n"
                    "Qualquer dúvida, estamos à disposição.\nEquipe FlexCast"),
    "email_lembrete": ("Olá, {cliente}!\n\n"
                       "Passando para lembrar que o material da gravação de {data} continua disponível "
                       "neste link:\n{link}\n\n"
                       "Os arquivos ficam disponíveis por 15 dias a partir do envio. Se ainda não fez o download, "
                       "recomendamos fazer o quanto antes.\n\n"
                       "Qualquer dúvida, estamos à disposição.\nEquipe FlexCast"),
}


# textos padrão antigos: quem salvou Ajustes sem mexer neles guardou o padrão de então; esses passam a ver o novo
_PADROES_ANTIGOS = {
    "email_envio": "Segue link de envio do material produzido na FlexCast. Lembramos que os arquivos ficarão "
                   "disponíveis por 15 dias nesta pasta. Recomendamos o download imediato. Qualquer dúvida, "
                   "estamos à disposição.",
    "email_lembrete": "Relembro-vos do link de envio do material produzido na FlexCast. Lembramos que os arquivos "
                      "ficarão disponíveis por 15 dias nesta pasta. Recomendamos o download imediato. Qualquer "
                      "dúvida, estamos à disposição.",
}


def ler(chave: str) -> str:
    with sessao() as s:
        a = s.get(Ajuste, chave)
        if not a or (chave in _PADROES_ANTIGOS and a.valor.strip() == _PADROES_ANTIGOS[chave]):
            return PADROES.get(chave, "")
        return a.valor


def ler_int(chave: str) -> int:
    try:
        return int(ler(chave))
    except ValueError:
        return int(PADROES[chave])


def ler_json(chave: str):
    try:
        return json.loads(ler(chave) or "{}")
    except json.JSONDecodeError:
        return json.loads(PADROES[chave])


def gwapi_configurado() -> bool:
    return bool(GWAPI_BASE_URL and GWAPI_CLIENT and GWAPI_SECRET_HEX)


def fonte_configurada() -> bool:
    """A fonte escolhida em CONEXA_FONTE tem o que precisa para ler as reservas."""
    if CONEXA_FONTE == "nenhuma":
        return False
    return gwapi_configurado() if CONEXA_FONTE == "gwapi" else bool(CONEXA_BASE_URL and CONEXA_TOKEN)


def todos_publicos() -> dict:
    out = {k: ler(k) for k in PADROES}
    out["gwapi"] = {"configurado": gwapi_configurado(), "base_url": GWAPI_BASE_URL, "cliente": GWAPI_CLIENT,
                    "op_reservas": GWAPI_OP_RESERVAS, "op_cliente": GWAPI_OP_CLIENTE}
    out["fonte"] = {"tipo": CONEXA_FONTE, "configurado": fonte_configurada(),
                    "conexa_base_url": CONEXA_BASE_URL}  # o token nunca sai do servidor
    return out


def gravar(dados: dict):
    with sessao() as s:
        for k, v in dados.items():
            if k not in PADROES:
                continue
            if k in ("niveis_por_tipo", "checklist_itens") and not isinstance(v, str):
                v = json.dumps(v)
            a = s.get(Ajuste, k)
            if a:
                a.valor = str(v)
            else:
                s.add(Ajuste(chave=k, valor=str(v)))
