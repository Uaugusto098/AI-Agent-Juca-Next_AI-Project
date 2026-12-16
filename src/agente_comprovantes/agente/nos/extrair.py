"""Nó `extrair`: campos do pedido por regex, datas relativas e `rapidfuzz`. Sem LLM.

Ordem: protocolo → datas → valor → fornecedor. Cada achado é "apagado" do texto de
trabalho (trocado por espaços) antes do campo seguinte, para que um dia, um ano ou um
protocolo nunca sejam relidos como valor. Datas relativas usam sempre a data do pedido.
"""

import calendar
import re
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from typing import NamedTuple

from rapidfuzz import fuzz, process

from agente_comprovantes.adaptadores.llm.validacao import (
    tentar_extrair_com_retry,
    validar_saida_llm,
)
from agente_comprovantes.agente.estado import EstadoPedido, registrar
from agente_comprovantes.agente.inedito import tratar_caso_inedito
from agente_comprovantes.dominio.modelos import CampoExtraido, CamposExtraidos, OrigemCampo
from agente_comprovantes.dominio.politica import tem_chave_de_busca
from agente_comprovantes.dominio.portas import MemoriaCasos, ProvedorLLM
from agente_comprovantes.tratamento.normalizacao import nome_normalizado, sem_acento

NO = "extrair"

Intervalo = tuple[date, date]
_CENTAVO = Decimal("0.01")


def _apagar(texto: str, inicio: int, fim: int) -> str:
    return texto[:inicio] + " " * (fim - inicio) + texto[fim:]


# --- protocolo ---------------------------------------------------------------

_PROTOCOLO = re.compile(r"(?<![a-z0-9])pag-\d{4}-\d{6}(?!\d)")


def _ler_protocolo(texto: str) -> tuple[str | None, str]:
    achado = _PROTOCOLO.search(texto)
    if achado is None:
        return None, texto
    return achado.group(0).upper(), _apagar(texto, achado.start(), achado.end())


# --- datas -------------------------------------------------------------------

_MESES = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}
_MES = "(" + "|".join(_MESES) + ")"
_ANOS_PARA_TRAS = 5  # `29/02` sem ano: procura o último ano bissexto


def _dia(ano: int, mes: int, dia: int) -> Intervalo | None:
    try:
        d = date(ano, mes, dia)
    except ValueError:
        return None
    return d, d


def _mes_inteiro(ano: int, mes: int) -> Intervalo | None:
    try:
        return date(ano, mes, 1), date(ano, mes, calendar.monthrange(ano, mes)[1])
    except ValueError:
        return None


def _sem_ano(dia: int, mes: int, referencia: date) -> Intervalo | None:
    """Sem ano o pedido fala de um pagamento passado: ano do pedido ou o anterior."""
    for ano in range(referencia.year, referencia.year - _ANOS_PARA_TRAS, -1):
        achado = _dia(ano, mes, dia)
        if achado is not None and achado[0] <= referencia:
            return achado
    return None


def _iso(m: re.Match[str], _ref: date) -> Intervalo | None:
    return _dia(int(m[1]), int(m[2]), int(m[3]))


def _dma4(m: re.Match[str], _ref: date) -> Intervalo | None:
    return _dia(int(m[3]), int(m[2]), int(m[1]))


def _dma2(m: re.Match[str], _ref: date) -> Intervalo | None:
    return _dia(2000 + int(m[3]), int(m[2]), int(m[1]))


def _dm(m: re.Match[str], ref: date) -> Intervalo | None:
    return _sem_ano(int(m[1]), int(m[2]), ref)


def _dia_mes_extenso(m: re.Match[str], ref: date) -> Intervalo | None:
    mes = _MESES[m[2]]
    if m[3]:
        return _dia(int(m[3]), mes, int(m[1]))
    return _sem_ano(int(m[1]), mes, ref)


def _mes_ano(m: re.Match[str], _ref: date) -> Intervalo | None:
    return _mes_inteiro(int(m[2]), _MESES[m[1]])


_Resolvedor = Callable[[re.Match[str], date], Intervalo | None]

# Do mais específico ao menos: o achado é apagado, então `15/03/2025` não vira `15/03`.
_ABSOLUTAS: list[tuple[re.Pattern[str], _Resolvedor]] = [
    (re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"), _iso),
    (re.compile(r"(?<![\d/])(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?![\d/])"), _dma4),
    (re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{2})(?![\d/])"), _dma2),
    (re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])"), _dm),
    (
        re.compile(rf"(?<!\d)(\d{{1,2}})\s+de\s+{_MES}(?:\s+de\s+(\d{{4}}))?(?!\d)"),
        _dia_mes_extenso,
    ),
    (re.compile(rf"\b{_MES}\s*(?:de\s+|/)\s*(\d{{4}})(?!\d)"), _mes_ano),
]


def _hoje(_m: re.Match[str], ref: date) -> Intervalo:
    return ref, ref


def _ontem(_m: re.Match[str], ref: date) -> Intervalo:
    return ref - timedelta(days=1), ref - timedelta(days=1)


def _anteontem(_m: re.Match[str], ref: date) -> Intervalo:
    return ref - timedelta(days=2), ref - timedelta(days=2)


def _ha_n_dias(m: re.Match[str], ref: date) -> Intervalo:
    d = ref - timedelta(days=int(m[1]))
    return d, d


def _semana_passada(_m: re.Match[str], ref: date) -> Intervalo:
    segunda = ref - timedelta(days=ref.weekday() + 7)
    return segunda, segunda + timedelta(days=6)


def _mes_passado(_m: re.Match[str], ref: date) -> Intervalo:
    ultimo = ref.replace(day=1) - timedelta(days=1)
    return ultimo.replace(day=1), ultimo


def _este_mes(_m: re.Match[str], ref: date) -> Intervalo:
    return ref.replace(day=1), ref.replace(day=calendar.monthrange(ref.year, ref.month)[1])


_RELATIVAS: list[tuple[re.Pattern[str], Callable[[re.Match[str], date], Intervalo]]] = [
    (re.compile(r"\banteontem\b"), _anteontem),
    (re.compile(r"\bontem\b"), _ontem),
    (re.compile(r"\bhoje\b"), _hoje),
    (re.compile(r"\bha\s+(\d{1,3})\s+dias?\b"), _ha_n_dias),
    (re.compile(r"\bsemana\s+passada\b"), _semana_passada),
    (re.compile(r"\bmes\s+passado\b"), _mes_passado),
    (re.compile(r"\b(?:este|esse|neste|nesse)\s+mes\b"), _este_mes),
]


def _ler_data(texto: str, referencia: date) -> tuple[Intervalo | None, str]:
    """Primeira data por posição, absolutas antes das relativas. Devolve o texto sem datas."""
    restante = texto
    absolutas: list[tuple[int, Intervalo]] = []
    for padrao, resolver in _ABSOLUTAS:
        spans = []
        for achado in padrao.finditer(restante):
            spans.append(achado.span())
            intervalo = resolver(achado, referencia)
            if intervalo is not None:
                absolutas.append((achado.start(), intervalo))
        for inicio, fim in spans:
            restante = _apagar(restante, inicio, fim)

    relativas: list[tuple[int, Intervalo]] = []
    for padrao, resolver_relativo in _RELATIVAS:
        spans = []
        for achado in padrao.finditer(restante):
            spans.append(achado.span())
            relativas.append((achado.start(), resolver_relativo(achado, referencia)))
        for inicio, fim in spans:
            restante = _apagar(restante, inicio, fim)

    escolhidas = absolutas or relativas
    if not escolhidas:
        return None, restante
    return min(escolhidas, key=lambda par: par[0])[1], restante


# --- valor -------------------------------------------------------------------

_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?"
_MARCADOR_APROXIMADO = re.compile(
    r"(?:\buns|\bcerca\s+de|\baproximadamente|\bpor\s+volta\s+de|\bem\s+torno\s+de"
    r"|\bmais\s+ou\s+menos|~)\s*$"
)
_VALOR_MIL = re.compile(r"(?<![\d.,])(?:r\$\s*)?(?P<num>\d+(?:[.,]\d+)?)\s*(?:mil|k)\b")
_VALOR_RS = re.compile(rf"r\$\s*(?P<num>{_NUM})")
_VALOR_REAIS = re.compile(rf"(?<![\d.,])(?P<num>{_NUM})\s*reais\b")
_VALOR_DECIMAL = re.compile(r"(?<![\d.,])(?P<num>\d{1,3}(?:\.\d{3})+,\d{1,2}|\d+,\d{1,2})(?![\d,])")
_MARGEM_APROXIMADO = Decimal("0.01")
_JANELA_MARCADOR = 25


class _Valor(NamedTuple):
    posicao: int
    valor: Decimal
    tolerancia: Decimal


def _decimal_ptbr(num: str) -> Decimal:
    return Decimal(num.replace(".", "").replace(",", "."))


def _valor_mil(achado: re.Match[str], _texto: str) -> tuple[Decimal, Decimal | None]:
    """`15,4 mil` → 15400 e meia unidade da última casa declarada (50)."""
    num = achado["num"].replace(",", ".")
    casas = len(num.split(".")[1]) if "." in num else 0
    return Decimal(num) * 1000, Decimal(500) / Decimal(10) ** casas


def _valor_comum(achado: re.Match[str], _texto: str) -> tuple[Decimal, Decimal | None]:
    return _decimal_ptbr(achado["num"]), None


_PADROES_VALOR: list[
    tuple[re.Pattern[str], Callable[[re.Match[str], str], tuple[Decimal, Decimal | None]]]
] = [
    (_VALOR_MIL, _valor_mil),
    (_VALOR_RS, _valor_comum),
    (_VALOR_REAIS, _valor_comum),
    (_VALOR_DECIMAL, _valor_comum),
]


def _ler_valor(texto: str) -> _Valor | None:
    """Primeiro valor por posição. A tolerância só serve para ler o pedido (Regra 5)."""
    restante = texto
    lidos: list[_Valor] = []
    for padrao, interpretar in _PADROES_VALOR:
        spans = []
        for achado in padrao.finditer(restante):
            spans.append(achado.span())
            valor, meia_unidade = interpretar(achado, restante)
            if valor <= 0:
                continue
            valor = valor.quantize(_CENTAVO)
            janela = restante[max(0, achado.start() - _JANELA_MARCADOR) : achado.start()]
            if meia_unidade is not None:
                tolerancia = meia_unidade
            elif _MARCADOR_APROXIMADO.search(janela):
                tolerancia = valor * _MARGEM_APROXIMADO
            else:
                tolerancia = Decimal(0)
            lidos.append(_Valor(achado.start(), valor, tolerancia.quantize(_CENTAVO)))
        for inicio, fim in spans:
            restante = _apagar(restante, inicio, fim)
    return min(lidos, key=lambda v: v.posicao) if lidos else None


# --- fornecedor --------------------------------------------------------------

_CORTE_FUZZY = 88  # ~1 erro de digitação em nomes com 9+ caracteres
_MARGEM_AMBIGUIDADE = 2
_MIN_EXATO = 3
_MIN_FUZZY = 5


def _limpar(texto: str) -> str:
    """Maiúsculas, sem acento e sem pontuação: só tokens separados por espaço."""
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", nome_normalizado(texto)).split())


class _Catalogo(NamedTuple):
    """Cadastro de fornecedores já limpo e indexado: depende só dos nomes, não do pedido."""

    por_chave: dict[str, str]
    exatos: tuple[tuple[str, re.Pattern[str]], ...]  # chave → regex de palavra inteira
    por_tamanho: dict[int, list[str]]  # nº de tokens → chaves candidatas a fuzzy


@lru_cache(maxsize=4)
def _catalogo(fornecedores: tuple[str, ...]) -> _Catalogo:
    # chave limpa → nome conhecido; a ordem (maior primeiro, depois alfabética) desempata.
    por_chave: dict[str, str] = {}
    for nome in sorted(set(fornecedores)):
        chave = _limpar(nome)
        if chave:
            por_chave.setdefault(chave, nome)
    chaves = sorted(por_chave, key=lambda c: (-len(c), c))
    exatos = tuple(
        (chave, re.compile(rf"(?<![A-Z0-9]){re.escape(chave)}(?![A-Z0-9])"))
        for chave in chaves
        if len(chave) >= _MIN_EXATO
    )
    por_tamanho: dict[int, list[str]] = {}
    for chave in chaves:
        if len(chave) >= _MIN_FUZZY:
            por_tamanho.setdefault(len(chave.split()), []).append(chave)
    return _Catalogo(por_chave, exatos, por_tamanho)


def _ler_fornecedor(texto: str, fornecedores: Sequence[str]) -> str | None:
    limpo = _limpar(texto)
    if not limpo:
        return None
    catalogo = _catalogo(tuple(fornecedores))
    por_chave, por_tamanho = catalogo.por_chave, catalogo.por_tamanho

    exatos: list[tuple[int, int, str]] = []
    base = f" {limpo} "
    for chave, padrao in catalogo.exatos:
        achado = padrao.search(base)
        if achado:
            exatos.append((-len(chave), achado.start(), chave))
    if exatos:
        return por_chave[min(exatos)[2]]

    tokens = limpo.split()
    melhor_por_chave: dict[str, float] = {}
    for n_tokens, grupo in por_tamanho.items():
        for i in range(len(tokens) - n_tokens + 1):
            janela = " ".join(tokens[i : i + n_tokens])
            for chave, nota, _ in process.extract(
                janela, grupo, scorer=fuzz.ratio, score_cutoff=_CORTE_FUZZY, limit=None
            ):
                melhor_por_chave[chave] = max(melhor_por_chave.get(chave, 0.0), nota)
    if not melhor_por_chave:
        return None
    ranking = sorted(melhor_por_chave.items(), key=lambda par: (-par[1], -len(par[0]), par[0]))
    if len(ranking) > 1 and ranking[0][1] - ranking[1][1] < _MARGEM_AMBIGUIDADE:
        return None  # dois fornecedores igualmente parecidos: não adivinha
    return por_chave[ranking[0][0]]


# --- nó ----------------------------------------------------------------------


def resolver_expressao_data(expressao: str, referencia: date) -> Intervalo | None:
    """Converte uma expressão de data (relativa ou absoluta) contra `referencia`.

    Mesmo parser do nó; usado para converter a expressão textual devolvida pela LLM.
    """
    return _ler_data(sem_acento(expressao).lower(), referencia)[0]


def resolver_expressao_valor(expressao: str) -> tuple[Decimal, Decimal] | None:
    """Lê o primeiro valor de um texto, devolvendo `(valor, tolerância)`. Mesmo leitor do nó."""
    lido = _ler_valor(sem_acento(expressao).lower())
    return (lido.valor, lido.tolerancia) if lido else None


def _fallback_llm(
    estado: EstadoPedido, provedor: ProvedorLLM, fornecedores_conhecidos: Sequence[str]
) -> EstadoPedido | None:
    """Cascata: só roda sem nenhuma chave. Devolve o estado encerrado se for caso inédito."""
    estado.uso_llm = True
    pedido = estado.pedido
    bruta = tentar_extrair_com_retry(lambda: provedor.extrair(pedido.texto, pedido.data_envio))
    if bruta is None:
        return None  # degradou: segue sem campos e cai em `verificar_info`
    resultado, inicio, fim, tolerancia = validar_saida_llm(
        bruta, pedido.texto, pedido.data_envio, fornecedores_conhecidos
    )
    estado.campos = resultado.campos
    estado.tolerancia_valor = tolerancia
    estado.data_inicio, estado.data_fim = inicio, fim
    estado.tipo_pedido = resultado.tipo_pedido
    if resultado.tipo_pedido != "normal":
        return tratar_caso_inedito(estado, resultado.tipo_pedido)
    return None


def extrair(
    estado: EstadoPedido,
    *,
    fornecedores_conhecidos: Sequence[str],
    provedor_llm: ProvedorLLM | None = None,
    memoria: MemoriaCasos | None = None,
) -> EstadoPedido:
    """Preenche `campos`, `tolerancia_valor`, `data_inicio` e `data_fim`.

    Determinístico primeiro. Sem fornecedor no cadastro, consulta os aliases confirmados pelo
    financeiro (`memoria`). A LLM só entra se há `provedor_llm` e o código não achou nenhuma
    chave de busca; então `uso_llm` fica verdadeiro e a saída passa pela validação.
    """
    texto = sem_acento(estado.pedido.texto).lower()
    referencia = estado.pedido.data_envio.date()

    protocolo, texto = _ler_protocolo(texto)
    intervalo, texto = _ler_data(texto, referencia)
    valor = _ler_valor(texto)
    fornecedor = _ler_fornecedor(estado.pedido.texto, fornecedores_conhecidos)
    origem_fornecedor: OrigemCampo = "cadastro"
    if fornecedor is None and memoria is not None:
        fornecedor = memoria.buscar_alias(estado.pedido.texto)
        origem_fornecedor = "alias"

    estado.campos = CamposExtraidos(
        protocolo=CampoExtraido(valor=protocolo, origem="regex") if protocolo else None,
        fornecedor=(
            CampoExtraido(valor=fornecedor, origem=origem_fornecedor) if fornecedor else None
        ),
        valor=CampoExtraido(valor=valor.valor, origem="regex") if valor else None,
        data=CampoExtraido(valor=intervalo[0], origem="regex") if intervalo else None,
    )
    estado.tolerancia_valor = valor.tolerancia if valor else Decimal(0)
    estado.data_inicio, estado.data_fim = intervalo if intervalo else (None, None)

    if provedor_llm is not None and not tem_chave_de_busca(estado.campos):
        encerrado = _fallback_llm(estado, provedor_llm, fornecedores_conhecidos)
        if encerrado is not None:
            return encerrado

    achados = [nome for nome, campo in estado.campos if campo is not None]
    detalhe = ", ".join(achados) if achados else "nenhum campo"
    registrar(estado, NO, f"{detalhe} (llm)" if estado.uso_llm else detalhe)
    return estado
