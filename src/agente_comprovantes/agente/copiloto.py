"""Copiloto do financeiro: resumo e rascunho por template, sem LLM (custo zero).

Não decide nada: só prepara o caso. Para escalados sem permissão, nada do pagamento
(protocolo, arquivo, valor, conta, fornecedor) entra no resumo nem no rascunho.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.dominio.modelos import MAX_LINHAS_RESPOSTA
from agente_comprovantes.resposta.mascaramento import sanitizar_texto_log

_NAO_INFORMADO = "não informado"

_RASCUNHO_BLOQUEADO = (
    "Olá! O time financeiro analisou o seu pedido.",
    "Pela política de atendimento, não é possível enviar este comprovante.",
    "Se precisar, procure o financeiro para entender os próximos passos.",
)
_RASCUNHO_LOCALIZAR = (
    "Olá! Recebemos o seu pedido de comprovante.",
    "O time financeiro está localizando o pagamento e retornará em breve.",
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


def _campos_extraidos(estado: EstadoPedido) -> str:
    c = estado.campos

    def _v(campo: object) -> str:
        return str(campo) if campo is not None else _NAO_INFORMADO

    return (
        f"fornecedor={_v(c.fornecedor.valor if c.fornecedor else None)}; "
        f"protocolo={_v(c.protocolo.valor if c.protocolo else None)}; "
        f"valor={_v(c.valor.valor if c.valor else None)}; "
        f"data={_v(c.data.valor if c.data else None)}"
    )


def analisar_escalonamento(estado: EstadoPedido, *, pode_enviar: bool) -> AnaliseCopiloto:
    """Monta resumo, motivo e rascunho do escalado. Função pura e determinística."""
    regra = (
        (estado.decisao.regra if estado.decisao else None) or estado.regra_bloqueio or "indefinida"
    )
    area = estado.solicitante.area if estado.solicitante else "desconhecido"

    if not pode_enviar:
        resumo = (
            f"Solicitante da área {area}. Escalado pela regra {regra}. "
            "A política bloqueia o envio: o envio não é permitido. "
            "Orientação ao analista: encerrar o caso com justificativa, sem enviar nada."
        )
        return AnaliseCopiloto(
            resumo=sanitizar_texto_log(resumo),
            motivo_estruturado=sanitizar_texto_log(f"{regra}|pode_enviar=False"),
            rascunho_resposta=_rascunho(_RASCUNHO_BLOQUEADO),
            acao_sugerida="encerrar_sem_envio",
        )

    motivo = estado.decisao.motivo if estado.decisao else ""
    resumo = (
        f"Solicitante da área {area}. Escalado pela regra {regra}. "
        f"Campos extraídos: {_campos_extraidos(estado)}. "
        "Orientação ao analista: localizar o protocolo correto; a política será "
        "revalidada em código antes do envio. Se houver nome informal de fornecedor, "
        "cadastre o apelido em aliases_aprendidos."
    )
    return AnaliseCopiloto(
        resumo=sanitizar_texto_log(resumo),
        motivo_estruturado=sanitizar_texto_log(f"{regra}|pode_enviar=True|{motivo}".rstrip("|")),
        rascunho_resposta=_rascunho(_RASCUNHO_LOCALIZAR),
        acao_sugerida="localizar_e_enviar",
    )
