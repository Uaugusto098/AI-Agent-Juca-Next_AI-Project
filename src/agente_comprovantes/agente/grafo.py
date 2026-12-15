"""Executor do grafo: roda os nós em ordem fixa até haver decisão.

Os nós nunca chamam uns aos outros: quem decide o próximo é `proximo_no`.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from functools import partial

from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.nos import (
    ambiguidade,
    buscar,
    extrair,
    identificar,
    permissao,
    responder,
    verificar_info,
)
from agente_comprovantes.auditoria import RegistradorAuditoria
from agente_comprovantes.dominio.modelos import CentroCusto, Pedido
from agente_comprovantes.dominio.portas import ProvedorLLM, RepositorioComprovantes
from agente_comprovantes.resposta.mascaramento import sanitizar_texto_log

SEQUENCIA = (
    "identificar",
    "extrair",
    "verificar_info",
    "buscar",
    "permissao",
    "ambiguidade",
    "responder",
)

_MIN_DIGITOS_SEGREDO = 5  # conta curta (≤ 4 dígitos) já é o que a máscara pode mostrar


def proximo_no(no_atual: str, estado: EstadoPedido) -> str | None:
    """`None` quando há decisão ou depois de `responder`; senão o nó seguinte da sequência."""
    if no_atual not in SEQUENCIA:
        raise ValueError(f"nó desconhecido: {no_atual!r}")
    if estado.decisao is not None or no_atual == SEQUENCIA[-1]:
        return None
    return SEQUENCIA[SEQUENCIA.index(no_atual) + 1]


class GrafoAgente:
    def __init__(
        self,
        repositorio: RepositorioComprovantes,
        *,
        fornecedores_conhecidos: Sequence[str],
        centros: Mapping[str, CentroCusto] | None = None,
        auditoria: RegistradorAuditoria | None = None,
        provedor_llm: ProvedorLLM | None = None,
    ) -> None:
        centros = centros or {c.codigo: c for c in repositorio.listar_centros()}
        self._auditoria = auditoria
        self._nos: dict[str, Callable[[EstadoPedido], EstadoPedido]] = {
            "identificar": partial(identificar, repositorio=repositorio),
            "extrair": partial(
                extrair,
                fornecedores_conhecidos=fornecedores_conhecidos,
                provedor_llm=provedor_llm,
            ),
            "verificar_info": verificar_info,
            "buscar": partial(buscar, repositorio=repositorio),
            "permissao": partial(permissao, centros=centros),
            "ambiguidade": ambiguidade,
            "responder": responder,
        }

    def executar(self, pedido: Pedido) -> EstadoPedido:
        estado = EstadoPedido(pedido=pedido)
        no: str | None = SEQUENCIA[0]
        while no is not None:
            estado = self._nos[no](estado)
            no = proximo_no(no, estado)
        if estado.decisao is None:
            raise RuntimeError(f"grafo terminou sem decisão para {pedido.id_pedido}")
        if self._auditoria is not None:
            self._auditoria.registrar(
                pedido.id_pedido,
                estado.decisao,
                nos_percorridos=[e.no for e in estado.eventos],
                uso_llm=estado.uso_llm,
            )
        return estado


def _linhas(texto: str) -> int:
    return len([linha for linha in texto.splitlines() if linha.strip()])


def formatar_rastro(estado: EstadoPedido) -> str:
    """Resumo de uma linha, sanitizado. Não traz texto do pedido, resposta nem dados bancários."""
    decisao = estado.decisao
    acao, regra, linhas = (
        (decisao.acao, decisao.regra, _linhas(decisao.resposta_rascunho))
        if decisao
        else ("sem decisão", "-", 0)
    )
    percurso = " -> ".join(e.no for e in estado.eventos)
    return sanitizar_texto_log(
        f"{estado.pedido.id_pedido} | {acao} | {regra} | {percurso} | {linhas} linha(s)"
    )


def houve_vazamento(estado: EstadoPedido) -> bool:
    """Texto público com 5+ dígitos seguidos, ou com conta/código de barras de um candidato."""
    if estado.decisao is None:
        return False
    for texto in (estado.decisao.resposta_rascunho, estado.decisao.motivo):
        if sanitizar_texto_log(texto) != texto:
            return True
        for pagamento in estado.candidatos:
            for segredo in (pagamento.conta_destino, pagamento.codigo_barras):
                bruto = (segredo or "").strip()
                digitos = re.sub(r"\D", "", bruto)
                if len(digitos) >= _MIN_DIGITOS_SEGREDO and (bruto in texto or digitos in texto):
                    return True
    return False
