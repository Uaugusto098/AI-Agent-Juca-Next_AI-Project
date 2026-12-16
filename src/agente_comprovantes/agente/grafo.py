"""Executor do grafo: roda os nós em ordem fixa até haver decisão.

Os nós nunca chamam uns aos outros: quem decide o próximo é `proximo_no`.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from functools import partial

from agente_comprovantes.agente.estado import EstadoPedido, EventoNo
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
from agente_comprovantes.dominio.portas import MemoriaCasos, ProvedorLLM, RepositorioComprovantes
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
        ao_evento: Callable[[EstadoPedido, EventoNo], None] | None = None,
        memoria: MemoriaCasos | None = None,
    ) -> None:
        centros = centros or {c.codigo: c for c in repositorio.listar_centros()}
        self.memoria = memoria  # `None` em avaliar/prever: aliases da demo nunca os contaminam
        self._auditoria = auditoria
        self._ao_evento = ao_evento
        self._nos: dict[str, Callable[[EstadoPedido], EstadoPedido]] = {
            "identificar": partial(identificar, repositorio=repositorio),
            "extrair": partial(
                extrair,
                fornecedores_conhecidos=fornecedores_conhecidos,
                provedor_llm=provedor_llm,
                memoria=memoria,
            ),
            "verificar_info": verificar_info,
            "buscar": partial(buscar, repositorio=repositorio),
            "permissao": partial(permissao, centros=centros),
            "ambiguidade": ambiguidade,
            "responder": responder,
        }

    def _emitir(self, estado: EstadoPedido, desde: int) -> None:
        if self._ao_evento is not None:
            for evento in estado.eventos[desde:]:
                self._ao_evento(estado, evento)

    def _laco(self, estado: EstadoPedido, no_inicial: str) -> EstadoPedido:
        no: str | None = no_inicial
        while no is not None:
            antes = len(estado.eventos)
            estado = self._nos[no](estado)
            self._emitir(estado, antes)
            no = proximo_no(no, estado)
        if estado.decisao is None:
            raise RuntimeError(f"grafo terminou sem decisão para {estado.pedido.id_pedido}")
        if self._auditoria is not None:
            self._auditoria.registrar(
                estado.pedido.id_pedido,
                estado.decisao,
                nos_percorridos=[e.no for e in estado.eventos],
                uso_llm=estado.uso_llm,
            )
        return estado

    def executar(self, pedido: Pedido) -> EstadoPedido:
        return self._laco(EstadoPedido(pedido=pedido), SEQUENCIA[0])

    def executar_a_partir_de(self, estado: EstadoPedido, no_inicial: str) -> EstadoPedido:
        """Retoma o mesmo laço de `executar` a partir de `no_inicial` (estado sem decisão)."""
        if no_inicial not in SEQUENCIA:
            raise ValueError(f"nó desconhecido: {no_inicial!r}")
        if estado.decisao is not None:
            raise ValueError("estado já tem decisão; limpe `decisao` antes de retomar")
        return self._laco(estado, no_inicial)

    def extrair_campos_mensagem(self, estado: EstadoPedido, texto_adicional: str) -> EstadoPedido:
        """Extrai campos da nova mensagem e mescla com os já existentes no `estado`.

        Só o que veio preenchido sobrescreve. Datas relativas usam `data_envio` do pedido.
        Se o caso for inédito (LLM), a decisão de escalar do nó é copiada para o estado.
        """
        temporario = EstadoPedido(
            pedido=estado.pedido.model_copy(update={"texto": texto_adicional})
        )
        antes = len(estado.eventos)
        temporario = self._nos["extrair"](temporario)

        novos = {nome: campo for nome, campo in temporario.campos if campo is not None}
        estado.campos = estado.campos.model_copy(update=novos)
        if temporario.campos.valor is not None:
            estado.tolerancia_valor = temporario.tolerancia_valor
        if temporario.data_inicio is not None:
            estado.data_inicio, estado.data_fim = temporario.data_inicio, temporario.data_fim
        estado.uso_llm = estado.uso_llm or temporario.uso_llm
        if temporario.tipo_pedido != "normal":
            estado.tipo_pedido = temporario.tipo_pedido
        estado.eventos.extend(temporario.eventos)
        if temporario.decisao is not None:
            estado.decisao = temporario.decisao
        self._emitir(estado, antes)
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
