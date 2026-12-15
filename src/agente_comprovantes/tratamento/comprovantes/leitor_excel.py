"""Leitor das planilhas: cabeçalho em posição variável, sinônimos e abas auxiliares."""

import unicodedata
import zipfile
from collections.abc import Sequence
from pathlib import Path

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

from .tipos import LinhaRejeitada, RegistroBruto, ResultadoLeitura, ValorBruto

LINHAS_DE_BUSCA_DO_CABECALHO = 15
MINIMO_DE_COLUNAS = 3

# Nome do campo -> cabeçalhos aceitos (minúsculos, sem acento).
# "Emissão" guarda a via ("1ª via"/"2ª via"), não uma data de emissão.
SINONIMOS = {
    "protocolo": {"protocolo", "id"},
    "data": {"data", "data_pgto", "dt. pagamento"},
    "valor": {"valor", "vlr", "valor (r$)"},
    "favorecido": {"favorecido", "razao_social", "fornecedor"},
    "documento": {"cnpj", "cnpj/cpf"},
    "centro_custo": {"centro de custo", "cc", "c. custo"},
    "forma": {"forma", "tipo", "meio de pagamento"},
    "conta_destino": {"conta destino", "destino", "dados bancarios"},
    "via": {"via", "emissao"},
}
_CAMPO_POR_CABECALHO = {nome: campo for campo, nomes in SINONIMOS.items() for nome in nomes}


def _normalizar(celula: object) -> str:
    decomposto = unicodedata.normalize("NFKD", str(celula))
    return "".join(c for c in decomposto if not unicodedata.combining(c)).strip().lower()


def _mapear_cabecalho(linha: Sequence[object]) -> dict[str, int] | None:
    colunas: dict[str, int] = {}
    for indice, celula in enumerate(linha):
        campo = _CAMPO_POR_CABECALHO.get(_normalizar(celula)) if celula is not None else None
        if campo:
            colunas.setdefault(campo, indice)
    if "protocolo" in colunas and len(colunas) >= MINIMO_DE_COLUNAS:
        return colunas
    return None


def _texto(valor: ValorBruto) -> str | None:
    if valor is None:
        return None
    return str(valor).strip() or None


def _montar(celulas: dict[str, ValorBruto], arquivo: str, aba: str, numero: int) -> RegistroBruto:
    return RegistroBruto(
        protocolo=_texto(celulas.get("protocolo")) or "",
        data=celulas.get("data"),
        valor=celulas.get("valor"),
        favorecido=_texto(celulas.get("favorecido")),
        documento=celulas.get("documento"),
        centro_custo=_texto(celulas.get("centro_custo")),
        forma=_texto(celulas.get("forma")),
        conta_destino=_texto(celulas.get("conta_destino")),
        via=celulas.get("via"),
        arquivo=arquivo,
        linha_origem=numero,
        aba=aba,
        layout="excel",
    )


def ler_excel(caminho: Path) -> ResultadoLeitura:
    resultado = ResultadoLeitura()
    arquivo = caminho.name
    try:
        livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError) as erro:
        resultado.rejeitadas.append(
            LinhaRejeitada(
                arquivo=arquivo, linha_origem=0, conteudo=str(erro), motivo="excel_ilegivel"
            )
        )
        return resultado

    try:
        for aba in livro.worksheets:
            aba.reset_dimensions()  # não confiar na dimensão gravada por quem gerou o arquivo
            colunas: dict[str, int] | None = None
            for numero, linha in enumerate(aba.iter_rows(values_only=True), start=1):
                if colunas is None:
                    if numero <= LINHAS_DE_BUSCA_DO_CABECALHO:
                        colunas = _mapear_cabecalho(linha)
                    resultado.ignoradas += 1
                    continue

                celulas: dict[str, ValorBruto] = {
                    campo: linha[i] if i < len(linha) else None  # type: ignore[misc]
                    for campo, i in colunas.items()
                }
                preenchidas = [str(c).strip() for c in linha if c is not None and str(c).strip()]
                protocolo = _texto(celulas.get("protocolo"))
                sem_protocolo = protocolo is None or protocolo.upper().startswith("TOTAL")
                total = any(c.upper().startswith("TOTAL") for c in preenchidas)

                if not preenchidas or (sem_protocolo and total):
                    resultado.ignoradas += 1
                elif protocolo is None:
                    resultado.rejeitadas.append(
                        LinhaRejeitada(
                            arquivo=arquivo,
                            linha_origem=numero,
                            conteudo=" | ".join(preenchidas),
                            motivo="sem_protocolo",
                            aba=aba.title,
                        )
                    )
                else:
                    resultado.registros.append(_montar(celulas, arquivo, aba.title, numero))
    finally:
        livro.close()
    return resultado
