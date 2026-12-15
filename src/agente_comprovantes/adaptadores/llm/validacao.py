"""Validação da saída da LLM: schema Pydantic, respaldo no texto e conversão de datas.

A LLM só lê o texto: devolve campos "como escritos" e um `tipo_pedido`. Tudo o que ela
devolve precisa ter respaldo no texto original (anti-alucinação) e as datas relativas voltam
como expressão textual, que o CÓDIGO converte contra `Pedido.data_envio`.

`ResultadoBrutoLLM` é um `ResultadoExtracao` (cumpre a porta `ProvedorLLM`) que carrega a saída
bruta até o nó `extrair`, onde há cadastro de fornecedores para validar. O cache guarda o bruto.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field
from rapidfuzz import fuzz, process

from agente_comprovantes.dominio.modelos import (
    PADRAO_PROTOCOLO,
    CampoExtraido,
    CamposExtraidos,
    ResultadoExtracao,
    TipoPedido,
)
from agente_comprovantes.tratamento.normalizacao import nome_normalizado, sem_acento

_MAX_TEXTO = 300
_CENTAVO = Decimal("0.01")
_CORTE_FUZZY = 88
_MARGEM_AMBIGUIDADE = 2
_MIN_TOKEN = 3
_MIN_TOKEN_FUZZY = 5
_MIN_TOKEN_DATA = 3
_SUFIXOS_SOCIETARIOS = frozenset({"LTDA", "SA", "ME", "EPP", "EIRELI", "CIA", "SS", "MEI"})
_PROTOCOLO_LIVRE = re.compile(r"PAG\D{0,3}(\d{4})\D{0,3}(\d{6})")
_NUMERO_NO_TEXTO = re.compile(r"\d[\d.,]*")


class SaidaBrutaLLM(BaseModel):
    """O JSON que a LLM devolve. Tudo opcional: o que não vier é simplesmente ignorado."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    protocolo: str | None = Field(default=None, max_length=_MAX_TEXTO)
    fornecedor: str | None = Field(default=None, max_length=_MAX_TEXTO)
    valor: str | Decimal | None = Field(default=None)
    expressao_data: str | None = Field(default=None, max_length=_MAX_TEXTO)
    tipo_pedido: TipoPedido = "normal"


class ResultadoBrutoLLM(ResultadoExtracao):
    """Saída bruta embalada como `ResultadoExtracao`; `campos` só é preenchido após validar."""

    campos: CamposExtraidos = Field(default_factory=CamposExtraidos)
    bruta: SaidaBrutaLLM = Field(default_factory=SaidaBrutaLLM)
    tokens_entrada: int = 0
    tokens_saida: int = 0

    @classmethod
    def de_bruta(
        cls, bruta: SaidaBrutaLLM, *, tokens_entrada: int = 0, tokens_saida: int = 0
    ) -> "ResultadoBrutoLLM":
        return cls(
            tipo_pedido=bruta.tipo_pedido,
            bruta=bruta,
            tokens_entrada=tokens_entrada,
            tokens_saida=tokens_saida,
        )


# --- normalização e respaldo -------------------------------------------------------------


def _tokens(texto: str) -> list[str]:
    """Maiúsculas, sem acento, só letras e dígitos."""
    return re.sub(r"[^A-Z0-9]+", " ", sem_acento(texto).upper()).split()


def _compacto(texto: str) -> str:
    return "".join(_tokens(texto))


def _vazio(texto: str | None) -> str | None:
    return texto.strip() or None if texto is not None else None


def _validar_protocolo(bruto: str | None, texto: str) -> str | None:
    limpo = _vazio(bruto)
    if limpo is None:
        return None
    achado = _PROTOCOLO_LIVRE.search(sem_acento(limpo).upper())
    if achado is None:
        return None
    canonico = f"PAG-{achado[1]}-{achado[2]}"
    if not re.fullmatch(PADRAO_PROTOCOLO, canonico):
        return None
    return canonico if f"PAG{achado[1]}{achado[2]}" in _compacto(texto) else None


def _decimal_livre(num: str) -> Decimal | None:
    """`1.234,56`, `1234,56`, `1,234.56` e `1234.56` → `Decimal`. Ambíguo demais → `None`."""
    num = num.strip().rstrip(".,")
    if not num:
        return None
    ponto, virgula = num.rfind("."), num.rfind(",")
    if ponto >= 0 and virgula >= 0:
        decimal, milhar = ("," if virgula > ponto else "."), ("." if virgula > ponto else ",")
        num = num.replace(milhar, "").replace(decimal, ".")
    elif virgula >= 0:
        num = num.replace(",", ".") if num.count(",") == 1 else num.replace(",", "")
    elif ponto >= 0 and (num.count(".") > 1 or re.fullmatch(r"\d{1,3}\.\d{3}", num)):
        num = num.replace(".", "")  # `1.234` e `1.234.567` são milhares em pt-BR
    try:
        return Decimal(num)
    except InvalidOperation:
        return None


def _interpretar_valor(bruto: str | Decimal) -> tuple[Decimal, Decimal] | None:
    """Valor e tolerância (só o leitor determinístico produz tolerância)."""
    from agente_comprovantes.agente.nos.extrair import resolver_expressao_valor

    if isinstance(bruto, Decimal):
        return (bruto, Decimal(0)) if bruto > 0 else None
    lido = resolver_expressao_valor(sem_acento(bruto).lower())
    if lido is not None:
        return lido
    apenas = re.sub(r"(?i)r\$|reais", "", bruto)
    valor = _decimal_livre(apenas)
    return (valor, Decimal(0)) if valor is not None and valor > 0 else None


def _tolerancia_no_texto(valor: Decimal, texto: str) -> Decimal | None:
    """Algum número do texto vale o mesmo (inclui `15 mil` e `2k`). Devolve a tolerância de leitura.

    `None` = sem respaldo. A tolerância só vem do leitor determinístico (aproximado/"mil").
    """
    from agente_comprovantes.agente.nos.extrair import resolver_expressao_valor

    minusculo = sem_acento(texto).lower()
    lido = resolver_expressao_valor(minusculo)
    if lido is not None and lido[0] == valor:
        return lido[1]
    for achado in _NUMERO_NO_TEXTO.finditer(minusculo):
        candidato = _decimal_livre(achado.group(0))
        if candidato is not None and candidato.quantize(_CENTAVO) == valor:
            return Decimal(0)
    return None


def _validar_valor(bruto: str | Decimal | None, texto: str) -> tuple[Decimal, Decimal] | None:
    if bruto is None or (isinstance(bruto, str) and not bruto.strip()):
        return None
    interpretado = _interpretar_valor(bruto)
    if interpretado is None:
        return None
    valor = interpretado[0].quantize(_CENTAVO)
    tolerancia = _tolerancia_no_texto(valor, texto)
    return None if tolerancia is None else (valor, tolerancia.quantize(_CENTAVO))


def _significativos(nome: str) -> list[str]:
    return [t for t in _tokens(nome) if len(t) >= _MIN_TOKEN and t not in _SUFIXOS_SOCIETARIOS]


def _token_no_texto(token: str, tokens_texto: set[str]) -> bool:
    if token in tokens_texto:
        return True
    if len(token) < _MIN_TOKEN_FUZZY:
        return False
    return any(
        len(outro) >= _MIN_TOKEN_FUZZY and fuzz.ratio(token, outro) >= _CORTE_FUZZY
        for outro in tokens_texto
    )


def _casar_fornecedor(nome: str, conhecidos: Sequence[str]) -> str | None:
    """Casa com o cadastro: igualdade, subconjunto único de tokens ou fuzzy sem empate."""
    if not conhecidos:
        return None
    chave = " ".join(_tokens(nome))
    por_chave: dict[str, str] = {}
    for conhecido in sorted(set(conhecidos)):
        por_chave.setdefault(" ".join(_tokens(conhecido)), conhecido)
    if chave in por_chave:
        return por_chave[chave]

    significativos = set(_significativos(nome))
    if significativos:
        contidos = []
        for k, original in por_chave.items():
            do_cadastro = set(_significativos(k))
            if do_cadastro and (significativos <= do_cadastro or do_cadastro <= significativos):
                contidos.append(original)
        if len(contidos) == 1:
            return contidos[0]

    ranking = process.extract(
        chave, list(por_chave), scorer=fuzz.ratio, score_cutoff=_CORTE_FUZZY, limit=2
    )
    if not ranking:
        return None
    if len(ranking) > 1 and ranking[0][1] - ranking[1][1] < _MARGEM_AMBIGUIDADE:
        return None
    return por_chave[ranking[0][0]]


def _validar_fornecedor(bruto: str | None, texto: str, conhecidos: Sequence[str]) -> str | None:
    limpo = _vazio(bruto)
    if limpo is None:
        return None
    significativos = _significativos(limpo)
    if not significativos:
        return None
    tokens_texto = set(_tokens(texto))
    if not all(_token_no_texto(t, tokens_texto) for t in significativos):
        return None
    return _casar_fornecedor(limpo, conhecidos) or nome_normalizado(limpo)


def _validar_data(expressao: str | None, texto: str, referencia: date) -> tuple[date, date] | None:
    from agente_comprovantes.agente.nos.extrair import resolver_expressao_data

    limpa = _vazio(expressao)
    if limpa is None:
        return None
    tokens_texto = set(_tokens(texto))
    relevantes = [t for t in _tokens(limpa) if len(t) >= _MIN_TOKEN_DATA or t.isdigit()]
    if not relevantes or not all(t in tokens_texto for t in relevantes):
        return None
    return resolver_expressao_data(sem_acento(limpa).lower(), referencia)


# --- API pública -----------------------------------------------------------------------


def validar_saida_llm(
    bruta: SaidaBrutaLLM,
    texto_original: str,
    data_envio: datetime,
    fornecedores_conhecidos: Sequence[str] = (),
) -> tuple[ResultadoExtracao, date | None, date | None, Decimal]:
    """Descarta o que não consta no texto. Devolve `(resultado, data_inicio, data_fim, tolerância)`.

    `tipo_pedido` passa direto: só empurra o pedido para `escalar`, a direção segura.
    """
    protocolo = _validar_protocolo(bruta.protocolo, texto_original)
    fornecedor = _validar_fornecedor(bruta.fornecedor, texto_original, fornecedores_conhecidos)
    valor = _validar_valor(bruta.valor, texto_original)
    intervalo = _validar_data(bruta.expressao_data, texto_original, data_envio.date())

    campos = CamposExtraidos(
        protocolo=CampoExtraido(valor=protocolo, origem="llm") if protocolo else None,
        fornecedor=CampoExtraido(valor=fornecedor, origem="llm") if fornecedor else None,
        valor=CampoExtraido(valor=valor[0], origem="llm") if valor else None,
        data=CampoExtraido(valor=intervalo[0], origem="llm") if intervalo else None,
    )
    resultado = ResultadoExtracao(campos=campos, tipo_pedido=bruta.tipo_pedido)
    inicio, fim = intervalo if intervalo else (None, None)
    return resultado, inicio, fim, valor[1] if valor else Decimal(0)


def _como_bruta(retorno: object) -> SaidaBrutaLLM:
    if isinstance(retorno, ResultadoBrutoLLM):
        return retorno.bruta
    if isinstance(retorno, ResultadoExtracao):
        # `ResultadoBrutoLLM` já foi tratado acima. Um resultado simples e vazio é o provedor
        # dizendo "degradei": segue sem campos, sem repetir a chamada (custo).
        if retorno.campos == CamposExtraidos() and retorno.tipo_pedido == "normal":
            return SaidaBrutaLLM()
        raise TypeError("resultado simples com campos não é saída bruta de LLM")
    if isinstance(retorno, SaidaBrutaLLM):
        return retorno
    if isinstance(retorno, str | bytes | bytearray):
        return SaidaBrutaLLM.model_validate_json(retorno)
    if isinstance(retorno, Mapping):
        return SaidaBrutaLLM.model_validate(retorno)
    raise TypeError(f"retorno de provedor não suportado: {type(retorno).__name__}")


def tentar_extrair_com_retry(
    chamar: Callable[[], object], *, tentativas: int = 2
) -> SaidaBrutaLLM | None:
    """Chama o provedor até `tentativas` vezes. JSON inválido ou erro → `None`, nunca exceção."""
    for _ in range(max(1, tentativas)):
        try:
            return _como_bruta(chamar())
        except Exception:  # JSON/validação/erro do provedor: tenta de novo, depois degrada
            continue
    return None
