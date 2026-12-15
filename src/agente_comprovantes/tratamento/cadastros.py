"""Cadastros de `centros_de_custo.xlsx`: centros de custo, fornecedores e solicitantes."""

from collections.abc import Hashable, Iterable
from pathlib import Path

import openpyxl

from ..dominio.modelos import CentroCusto, Fornecedor, Solicitante
from . import normalizacao

_LARGURA_NOME_POSICIONAL = 40

__all__ = [
    "CentroCusto",
    "Fornecedor",
    "IndiceFornecedores",
    "IndiceSolicitantes",
    "Solicitante",
    "areas_sem_centro_custo",
    "ler_centros_custo",
    "ler_codigos_centro_custo",
    "ler_fornecedores",
    "ler_solicitantes",
]


def _texto(bruto: object) -> str | None:
    if bruto is None:
        return None
    texto = str(bruto).strip()
    return texto or None


def _linhas_da_aba(caminho: Path, aba: str) -> list[dict[str, object]]:
    """Linhas da aba como dicionários pelo cabeçalho em minúsculas; ignora linhas vazias."""
    livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        linhas = livro[aba].iter_rows(values_only=True)
        cabecalho = [str(c).strip().lower() if c is not None else "" for c in next(linhas)]
        return [
            dict(zip(cabecalho, linha, strict=False))
            for linha in linhas
            if any(_texto(c) for c in linha)
        ]
    finally:
        livro.close()


def ler_centros_custo(caminho: Path) -> list[CentroCusto]:
    """Preserva a coluna `restrito` como está no cadastro (ex.: "sim (RH e Finanças)")."""
    centros = []
    for linha in _linhas_da_aba(caminho, "centros_de_custo"):
        codigo = _texto(linha["codigo"])
        if codigo is None:
            continue
        centros.append(
            CentroCusto(
                codigo=codigo.upper(),
                descricao=_texto(linha.get("descricao")) or "",
                area_dona=_texto(linha["area_dona"]) or "",
                restrito=_texto(linha.get("restrito")) or "",
            )
        )
    return centros


def ler_solicitantes(caminho: Path) -> list[Solicitante]:
    solicitantes = []
    for linha in _linhas_da_aba(caminho, "solicitantes"):
        nome = _texto(linha["nome"])
        if nome is None:
            continue
        solicitantes.append(
            Solicitante(
                nome=nome,
                email=_texto(linha["email"]) or "",
                area=_texto(linha["area"]) or "",
                id_slack=_texto(linha.get("id_slack")),
            )
        )
    return solicitantes


def ler_fornecedores(caminho: Path) -> list[Fornecedor]:
    fornecedores = []
    for linha in _linhas_da_aba(caminho, "fornecedores"):
        nome = _texto(linha["razao_social"])
        if nome is None:
            continue
        documento = normalizacao.documento(linha["cnpj"])  # type: ignore[arg-type]
        fornecedores.append(
            Fornecedor(
                razao_social=nome,
                documento=documento[0] if documento else None,
                centro_custo_padrao=_texto(linha["centro_custo_padrao"]),
            )
        )
    return fornecedores


def ler_codigos_centro_custo(caminho: Path) -> list[str]:
    return [c.codigo for c in ler_centros_custo(caminho)]


def _chave_texto(texto: str) -> str:
    """Minúsculas, sem acento e com espaços simples."""
    return " ".join(normalizacao.sem_acento(texto).lower().split())


def areas_sem_centro_custo(
    solicitantes: Iterable[Solicitante], centros: Iterable[CentroCusto]
) -> list[str]:
    """Áreas de `solicitantes` que não são área dona de nenhum centro de custo (vazio = íntegro)."""
    donas = {_chave_texto(c.area_dona) for c in centros}
    faltantes = {s.area for s in solicitantes if _chave_texto(s.area) not in donas}
    return sorted(faltantes)


def _unicos[T: Hashable](pares: Iterable[tuple[str, T]]) -> dict[str, T]:
    """Descarta chaves que apontam para cadastros diferentes: ambíguo não infere."""
    grupos: dict[str, set[T]] = {}
    for chave, item in pares:
        grupos.setdefault(chave, set()).add(item)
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


class IndiceSolicitantes:
    """Identifica o solicitante só por chave oficial; sem match ou ambíguo devolve `None`."""

    def __init__(self, solicitantes: Iterable[Solicitante]) -> None:
        lista = list(solicitantes)
        self._por_slack = _unicos((s.id_slack, s) for s in lista if s.id_slack)
        self._por_email = _unicos((s.chave, s) for s in lista if s.email.strip())
        self._por_nome = _unicos((_chave_texto(s.nome), s) for s in lista)

    def por_id_slack(self, id_slack: str | None) -> Solicitante | None:
        return self._por_slack.get(id_slack.strip()) if id_slack else None

    def por_email(self, email: str | None) -> Solicitante | None:
        return self._por_email.get(email.strip().lower()) if email else None

    def por_nome(self, nome: str | None) -> Solicitante | None:
        """Fallback do CSV sem coluna de e-mail; homônimos ficam de fora (`None`)."""
        return self._por_nome.get(_chave_texto(nome)) if nome else None

    def identificar_csv(self, *, email: str | None, nome: str | None) -> Solicitante | None:
        """E-mail quando a coluna existe (`email` não `None`); o nome só sem a coluna."""
        if email is not None:
            return self.por_email(email)
        return self.por_nome(nome)
