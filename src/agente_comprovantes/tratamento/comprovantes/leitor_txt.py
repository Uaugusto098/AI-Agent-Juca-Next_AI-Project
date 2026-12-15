"""Leitor dos TXT legados. O layout é detectado linha a linha, pelo conteúdo."""

import re
from pathlib import Path

from .tipos import LinhaRejeitada, RegistroBruto, ResultadoLeitura

COLUNAS_PONTO_VIRGULA = [
    "protocolo",
    "data",
    "valor",
    "favorecido",
    "cnpj",
    "centro_custo",
    "forma",
    "conta_destino",
    "via",
]
COLUNAS_BARRA = [
    "data",
    "favorecido",
    "cnpj",
    "valor",
    "forma",
    "centro_custo",
    "protocolo",
    "via",
    "conta_destino",
]

_LINHA_CONTROLE = re.compile(r"^(99999999)?TOTAL\b")

_DATA = r"(?:\d{4}-\d{2}-\d{2}|\d{2}-[a-zç]{3}-20\d{2}|\d{2}/\d{2}/(?:20\d{2}|2[1-9]))"
_VALOR = r"(?:R\$\s*)?(?:\d{1,3}(?:\.\d{3})+,\d{2}|\d+(?:[.,]\d{1,2})?)"
_DOCUMENTO = r"(?:\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{3}\.\d{3}\.\d{3}-\d{2}|\d{14}|\d{11})"
_CENTRO_CUSTO = r"CC-[A-Z]{2,4}-\d{2}"

_FORMATOS = {
    "protocolo": re.compile(r"PAG-?\d{4}-?\d{6}"),
    "data": re.compile(rf"(?:{_DATA})?", re.IGNORECASE),
    "valor": re.compile(rf"(?:{_VALOR})?"),
    "favorecido": re.compile(r".*[^\W\d].*"),
    "cnpj": re.compile(rf"(?:{_DOCUMENTO})?"),
    "centro_custo": re.compile(rf"(?:{_CENTRO_CUSTO})?"),
    "via": re.compile(r"[12](?:ª via)?"),
}

# Duas colunas coladas por falta do separador: cada regra divide um campo em dois.
_EMENDAS = [
    re.compile(r"^(PAG-?\d{4}-?\d{6})(.+)$"),
    re.compile(r"^(\d{4}-\d{2}-\d{2})(.+)$"),
    re.compile(r"^(\d{2}-[a-zç]{3}-20\d{2})(.+)$", re.IGNORECASE),
    re.compile(r"^(\d{2}/\d{2}/20\d{2})(.+)$"),
    re.compile(r"^(\d{2}/\d{2}/2[1-9])(.+)$"),
    re.compile(rf"^({_VALOR})([^\d.,].*)$"),
    re.compile(rf"^(.*[^\d/-])({_DOCUMENTO})$"),
    re.compile(rf"^({_DOCUMENTO})({_CENTRO_CUSTO})$"),
    re.compile(rf"^({_CENTRO_CUSTO})([^\d].*)$"),
]

# Posicional: o final (CC, protocolo, forma, via) ancora a linha; sem ele houve corte.
_FINAL_POSICIONAL = re.compile(
    r"(?P<cc>.{10})(?P<protocolo>PAG\d{10}) (?P<forma>PIX|TED|BOL)(?P<via>[12])$"
)
# linha inteira, só que com o campo de protocolo em branco
_FINAL_SEM_PROTOCOLO = re.compile(r" {14}(?:PIX|TED|BOL)[12]$")
_LARGURA_POSICIONAL = 103
_CORPO_SEM_DOCUMENTO = 8 + 13 + 40
_CORPOS_COM_DOCUMENTO = (8 + 13 + 14 + 40, 8 + 14 + 14 + 40)  # normal e com hífen extra


def decodificar(conteudo: bytes) -> str:
    """UTF-8 (com ou sem BOM) e, se falhar, cp1252."""
    for codificacao in ("utf-8-sig", "cp1252"):
        try:
            return conteudo.decode(codificacao)
        except UnicodeDecodeError:
            continue
    return conteudo.decode("latin-1")


def _encaixa(campos: dict[str, str]) -> bool:
    return all(
        formato.fullmatch(campos[nome]) for nome, formato in _FORMATOS.items() if nome in campos
    )


def _recuperar(candidatos: list[list[str]], colunas: list[str]) -> list[str] | None:
    """Aceita a correção só se todos os candidatos válidos levarem ao mesmo resultado."""
    validos = {
        tuple(campos)
        for campos in candidatos
        if len(campos) == len(colunas) and _encaixa(dict(zip(colunas, campos, strict=True)))
    }
    return list(validos.pop()) if len(validos) == 1 else None


def _separar_emendas(campos: list[str]) -> list[list[str]]:
    candidatos = []
    for indice, campo in enumerate(campos):
        for regra in _EMENDAS:
            partes = regra.match(campo)
            if partes:
                novos = [partes[1].strip(), partes[2].strip()]
                candidatos.append(campos[:indice] + novos + campos[indice + 1 :])
    return candidatos


def _montar(campos: dict[str, str], arquivo: str, numero: int, layout: str) -> RegistroBruto:
    return RegistroBruto(
        protocolo=campos["protocolo"],
        data=campos.get("data") or None,
        valor=campos.get("valor") or None,
        favorecido=campos.get("favorecido") or None,
        documento=campos.get("cnpj") or None,
        centro_custo=campos.get("centro_custo") or None,
        forma=campos.get("forma") or None,
        conta_destino=campos.get("conta_destino") or None,
        via=campos.get("via") or None,
        arquivo=arquivo,
        linha_origem=numero,
        layout=layout,
    )


def _ler_posicional(linha: str, arquivo: str, numero: int) -> RegistroBruto | str:
    """Devolve o registro ou o motivo da rejeição."""
    final = _FINAL_POSICIONAL.search(linha)
    if final is None:
        if len(linha) >= _LARGURA_POSICIONAL and _FINAL_SEM_PROTOCOLO.search(linha):
            return "sem_protocolo"
        return "linha_posicional_truncada"
    corpo = linha[: final.start()]
    if len(corpo) == _CORPO_SEM_DOCUMENTO:
        documento, valor = "", corpo[8:-40]
    elif len(corpo) in _CORPOS_COM_DOCUMENTO:
        documento, valor = corpo[-54:-40].strip(), corpo[8:-54]
    else:
        return "linha_posicional_desalinhada"
    data, valor = corpo[:8], valor.removeprefix("-")
    numericos_ou_em_branco = all(c.isdigit() or c.isspace() for c in (data, valor))
    if not numericos_ou_em_branco or (documento and not documento.isdigit()):
        return "linha_posicional_desalinhada"
    campos = {
        "protocolo": final["protocolo"],
        "data": data.strip(),
        "valor": valor.strip(),  # em centavos; a conversão é da normalização
        "favorecido": corpo[-40:].strip(),
        "cnpj": documento,
        "centro_custo": final["cc"].strip(),
        "forma": final["forma"],
        "via": final["via"],
    }
    return _montar(campos, arquivo, numero, "posicional")


def ler_txt(caminho: Path) -> ResultadoLeitura:
    resultado = ResultadoLeitura()
    arquivo = caminho.name
    cabecalho = COLUNAS_PONTO_VIRGULA
    linhas = decodificar(caminho.read_bytes()).split("\n")
    if linhas and linhas[-1] == "":
        linhas.pop()

    def rejeitar(numero: int, linha: str, motivo: str) -> None:
        resultado.rejeitadas.append(
            LinhaRejeitada(arquivo=arquivo, linha_origem=numero, conteudo=linha, motivo=motivo)
        )

    def adicionar(campos: dict[str, str], numero: int, linha: str, layout: str) -> None:
        if campos["protocolo"]:
            resultado.registros.append(_montar(campos, arquivo, numero, layout))
        else:
            rejeitar(numero, linha, "sem_protocolo")

    for numero, bruta in enumerate(linhas, start=1):
        linha = bruta.rstrip()
        if not linha or _LINHA_CONTROLE.match(linha):
            resultado.ignoradas += 1
            continue

        if ";" in linha and linha.count(";") >= linha.count("|"):
            campos = [c.strip() for c in linha.split(";")]
            if campos[0].lower() == "protocolo":
                nomes = [c.lower() for c in campos]
                if set(COLUNAS_PONTO_VIRGULA) <= set(nomes):
                    cabecalho = nomes
                resultado.ignoradas += 1
                continue
            if len(campos) != len(cabecalho):
                recuperados = None
                if len(campos) == len(cabecalho) - 1:
                    recuperados = _recuperar(_separar_emendas(campos), cabecalho)
                if recuperados is None:
                    rejeitar(numero, linha, "colunas_incorretas")
                    continue
                campos = recuperados
            adicionar(dict(zip(cabecalho, campos, strict=True)), numero, linha, "ponto_virgula")

        elif "|" in linha:
            campos = [c.strip() for c in linha.split("|")]
            if len(campos) != len(COLUNAS_BARRA):
                sem_um_vazio = [campos[:i] + campos[i + 1 :] for i, c in enumerate(campos) if not c]
                recuperados = _recuperar(sem_um_vazio, COLUNAS_BARRA)
                if recuperados is None:
                    rejeitar(numero, linha, "colunas_incorretas")
                    continue
                campos = recuperados
            adicionar(dict(zip(COLUNAS_BARRA, campos, strict=True)), numero, linha, "barra")

        elif _FINAL_POSICIONAL.search(linha) or re.match(r"\d{8}| {8}", linha):
            posicional = _ler_posicional(linha, arquivo, numero)
            if isinstance(posicional, str):
                rejeitar(numero, linha, posicional)
            else:
                resultado.registros.append(posicional)

        else:
            rejeitar(numero, linha, "layout_desconhecido")

    return resultado
