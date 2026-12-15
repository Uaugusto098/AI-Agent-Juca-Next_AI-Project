"""Cadastros de `centros_de_custo.xlsx`: o mínimo que a carga usa (a Fase 2 estende)."""

from collections.abc import Iterable
from pathlib import Path

import openpyxl
from pydantic import BaseModel, ConfigDict

from . import normalizacao

_LARGURA_NOME_POSICIONAL = 40


class Fornecedor(BaseModel):
    model_config = ConfigDict(frozen=True)

    razao_social: str
    documento: str | None = None
    centro_custo_padrao: str | None = None


def ler_fornecedores(caminho: Path) -> list[Fornecedor]:
    livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        linhas = livro["fornecedores"].iter_rows(values_only=True)
        cabecalho = [str(c).strip().lower() for c in next(linhas)]
        nome, cnpj, cc = (
            cabecalho.index(c) for c in ("razao_social", "cnpj", "centro_custo_padrao")
        )
        fornecedores = []
        for linha in linhas:
            if not linha[nome]:
                continue
            documento = normalizacao.documento(linha[cnpj])  # type: ignore[arg-type]
            fornecedores.append(
                Fornecedor(
                    razao_social=str(linha[nome]).strip(),
                    documento=documento[0] if documento else None,
                    centro_custo_padrao=str(linha[cc]).strip() if linha[cc] else None,
                )
            )
        return fornecedores
    finally:
        livro.close()


def ler_codigos_centro_custo(caminho: Path) -> list[str]:
    livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        linhas = livro["centros_de_custo"].iter_rows(values_only=True)
        codigo = [str(c).strip().lower() for c in next(linhas)].index("codigo")
        return [str(linha[codigo]).strip().upper() for linha in linhas if linha[codigo]]
    finally:
        livro.close()


def _unicos(pares: Iterable[tuple[str, Fornecedor]]) -> dict[str, Fornecedor]:
    """Descarta chaves que apontam para cadastros diferentes: ambíguo não infere."""
    grupos: dict[str, set[Fornecedor]] = {}
    for chave, fornecedor in pares:
        grupos.setdefault(chave, set()).add(fornecedor)
    return {chave: next(iter(g)) for chave, g in grupos.items() if len(g) == 1}


class IndiceFornecedores:
    def __init__(self, fornecedores: Iterable[Fornecedor]) -> None:
        lista = list(fornecedores)
        self._por_documento = _unicos((f.documento, f) for f in lista if f.documento)
        nomes = [(normalizacao.nome_normalizado(f.razao_social), f) for f in lista]
        self._por_nome = _unicos(nomes)
        # o layout posicional corta o favorecido na largura da coluna
        self._por_nome_cortado = _unicos(
            (n[:_LARGURA_NOME_POSICIONAL].rstrip(), f) for n, f in nomes
        )

    def buscar(self, documento: str | None, nome: str | None) -> Fornecedor | None:
        """Pelo documento e, sem ele ou sem cadastro, pelo nome normalizado."""
        if documento and documento in self._por_documento:
            return self._por_documento[documento]
        if not nome:
            return None
        chave = normalizacao.nome_normalizado(nome)
        return self._por_nome.get(chave) or self._por_nome_cortado.get(chave)
