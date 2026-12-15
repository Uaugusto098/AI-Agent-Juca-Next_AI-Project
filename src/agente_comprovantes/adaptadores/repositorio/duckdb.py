"""Adaptador DuckDB da porta `RepositorioComprovantes`.

Lê só a visão `pagamentos` (1 registro por protocolo, 2ª via vence) e os cadastros
`solicitantes`, `centros_custo` e `fornecedores`. Nunca toca a tabela crua `comprovantes`.
A conta de destino sai completa daqui: quem mascara é a camada de resposta.
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import duckdb

from agente_comprovantes.dominio.modelos import CentroCusto, Pagamento, Solicitante
from agente_comprovantes.tratamento.normalizacao import nome_normalizado

_COLUNAS_PAGAMENTO = (
    "protocolo",
    "data",
    "valor",
    "favorecido",
    "favorecido_normalizado",
    "documento",
    "tipo_documento",
    "centro_custo",
    "cc_origem",
    "forma",
    "conta_destino",
    "codigo_barras",
    "via",
    "emitido",
    "arquivo",
)


class RepositorioDuckDB:
    def __init__(self, conexao: duckdb.DuckDBPyConnection) -> None:
        self._conexao = conexao

    def obter_solicitante(self, chave: str) -> Solicitante | None:
        """Pela chave oficial: e-mail (sem caixa) ou `id_slack`. Ambíguo ou ausente → `None`."""
        chave = chave.strip()
        if not chave:
            return None
        linhas = self._conexao.execute(
            "SELECT nome, email, area, id_slack FROM solicitantes "
            "WHERE lower(trim(email)) = lower(?) OR trim(id_slack) = ? LIMIT 2",
            [chave, chave],
        ).fetchall()
        if len(linhas) != 1:
            return None
        nome, email, area, id_slack = linhas[0]
        return Solicitante(nome=nome, email=email, area=area, id_slack=id_slack)

    def listar_centros(self) -> Sequence[CentroCusto]:
        linhas = self._conexao.execute(
            "SELECT codigo, coalesce(descricao, ''), area_dona, coalesce(restrito, '') "
            "FROM centros_custo ORDER BY codigo"
        ).fetchall()
        return [
            CentroCusto(codigo=codigo, descricao=descricao, area_dona=area, restrito=restrito)
            for codigo, descricao, area, restrito in linhas
        ]

    def buscar_pagamentos(
        self,
        *,
        protocolo: str | None = None,
        fornecedor: str | None = None,
        valor: Decimal | None = None,
        tolerancia_valor: Decimal = Decimal(0),
        data_inicio: date | None = None,
        data_fim: date | None = None,
    ) -> Sequence[Pagamento]:
        """Protocolo informado: igualdade exata e mais nenhum filtro. Senão, filtros combinados.

        Sem nenhum critério devolve vazio: a visão inteira nunca sai por esta porta.
        """
        condicoes: list[str] = []
        parametros: list[Any] = []
        if protocolo:
            condicoes.append("protocolo = ?")
            parametros.append(protocolo.strip())
        else:
            if fornecedor:
                condicoes.append("favorecido_normalizado = ?")
                parametros.append(nome_normalizado(fornecedor))
            if valor is not None:
                folga = abs(tolerancia_valor)
                condicoes.append("valor BETWEEN ? AND ?")
                parametros += [valor - folga, valor + folga]
            if data_inicio is not None:
                condicoes.append("data >= ?")
                parametros.append(data_inicio)
            if data_fim is not None:
                condicoes.append("data <= ?")
                parametros.append(data_fim)
        if not condicoes:
            return []
        consulta = (
            f"SELECT {', '.join(_COLUNAS_PAGAMENTO)} FROM pagamentos "
            f"WHERE {' AND '.join(condicoes)} ORDER BY data, protocolo"
        )
        linhas = self._conexao.execute(consulta, parametros).fetchall()
        return [self._pagamento(linha) for linha in linhas]

    def listar_fornecedores_conhecidos(self) -> list[str]:
        """Nomes normalizados distintos de `pagamentos` e `fornecedores` (para o `rapidfuzz`)."""
        de_pagamentos = self._conexao.execute(
            "SELECT DISTINCT favorecido_normalizado FROM pagamentos "
            "WHERE favorecido_normalizado IS NOT NULL"
        ).fetchall()
        do_cadastro = self._conexao.execute(
            "SELECT DISTINCT razao_social FROM fornecedores WHERE razao_social IS NOT NULL"
        ).fetchall()
        nomes = {linha[0] for linha in de_pagamentos}
        nomes |= {nome_normalizado(linha[0]) for linha in do_cadastro}
        nomes.discard("")
        return sorted(nomes)

    @staticmethod
    def _pagamento(linha: tuple[Any, ...]) -> Pagamento:
        dados = dict(zip(_COLUNAS_PAGAMENTO, linha, strict=True))
        dados["fornecedor"] = dados.pop("favorecido")
        return Pagamento(**dados)
