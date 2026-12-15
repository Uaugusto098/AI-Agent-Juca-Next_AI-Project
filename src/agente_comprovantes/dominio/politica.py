"""As 6 regras da política como funções puras e a ordem em `decidir`.

Módulo puro: sem banco, rede, LLM ou IO. Tudo entra por parâmetro. A área do
solicitante vem do cadastro, nunca do texto do pedido (defesa contra prompt injection).
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import datetime

from agente_comprovantes.dominio.modelos import (
    CamposExtraidos,
    CentroCusto,
    Decisao,
    Pagamento,
    Solicitante,
)

REGRA_SOLICITANTE = "solicitante_desconhecido"
REGRA_1 = "regra_1_folha_restrito"
REGRA_2 = "regra_2_area_dona"
REGRA_3 = "regra_3_mais_de_um_pagamento"
REGRA_5 = "regra_5_sem_comprovante"
REGRA_6 = "regra_6_informacao_minima"
REGRA_ENVIO = "envio_permitido"

_MASCARA_BOLETO = "[código de barras omitido]"
_MIN_DIGITOS_BOLETO = 20  # código de barras tem 44 dígitos e a linha digitável 47


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


# --- Regra 1: folha / centro restrito ---------------------------------------


def areas_permitidas_restrito(centro: CentroCusto) -> frozenset[str]:
    """Áreas liberadas pela coluna `restrito` (ex.: "sim (RH e Finanças)" → {rh, financas}).

    Centro não restrito devolve conjunto vazio. Restrito sem lista entre parênteses
    também: ninguém é liberado.
    """
    if not centro.e_restrito:
        return frozenset()
    achado = re.search(r"\(([^)]*)\)", centro.restrito)
    if achado is None:
        return frozenset()
    partes = re.split(r"\s*(?:,|;|/|&|\be\b|\band\b)\s*", _normalizar(achado.group(1)))
    return frozenset(parte for parte in partes if parte)


def pode_ver_folha(
    solicitante: Solicitante, pagamento: Pagamento, centros: Mapping[str, CentroCusto]
) -> bool:
    """Regra 1. Centro restrito só libera as áreas listadas em `restrito`.

    Centro não restrito não bloqueia aqui (segue para a Regra 2). Centro ausente do
    cadastro bloqueia.
    """
    centro = centros.get(pagamento.centro_custo)
    if centro is None:
        return False
    if not centro.e_restrito:
        return True
    return _normalizar(solicitante.area) in areas_permitidas_restrito(centro)


# --- Regra 2: área dona -----------------------------------------------------


def e_area_dona(
    solicitante: Solicitante, pagamento: Pagamento, centros: Mapping[str, CentroCusto]
) -> bool:
    """Regra 2. A área do solicitante tem de ser a dona do centro de custo do pagamento."""
    centro = centros.get(pagamento.centro_custo)
    if centro is None:
        return False
    return _normalizar(solicitante.area) == _normalizar(centro.area_dona)


def tem_permissao(
    solicitante: Solicitante, pagamento: Pagamento, centros: Mapping[str, CentroCusto]
) -> tuple[bool, str]:
    """Combina as Regras 1 e 2 e devolve (permitido, regra que decidiu).

    Centro restrito decide só pela Regra 1; os demais, só pela Regra 2. Assim Finanças
    só entra onde a coluna `restrito` a lista.
    """
    centro = centros.get(pagamento.centro_custo)
    if centro is not None and centro.e_restrito:
        return pode_ver_folha(solicitante, pagamento, centros), REGRA_1
    return e_area_dona(solicitante, pagamento, centros), REGRA_2


# --- Regra 3: mais de um pagamento ------------------------------------------


def _chave_via(pagamento: Pagamento) -> tuple[int, datetime]:
    return (pagamento.via, pagamento.emitido or datetime.min)


def pagamentos_distintos(candidatos: Sequence[Pagamento]) -> list[Pagamento]:
    """Regra 3. Um item por protocolo; vias do mesmo protocolo são o mesmo pagamento.

    Entre vias vale a 2ª; entre várias 2ªs, a de `emitido` mais recente. A ordem da
    primeira aparição de cada protocolo é preservada.
    """
    escolhidos: dict[str, Pagamento] = {}
    for pagamento in candidatos:
        atual = escolhidos.get(pagamento.protocolo)
        if atual is None or _chave_via(pagamento) > _chave_via(atual):
            escolhidos[pagamento.protocolo] = pagamento
    return list(escolhidos.values())


# --- Regra 4: dados bancários -----------------------------------------------


def mascarar_conta(conta: str | None) -> str:
    """Regra 4. No máximo os 4 últimos dígitos (`****-4521`); nunca mais que 4 seguidos."""
    digitos = re.sub(r"\D", "", conta or "")
    if len(digitos) <= 4:
        return "****"
    return f"****-{digitos[-4:]}"


def omitir_boleto(texto: str, codigo_barras: str | None = None) -> str:
    """Regra 4. Remove o código de barras informado e qualquer linha digitável longa."""
    resultado = texto
    digitos = re.sub(r"\D", "", codigo_barras or "")
    if digitos:
        padrao = r"[\s.\-]?".join(re.escape(d) for d in digitos)
        resultado = re.sub(padrao, _MASCARA_BOLETO, resultado)
    if codigo_barras and codigo_barras.strip():
        resultado = resultado.replace(codigo_barras.strip(), _MASCARA_BOLETO)
    return re.sub(rf"\d(?:[\s.\-]?\d){{{_MIN_DIGITOS_BOLETO - 1},}}", _MASCARA_BOLETO, resultado)


# --- Regra 5: sem comprovante -----------------------------------------------


def nenhum_candidato(candidatos: Sequence[Pagamento]) -> bool:
    """Regra 5. Zero candidatos: escalar, sem aproximar nenhum registro."""
    return len(candidatos) == 0


# --- Regra 6: informação mínima ---------------------------------------------


def tem_chave_de_busca(campos: CamposExtraidos) -> bool:
    """Regra 6. Há ao menos um campo útil para localizar o pagamento."""
    return any(
        c is not None for c in (campos.protocolo, campos.fornecedor, campos.valor, campos.data)
    )


# --- Ordem das regras (único lugar) -----------------------------------------


def decidir(
    solicitante: Solicitante | None,
    campos: CamposExtraidos,
    candidatos: Sequence[Pagamento],
    centros: Mapping[str, CentroCusto],
) -> Decisao:
    """Aplica as regras na ordem validada nos 150 de dev.

    1. solicitante desconhecido → escalar
    2. sem chave de busca → pedir_informacao (Regra 6)
    3. zero candidatos → escalar (Regra 5)
    4. permissão (Regras 1 e 2) ANTES da ambiguidade; nenhum permitido → escalar
    5. mais de um pagamento distinto permitido → pedir_informacao (Regra 3)
    6. exatamente um → enviar

    Fora de `enviar`, `protocolo` e `arquivo` ficam vazios (a Decisao também exige).
    """
    if solicitante is None:
        return Decisao(
            acao="escalar",
            motivo="Solicitante não identificado pela chave oficial; escalar para o financeiro.",
            regra=REGRA_SOLICITANTE,
        )

    if not tem_chave_de_busca(campos):
        return Decisao(
            acao="pedir_informacao",
            motivo="Pedido sem dados para identificar o pagamento; perguntar data ou valor.",
            regra=REGRA_6,
        )

    if nenhum_candidato(candidatos):
        return Decisao(
            acao="escalar",
            motivo="Nenhum comprovante correspondente nos arquivos; escalar para o financeiro.",
            regra=REGRA_5,
        )

    avaliados = [(p, *tem_permissao(solicitante, p, centros)) for p in candidatos]
    permitidos = [p for p, ok, _ in avaliados if ok]
    if not permitidos:
        regra = avaliados[0][2]
        motivo = (
            f"Centro de custo restrito; a área {solicitante.area} não está entre as autorizadas."
            if regra == REGRA_1
            else f"Pagamento fora da área do solicitante ({solicitante.area}); "
            "escalar para o financeiro."
        )
        return Decisao(acao="escalar", motivo=motivo, regra=regra)

    unicos = pagamentos_distintos(permitidos)
    if len(unicos) > 1:
        return Decisao(
            acao="pedir_informacao",
            motivo="Há mais de um pagamento possível; perguntar data ou valor.",
            regra=REGRA_3,
        )

    unico = unicos[0]
    return Decisao(
        acao="enviar",
        protocolo=unico.protocolo,
        arquivo=unico.arquivo,
        motivo="Pagamento único identificado; solicitante autorizado para o centro de custo.",
        regra=REGRA_ENVIO,
    )
