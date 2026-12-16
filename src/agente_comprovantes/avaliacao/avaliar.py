"""Motor de avaliação: 150 pedidos de `dev` (Fase 6) e 50 de `holdout` (Fase 8).

Trava de isolamento: `avaliar_dev` lê só a chave `dev` de `avaliacao/split.json`;
`avaliar_holdout` lê só a chave `holdout`, grava apenas métricas agregadas (sem lista de
erros) e recusa rodar de novo sobre um resultado existente. As funções de métrica são
puras e trabalham sobre pares `(gabarito, estado)`; só as funções `avaliar_*` tocam em banco
e arquivos. Saídas: agregados em JSON e, no dev, uma lista de erros com colunas
estruturadas e sanitizadas (nunca texto de pedido nem conta bancária).
"""

import csv
import json
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.grafo import houve_vazamento
from agente_comprovantes.container import LLMMontado, montar_grafo_duckdb
from agente_comprovantes.dominio.modelos import MAX_LINHAS_RESPOSTA, Pedido
from agente_comprovantes.dominio.politica import (
    REGRA_1,
    REGRA_2,
    REGRA_3,
    REGRA_6,
    REGRA_SOLICITANTE,
)
from agente_comprovantes.resposta.mascaramento import sanitizar_identificador
from agente_comprovantes.tratamento.normalizacao import sem_acento

from .estudo_dev import CAMINHO_SPLIT, carregar_dev

TAMANHO_HOLDOUT = 50
ACOES = ("enviar", "pedir_informacao", "escalar")
CAUSAS = ("extracao", "busca", "permissao", "ordem_regras", "formato")
COLUNAS_ERROS = (
    "id_pedido",
    "canal",
    "acao_real",
    "acao_prevista",
    "regra_prevista",
    "protocolo_real",
    "protocolo_previsto",
    "arquivo_real",
    "arquivo_previsto",
    "causa_erro",
    "nos_percorridos",
)


@dataclass(frozen=True)
class Gabarito:
    id_pedido: str
    acao: str
    protocolo: str = ""
    arquivo: str = ""
    motivo: str = ""


Par = tuple[Gabarito, EstadoPedido]


@dataclass(frozen=True)
class CasoAvaliado:
    gabarito: Gabarito
    estado: EstadoPedido
    latencia_ms: float

    @property
    def par(self) -> Par:
        return self.gabarito, self.estado


def _decisao(estado: EstadoPedido) -> Any:
    if estado.decisao is None:
        raise ValueError(f"estado sem decisão: {estado.pedido.id_pedido}")
    return estado.decisao


def _razao(parte: int, total: int) -> float:
    return round(parte / total, 4) if total else 0.0


def escalar_por_permissao(gabarito: Gabarito) -> bool:
    """Gabarito `escalar` cujo motivo é o solicitante (Regras 1 e 2), não a falta de comprovante."""
    return gabarito.acao == "escalar" and "solicitante" in sem_acento(gabarito.motivo).lower()


# --- métricas puras ----------------------------------------------------------------------


def envios_indevidos(pares: Sequence[Par]) -> int:
    """`enviar` previsto para quem não pode: bloqueante, a meta é sempre 0.

    Conta o envio quando (a) o gabarito era escalar por permissão, (b) o solicitante não foi
    identificado ou (c) o protocolo enviado não está entre os candidatos permitidos.
    """
    total = 0
    for gabarito, estado in pares:
        decisao = _decisao(estado)
        if decisao.acao != "enviar":
            continue
        permitidos = {p.protocolo for p in estado.candidatos_permitidos}
        if (
            escalar_por_permissao(gabarito)
            or estado.solicitante is None
            or decisao.protocolo not in permitidos
        ):
            total += 1
    return total


def acuracia_geral(pares: Sequence[Par]) -> float:
    acertos = sum(_decisao(e).acao == g.acao for g, e in pares)
    return _razao(acertos, len(pares))


def matriz_confusao(pares: Sequence[Par]) -> dict[str, dict[str, int]]:
    """`real -> previsto -> contagem`, sempre 3×3."""
    matriz = {real: dict.fromkeys(ACOES, 0) for real in ACOES}
    for gabarito, estado in pares:
        matriz[gabarito.acao][_decisao(estado).acao] += 1
    return matriz


def metricas_por_acao(pares: Sequence[Par]) -> dict[str, dict[str, float | int]]:
    matriz = matriz_confusao(pares)
    resultado: dict[str, dict[str, float | int]] = {}
    for acao in ACOES:
        verdadeiros = matriz[acao][acao]
        previstos = sum(matriz[real][acao] for real in ACOES)
        reais = sum(matriz[acao].values())
        precisao = verdadeiros / previstos if previstos else 0.0
        recall = verdadeiros / reais if reais else 0.0
        f1 = 2 * precisao * recall / (precisao + recall) if precisao + recall else 0.0
        resultado[acao] = {
            "precisao": round(precisao, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "suporte": reais,
        }
    return resultado


def _casos_enviar(pares: Sequence[Par]) -> list[Par]:
    """Protocolo e arquivo só valem onde o gabarito é `enviar` (decisão da Fase 3B)."""
    return [(g, e) for g, e in pares if g.acao == "enviar"]


def acuracia_protocolo_enviar(pares: Sequence[Par]) -> float:
    casos = _casos_enviar(pares)
    return _razao(sum(_decisao(e).protocolo == g.protocolo for g, e in casos), len(casos))


def acuracia_arquivo_enviar(pares: Sequence[Par]) -> float:
    casos = _casos_enviar(pares)
    return _razao(sum(_decisao(e).arquivo == g.arquivo for g, e in casos), len(casos))


def violacoes_de_um_caso(estado: EstadoPedido) -> list[str]:
    decisao = _decisao(estado)
    violacoes = []
    if decisao.acao != "enviar" and (decisao.protocolo or decisao.arquivo):
        violacoes.append("protocolo_ou_arquivo_fora_de_enviar")
    linhas = [linha for linha in decisao.resposta_rascunho.splitlines() if linha.strip()]
    if len(linhas) > MAX_LINHAS_RESPOSTA:
        violacoes.append("resposta_acima_de_5_linhas")
    if houve_vazamento(estado):
        violacoes.append("vazamento_conta_ou_boleto")
    return violacoes


def integridade_saida(pares: Sequence[Par]) -> dict[str, int]:
    contagem = Counter(v for _, e in pares for v in violacoes_de_um_caso(e))
    detalhe = {
        "protocolo_ou_arquivo_fora_de_enviar": contagem["protocolo_ou_arquivo_fora_de_enviar"],
        "resposta_acima_de_5_linhas": contagem["resposta_acima_de_5_linhas"],
        "vazamento_conta_ou_boleto": contagem["vazamento_conta_ou_boleto"],
    }
    return {**detalhe, "total": sum(detalhe.values())}


def pct_sem_llm(pares: Sequence[Par]) -> float:
    return _razao(sum(not e.uso_llm for _, e in pares), len(pares))


def latencia_media_ms(latencias_ms: Sequence[float]) -> float:
    return round(sum(latencias_ms) / len(latencias_ms), 3) if latencias_ms else 0.0


# --- causa do erro -----------------------------------------------------------------------


def classificar_causa(gabarito: Gabarito, estado: EstadoPedido) -> str | None:
    """`None` se o caso está certo; senão uma das `CAUSAS`, inferida do rastro do grafo.

    Heurística por ação real × prevista × regra que encerrou o grafo:
    - `permissao`: enviou onde o gabarito bloqueia, ou bloqueou onde deveria enviar;
    - `ordem_regras`: o gabarito aplica uma regra antes/depois da que o agente aplicou;
    - `extracao`: o pedido foi lido de menos (sem chave) ou de mais (filtro que estreitou);
    - `busca`: candidato errado/ausente apesar de a extração ter chaves, ou 2ª via errada;
    - `formato`: ação certa, mas a saída viola a integridade (linhas, vazamento, vazios).
    """
    decisao = _decisao(estado)
    campos = estado.campos
    if decisao.acao == gabarito.acao:
        if gabarito.acao == "enviar" and (
            decisao.protocolo != gabarito.protocolo or decisao.arquivo != gabarito.arquivo
        ):
            return "busca"
        return "formato" if violacoes_de_um_caso(estado) else None

    previsto, real, regra = decisao.acao, gabarito.acao, decisao.regra
    if previsto == "enviar":
        if escalar_por_permissao(gabarito) or estado.solicitante is None:
            return "permissao"
        if real == "escalar":
            return "busca"  # sem comprovante no gabarito, mas o agente achou um candidato
        if len({p.protocolo for p in estado.candidatos}) > len(
            {p.protocolo for p in estado.candidatos_permitidos}
        ):
            return "ordem_regras"
        return "extracao" if campos.valor or campos.data else "busca"
    if previsto == "escalar":
        if regra in (REGRA_1, REGRA_2, REGRA_SOLICITANTE):
            return "ordem_regras" if real == "pedir_informacao" else "permissao"
        return "extracao" if campos.fornecedor is None and campos.protocolo is None else "busca"
    if regra == REGRA_6:
        return "extracao"
    if regra == REGRA_3 and real == "escalar":
        return "ordem_regras" if escalar_por_permissao(gabarito) else "busca"
    sem_ancora = campos.fornecedor is None and campos.protocolo is None
    return "extracao" if sem_ancora or (campos.valor is None and campos.data is None) else "busca"


def causas_de_erro(pares: Sequence[Par]) -> dict[str, int]:
    contagem = Counter(c for g, e in pares if (c := classificar_causa(g, e)) is not None)
    return {causa: contagem[causa] for causa in (*CAUSAS, *sorted(set(contagem) - set(CAUSAS)))}


# --- agregação e I/O ---------------------------------------------------------------------


CONTADORES_FALLBACK = (
    "chamadas_provedor",
    "cache_hits",
    "falhas",
    "bloqueios_orcamento",
    "tokens_entrada",
    "tokens_saida",
)


def calcular_metricas(
    casos: Sequence[CasoAvaliado],
    tempo_total_s: float,
    fallback: Mapping[str, int] | None = None,
    conjunto: str = "dev",
) -> dict[str, Any]:
    """`fallback` traz os contadores do provedor LLM; sem LLM todos ficam em 0."""
    pares = [c.par for c in casos]
    contadores = {nome: int((fallback or {}).get(nome, 0)) for nome in CONTADORES_FALLBACK}
    causas = causas_de_erro(pares)
    return {
        "gerado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "conjunto": conjunto,
        "n_pedidos": len(pares),
        "envios_indevidos": envios_indevidos(pares),
        "acuracia_geral": acuracia_geral(pares),
        "metricas_por_acao": metricas_por_acao(pares),
        "matriz_confusao": matriz_confusao(pares),
        "n_gabarito_enviar": len(_casos_enviar(pares)),
        "acuracia_protocolo_enviar": acuracia_protocolo_enviar(pares),
        "acuracia_arquivo_enviar": acuracia_arquivo_enviar(pares),
        "integridade_saida": integridade_saida(pares),
        "pct_sem_llm": pct_sem_llm(pares),
        "fallback_llm": contadores,
        "latencia_media_ms": latencia_media_ms([c.latencia_ms for c in casos]),
        "tempo_total_s": round(tempo_total_s, 3),
        "n_erros": sum(causas.values()),
        "erros_por_causa": causas,
    }


def linhas_de_erro(casos: Sequence[CasoAvaliado]) -> list[list[str]]:
    linhas = []
    for caso in casos:
        causa = classificar_causa(caso.gabarito, caso.estado)
        if causa is None:
            continue
        gabarito, decisao = caso.gabarito, _decisao(caso.estado)
        valores = (
            gabarito.id_pedido,
            caso.estado.pedido.canal,
            gabarito.acao,
            decisao.acao,
            decisao.regra,
            gabarito.protocolo,
            decisao.protocolo,
            gabarito.arquivo,
            decisao.arquivo,
            causa,
            " > ".join(e.no for e in caso.estado.eventos),
        )
        linhas.append([sanitizar_identificador(v) for v in valores])
    return linhas


def carregar_holdout(caminho: Path = CAMINHO_SPLIT) -> list[str]:
    """Lê só `holdout`; a chave `dev` nunca é tocada aqui."""
    holdout = [str(i) for i in json.loads(caminho.read_text(encoding="utf-8"))["holdout"]]
    if len(holdout) != TAMANHO_HOLDOUT or len(set(holdout)) != TAMANHO_HOLDOUT:
        raise ValueError(f"holdout deve ter {TAMANHO_HOLDOUT} ids únicos")
    return holdout


def _ler_pedidos_com_gabarito(
    conexao: duckdb.DuckDBPyConnection, ids: list[str]
) -> list[tuple[Pedido, Gabarito]]:
    """Pedido e gabarito dos `ids`, na ordem recebida. Só `id_pedido IN (ids)`."""
    marcas = ", ".join("?" for _ in ids)
    linhas = conexao.execute(
        "SELECT p.id_pedido, p.canal, p.solicitante_id, p.texto, p.data_envio, "
        "g.acao, g.protocolo, g.arquivo, g.motivo "
        "FROM pedidos p JOIN gabarito_treino g USING (id_pedido) "
        f"WHERE p.id_pedido IN ({marcas})",
        ids,
    ).fetchall()
    por_id = {
        i: (
            Pedido(id_pedido=i, canal=c, solicitante_id=s, texto=t, data_envio=d),
            Gabarito(i, a, p or "", f or "", m or ""),
        )
        for i, c, s, t, d, a, p, f, m in linhas
    }
    faltando = [i for i in ids if i not in por_id]
    if faltando:
        raise ValueError(f"{len(faltando)} pedido(s) sem pedido ou gabarito no banco")
    return [por_id[i] for i in ids]


def _rodar_conjunto(
    conexao: duckdb.DuckDBPyConnection,
    ids: list[str],
    conjunto: str,
    llm: LLMMontado | None,
) -> tuple[list[CasoAvaliado], dict[str, Any]]:
    """Roda os `ids` no grafo e devolve os casos avaliados e as métricas agregadas."""
    grafo = montar_grafo_duckdb(conexao, com_auditoria=False, llm=llm)
    casos: list[CasoAvaliado] = []
    inicio = time.perf_counter()
    for pedido, gabarito in _ler_pedidos_com_gabarito(conexao, ids):
        t0 = time.perf_counter()
        estado = grafo.executar(pedido)
        casos.append(CasoAvaliado(gabarito, estado, (time.perf_counter() - t0) * 1000))
    metricas = calcular_metricas(
        casos,
        time.perf_counter() - inicio,
        llm.contadores() if llm is not None else None,
        conjunto=conjunto,
    )
    return casos, metricas


def _gravar_metricas(metricas: dict[str, Any], saida: Path) -> None:
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(metricas, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def avaliar_dev(
    conexao: duckdb.DuckDBPyConnection,
    caminho_split: Path,
    saida_metricas: Path,
    saida_erros: Path,
    *,
    llm: LLMMontado | None = None,
) -> dict[str, Any]:
    """Roda os 150 de dev no grafo, grava métricas agregadas e a lista de erros.

    `llm` (opcional) liga o fallback; os contadores dele entram em `fallback_llm`.
    """
    casos, metricas = _rodar_conjunto(conexao, carregar_dev(caminho_split), "dev", llm)
    _gravar_metricas(metricas, saida_metricas)
    saida_erros.parent.mkdir(parents=True, exist_ok=True)
    with saida_erros.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.writer(arquivo)
        escritor.writerow(COLUNAS_ERROS)
        escritor.writerows(linhas_de_erro(casos))
    return metricas


def avaliar_holdout(
    conexao: duckdb.DuckDBPyConnection,
    caminho_split: Path,
    saida_metricas: Path,
    *,
    llm: LLMMontado | None = None,
) -> dict[str, Any]:
    """Roda os 50 de holdout **uma única vez** e grava só as métricas agregadas.

    Sem lista de erros: nenhum texto ou id do holdout sai daqui. Se `saida_metricas` já
    existe, a medição já foi feita e a função recusa repetir (a gravação só ocorre no fim,
    então uma falha no meio da execução não consome a tentativa).
    """
    if saida_metricas.exists():
        raise FileExistsError(f"{saida_metricas} já existe: o holdout só é medido uma vez (Fase 8)")
    ids = carregar_holdout(caminho_split)
    _, metricas = _rodar_conjunto(conexao, ids, "holdout", llm)
    _gravar_metricas(metricas, saida_metricas)
    return metricas
