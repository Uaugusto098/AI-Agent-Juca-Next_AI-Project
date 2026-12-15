"""Conversão dos campos brutos para os tipos canônicos. O que não converte vira `None`."""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal

from ..dominio.modelos import PADRAO_CENTRO_CUSTO, Forma, TipoDocumento
from .comprovantes.tipos import ValorBruto

_PROTOCOLO = re.compile(r"PAG-?(\d{4})-?(\d{6})", re.IGNORECASE)
_MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
_ORIGEM_SERIAL_EXCEL = datetime(1899, 12, 30)
_FAIXA_SERIAL = range(30_000, 80_000)  # 1982 a 2119: fora disso o número não é uma data
_HORA = r"(?:[ T](?P<h>\d{2}):(?P<min>\d{2})(?::(?P<s>\d{2})(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
_DATAS = [
    re.compile(rf"(?P<a>\d{{4}})-(?P<m>\d{{2}})-(?P<d>\d{{2}}){_HORA}"),
    re.compile(rf"(?P<d>\d{{2}})/(?P<m>\d{{2}})/(?P<a>\d{{4}}|\d{{2}}){_HORA}"),
    re.compile(rf"(?P<d>\d{{2}})-(?P<m>[a-zç]{{3}})-(?P<a>\d{{4}}){_HORA}", re.IGNORECASE),
    re.compile(rf"(?P<a>\d{{4}})(?P<m>\d{{2}})(?P<d>\d{{2}}){_HORA}"),
]
_VALORES_COM_VIRGULA = re.compile(r"(\d{1,3}(\.\d{3})+|\d+),\d{1,2}")
_VALORES_COM_PONTO = re.compile(r"\d+(\.\d{1,2})?")
_VIA = re.compile(r"([12])(?:\.0)?(?:\s*[ªºa]?\s*via)?", re.IGNORECASE)
_DIGITOS_MINIMOS_BOLETO = 30


def sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def nome_normalizado(nome: str) -> str:
    """Maiúsculas, sem acento e com espaços simples."""
    return " ".join(sem_acento(nome).upper().split())


def protocolo(bruto: str) -> str | None:
    achado = _PROTOCOLO.fullmatch(bruto.strip())
    return f"PAG-{achado[1]}-{achado[2]}" if achado else None


def _de_serial(numero: float) -> datetime | None:
    if int(numero) not in _FAIXA_SERIAL:
        return None
    return _ORIGEM_SERIAL_EXCEL + timedelta(days=numero)


def momento(bruto: ValorBruto) -> datetime | None:
    """Data com hora (usada em `emitido`); sem hora na origem, fica à meia-noite."""
    if isinstance(bruto, datetime):
        return bruto
    if isinstance(bruto, date):
        return datetime(bruto.year, bruto.month, bruto.day)
    if isinstance(bruto, int | float):
        return _de_serial(bruto)
    if bruto is None:
        return None
    texto = bruto.strip()
    if texto.isdigit() and len(texto) == 5:
        return _de_serial(int(texto))
    for formato in _DATAS:
        achado = formato.fullmatch(texto)
        if achado is None:
            continue
        mes = achado["m"].lower()
        if not mes.isdigit():
            mes = str(_MESES.index(mes) + 1) if mes in _MESES else "0"
        ano = int(achado["a"])
        try:
            return datetime(
                ano + 2000 if ano < 100 else ano,
                int(mes),
                int(achado["d"]),
                int(achado["h"] or 0),
                int(achado["min"] or 0),
                int(achado["s"] or 0),
            )
        except ValueError:
            return None
    return None


def data(bruto: ValorBruto) -> date | None:
    convertido = momento(bruto)
    return convertido.date() if convertido else None


def valor(bruto: ValorBruto, *, em_centavos: bool = False) -> Decimal | None:
    """`em_centavos` vale só para o layout posicional."""
    centavo = Decimal("0.01")
    if isinstance(bruto, int | float):
        numero = Decimal(str(bruto))
    elif isinstance(bruto, str):
        texto = re.sub(r"\s|R\$", "", bruto)
        if em_centavos:
            return (Decimal(texto) / 100).quantize(centavo) if texto.isdigit() else None
        if _VALORES_COM_VIRGULA.fullmatch(texto):
            texto = texto.replace(".", "").replace(",", ".")
        elif not _VALORES_COM_PONTO.fullmatch(texto):
            return None
        numero = Decimal(texto)
    else:
        return None
    if em_centavos:
        numero /= 100
    return numero.quantize(centavo) if numero.is_finite() else None


def documento(bruto: ValorBruto) -> tuple[str, TipoDocumento] | None:
    """CPF (11 dígitos) ou CNPJ (14), sem validar dígitos verificadores."""
    if isinstance(bruto, int | float):
        if bruto != int(bruto) or bruto <= 0:
            return None
        digitos = str(int(bruto)).zfill(11)  # o Excel come os zeros à esquerda
    elif isinstance(bruto, str):
        digitos = re.sub(r"[.\-/\s]", "", bruto)
        if not digitos.isdigit():
            return None
    else:
        return None
    if len(digitos) == 11:
        return digitos, "CPF"
    if len(digitos) == 14:
        return digitos, "CNPJ"
    return None


def via(bruto: ValorBruto) -> int | None:
    """Via ausente é a original; texto não reconhecido vira `None`."""
    if bruto is None or str(bruto).strip() == "":
        return 1
    achado = _VIA.fullmatch(str(bruto).strip())
    return int(achado[1]) if achado else None


def forma(bruto: str | None) -> Forma | None:
    texto = nome_normalizado(bruto or "")
    if "PIX" in texto:
        return "PIX"
    if re.search(r"\bTED\b", texto):
        return "TED"
    if texto.startswith("BOL"):
        return "BOLETO"
    return None


def _chave_centro_custo(texto: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", texto.upper())


def variantes_centro_custo(codigos: Iterable[str]) -> dict[str, str]:
    """Grafias aceitas de cada código oficial: sem hífen, com ou sem o prefixo `CC`."""
    variantes: dict[str, str] = {}
    for codigo in codigos:
        chave = _chave_centro_custo(codigo)
        variantes[chave] = variantes[chave.removeprefix("CC")] = codigo
    return variantes


def centro_custo(bruto: str, variantes: Mapping[str, str]) -> str | None:
    """Só reescreve o que corresponde a um código oficial; o já bem formado passa como está."""
    texto = bruto.strip().upper()
    if re.match(PADRAO_CENTRO_CUSTO, texto):
        return texto
    return variantes.get(_chave_centro_custo(texto))


def destino(conta: str | None, codigo_barras: str | None) -> tuple[str | None, str | None]:
    """Devolve (conta, código de barras), movendo o boleto que veio na coluna da conta."""
    if conta is None:
        return None, codigo_barras
    sem_rotulo = re.sub(r"^BOL:\s*", "", conta, flags=re.IGNORECASE)
    digitos = re.sub(r"[.\s-]", "", sem_rotulo)
    e_boleto = sem_rotulo != conta or (
        digitos.isdigit() and len(digitos) >= _DIGITOS_MINIMOS_BOLETO
    )
    if e_boleto:
        return None, codigo_barras or sem_rotulo or None
    return conta, codigo_barras
