"""Copiloto do financeiro: resumo e rascunho por template, sem LLM (custo zero).

Não decide nada: só prepara o caso. O `resumo` é de uso interno do analista; o
`rascunho_resposta` vai ao solicitante. Para escalados sem permissão, nada do pagamento
(protocolo, arquivo, valor, conta, fornecedor) entra em nenhum dos dois, e o rascunho das
Regras 1 e 2 é idêntico, para o texto não revelar se o pagamento é de folha ou de outra área.
"""

import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.inedito import REGRA_INEDITO
from agente_comprovantes.dominio.modelos import MAX_LINHAS_RESPOSTA, CentroCusto
from agente_comprovantes.dominio.politica import (
    REGRA_1,
    REGRA_2,
    REGRA_3,
    REGRA_5,
    REGRA_6,
    REGRA_SOLICITANTE,
)
from agente_comprovantes.resposta.mascaramento import sanitizar_texto_log

_NAO_INFORMADO = "não informado"

# Tradução humana do motivo, só para o analista. `{area}`, `{dona}` e `{liberadas}` entram
# pelo cadastro; sem cadastro, a redação genérica de `_MOTIVO_GENERICO` assume.
_MOTIVOS_HUMANOS: dict[str, str] = {
    REGRA_1: (
        "O pagamento localizado está em centro de custo restrito de folha de pagamento "
        "({dona}), com acesso exclusivo para {liberadas}, e a área {area} não está liberada."
    ),
    REGRA_2: (
        "O pagamento localizado pertence a outra área ({dona}) e não pode ser enviado para {area}."
    ),
    REGRA_3: "Há mais de um pagamento possível e é preciso confirmar data ou valor.",
    REGRA_5: "Nenhum comprovante foi localizado com os dados informados no pedido.",
    REGRA_6: "O pedido não traz informação suficiente para identificar o pagamento.",
    REGRA_SOLICITANTE: (
        "O solicitante não foi identificado no cadastro oficial, então o pedido não pode "
        "ser atendido."
    ),
    REGRA_INEDITO: (
        "O pedido fugiu do roteiro automático (por exemplo, vários pagamentos de uma vez "
        "ou outro assunto) e exige análise humana."
    ),
}
_MOTIVO_GENERICO: dict[str, str] = {
    REGRA_1: (
        "O pagamento localizado está em centro de custo restrito de folha de pagamento, "
        "com acesso exclusivo para as áreas liberadas no cadastro, e a área {area} "
        "não está liberada."
    ),
    REGRA_2: "O pagamento localizado pertence a outra área e não pode ser enviado para {area}.",
}
_MOTIVO_DESCONHECIDO = "O pedido foi escalado por um motivo não mapeado; revise o rastro do caso."

_PROXIMA_BLOQUEADO = "Próxima ação: encerrar o caso sem enviar nada e registrar a justificativa."
_PROXIMA_LOCALIZAR = (
    "Próxima ação: localizar o pagamento correto; a política será revalidada em código "
    "antes do envio. Se o fornecedor foi citado por apelido, cadastre-o ao resolver."
)

_RASCUNHO_BLOQUEADO = (
    "Olá! Recebemos o seu pedido de comprovante e ele foi analisado pelo time financeiro.",
    "Pela política de atendimento, não é possível atendê-lo por este canal.",
    "Se precisar de apoio, procure o financeiro e explique o que você necessita.",
    "Agradecemos a compreensão!",
)
_RASCUNHO_SOLICITANTE = (
    "Olá! Recebemos o seu pedido, mas não conseguimos identificar o seu cadastro.",
    "Por isso não é possível atendê-lo por este canal.",
    "Procure o financeiro para regularizar o seu acesso e fazer um novo pedido.",
)
_RASCUNHO_NAO_ENCONTRADO = (
    "Olá! Recebemos o seu pedido de comprovante.",
    "Ainda não localizamos um pagamento com as informações enviadas.",
    "Se puder, responda com o nome do fornecedor, a data ou o valor mais precisos.",
    "O time financeiro vai verificar e retornará em breve.",
)
_RASCUNHO_LOCALIZAR = (
    "Olá! Recebemos o seu pedido de comprovante.",
    "O seu caso precisa de uma análise do time financeiro, que está localizando o pagamento.",
    "Retornaremos em breve. Obrigado pela paciência!",
)


class AnaliseCopiloto(BaseModel):
    model_config = ConfigDict(frozen=True)

    resumo: str
    motivo_estruturado: str
    rascunho_resposta: str
    acao_sugerida: Literal["encerrar_sem_envio", "localizar_e_enviar"]


def _rascunho(linhas: tuple[str, ...]) -> str:
    texto = sanitizar_texto_log("\n".join(linhas))
    assert len([x for x in texto.splitlines() if x.strip()]) <= MAX_LINHAS_RESPOSTA
    return texto


def _valor_humano(valor: Decimal) -> str:
    inteiro, centavos = f"{valor:,.2f}".split(".")
    return f"R$ {inteiro.replace(',', '.')},{centavos}"


def _data_humana(data: date) -> str:
    return data.strftime("%d/%m/%Y")


def _dados_do_pedido(estado: EstadoPedido) -> str:
    """O que o código leu do pedido, em frases curtas. Só para o analista."""
    c = estado.campos
    partes = [
        f"fornecedor {c.fornecedor.valor}" if c.fornecedor else None,
        f"protocolo {c.protocolo.valor}" if c.protocolo else None,
        f"valor {_valor_humano(c.valor.valor)}" if c.valor else None,
        f"data {_data_humana(c.data.valor)}" if c.data else None,
    ]
    achados = [p for p in partes if p]
    if not achados:
        return f"Dados lidos do pedido: {_NAO_INFORMADO} (sem fornecedor, valor ou data)."
    return f"Dados lidos do pedido: {'; '.join(achados)}."


def _liberadas(centro: CentroCusto) -> str:
    achado = re.search(r"\(([^)]*)\)", centro.restrito)
    return achado.group(1).strip() if achado and achado.group(1).strip() else "as áreas listadas"


def _motivo_bloqueio(
    regra: str, area: str, estado: EstadoPedido, centros: Mapping[str, CentroCusto] | None
) -> str:
    """Motivo humano do bloqueio. Cita área dona/centro restrito só se o cadastro permitir."""
    donos = (
        [centros[p.centro_custo] for p in estado.candidatos if p.centro_custo in centros]
        if centros
        else []
    )
    if donos and regra in _MOTIVOS_HUMANOS and regra in (REGRA_1, REGRA_2):
        centro = donos[0]
        return _MOTIVOS_HUMANOS[regra].format(
            area=area,
            dona=centro.area_dona if regra == REGRA_2 else centro.codigo,
            liberadas=_liberadas(centro),
        )
    if regra in _MOTIVO_GENERICO:
        return _MOTIVO_GENERICO[regra].format(area=area)
    return _MOTIVOS_HUMANOS.get(regra, _MOTIVO_DESCONHECIDO).format(area=area)


def _rascunho_por_regra(regra: str, *, pode_enviar: bool) -> tuple[str, ...]:
    if not pode_enviar:
        return _RASCUNHO_SOLICITANTE if regra == REGRA_SOLICITANTE else _RASCUNHO_BLOQUEADO
    return _RASCUNHO_NAO_ENCONTRADO if regra == REGRA_5 else _RASCUNHO_LOCALIZAR


def analisar_escalonamento(
    estado: EstadoPedido,
    *,
    pode_enviar: bool,
    centros: Mapping[str, CentroCusto] | None = None,
) -> AnaliseCopiloto:
    """Monta resumo, motivo e rascunho do escalado. Função pura e determinística."""
    regra = (
        (estado.decisao.regra if estado.decisao else None) or estado.regra_bloqueio or "indefinida"
    )
    area = estado.solicitante.area if estado.solicitante else "desconhecida"
    abertura = (
        f"Pedido feito por solicitante da área {area}."
        if estado.solicitante
        else "Pedido feito por solicitante não identificado no cadastro."
    )
    motivo = _motivo_bloqueio(regra, area, estado, centros)

    if not pode_enviar:
        # nada do pagamento (fornecedor, protocolo, valor, conta) entra aqui
        resumo = f"{abertura} {motivo} {_PROXIMA_BLOQUEADO}"
    else:
        resumo = f"{abertura} {motivo} {_dados_do_pedido(estado)} {_PROXIMA_LOCALIZAR}"

    detalhe = estado.decisao.motivo if estado.decisao else ""
    estruturado = f"{regra}|pode_enviar={pode_enviar}" + (f"|{detalhe}" if pode_enviar else "")
    return AnaliseCopiloto(
        resumo=sanitizar_texto_log(resumo),
        motivo_estruturado=sanitizar_texto_log(estruturado.rstrip("|")),
        rascunho_resposta=_rascunho(_rascunho_por_regra(regra, pode_enviar=pode_enviar)),
        acao_sugerida="localizar_e_enviar" if pode_enviar else "encerrar_sem_envio",
    )
