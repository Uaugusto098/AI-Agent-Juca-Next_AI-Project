"""Previsão dos pedidos sem gabarito e geração de `resultados/predicoes.csv` (Fase 8).

Pipeline congelado da Fase 7C: o grafo roda sem auditoria, sem memória e sem aliases. O CSV
copia o cabeçalho de `respostas_treino.csv` e é gravado com `csv.writer` (aspas), num arquivo
temporário trocado só no fim. Todas as saídas de resumo são agregados: nunca texto de pedido,
conta bancária ou código de barras.
"""

import csv
import json
import os
import time
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from agente_comprovantes.config import Configuracao
from agente_comprovantes.container import LLMMontado, montar_grafo_duckdb, montar_provedor_llm
from agente_comprovantes.dominio.modelos import Pedido

from .avaliar import ACOES, violacoes_de_um_caso

TAMANHO_LOTE_LEITURA = 500
VIOLACOES = (
    "protocolo_ou_arquivo_fora_de_enviar",
    "resposta_acima_de_5_linhas",
    "vazamento_conta_ou_boleto",
)


def ler_cabecalho_treino(caminho_treino: Path) -> list[str]:
    """Só a primeira linha de `respostas_treino.csv`: o cabeçalho exato, sem tocar nos dados."""
    with caminho_treino.open(encoding="utf-8-sig", newline="") as arquivo:
        return next(csv.reader(arquivo))


def ids_a_prever(conexao: duckdb.DuckDBPyConnection) -> list[str]:
    """Pedidos sem gabarito, em ordem de `id_pedido`."""
    linhas = conexao.execute(
        "SELECT id_pedido FROM pedidos "
        "WHERE id_pedido NOT IN (SELECT id_pedido FROM gabarito_treino) ORDER BY id_pedido"
    ).fetchall()
    return [str(linha[0]) for linha in linhas]


def ids_do_gabarito(conexao: duckdb.DuckDBPyConnection) -> set[str]:
    return {str(i[0]) for i in conexao.execute("SELECT id_pedido FROM gabarito_treino").fetchall()}


def _ler_lote(conexao: duckdb.DuckDBPyConnection, ids: Sequence[str]) -> list[Pedido]:
    marcas = ", ".join("?" for _ in ids)
    linhas = conexao.execute(
        "SELECT id_pedido, canal, solicitante_id, texto, data_envio "
        f"FROM pedidos WHERE id_pedido IN ({marcas})",
        list(ids),
    ).fetchall()
    por_id = {
        i: Pedido(id_pedido=i, canal=c, solicitante_id=s, texto=t, data_envio=d)
        for i, c, s, t, d in linhas
    }
    faltando = [i for i in ids if i not in por_id]
    if faltando:
        raise ValueError(f"{len(faltando)} pedido(s) sumiram da tabela pedidos")
    return [por_id[i] for i in ids]


def _razao(parte: int, total: int) -> float:
    return round(parte / total, 4) if total else 0.0


def validar_csv_predicoes(
    caminho_csv: Path,
    ids_gabarito: set[str],
    cabecalho_esperado: list[str],
    total_esperado: int | None = None,
) -> dict[str, Any]:
    """Relê o CSV e conta cada tipo de problema. `ok` só se todas as contagens forem 0."""
    with caminho_csv.open(encoding="utf-8", newline="") as arquivo:
        leitor = csv.reader(arquivo)
        cabecalho = next(leitor, [])
        linhas = list(leitor)

    ids = [linha[0] if linha else "" for linha in linhas]
    problemas = {
        "cabecalho_diferente": int(cabecalho != cabecalho_esperado),
        "total_diferente_do_esperado": int(
            total_esperado is not None and len(linhas) != total_esperado
        ),
        "linhas_com_colunas_erradas": sum(
            len(linha) != len(cabecalho_esperado) for linha in linhas
        ),
        "ids_duplicados": len(ids) - len(set(ids)),
        "ids_do_gabarito": len(set(ids) & ids_gabarito),
        "acao_invalida": 0,
        "protocolo_ou_arquivo_fora_de_enviar": 0,
        "enviar_sem_protocolo_ou_arquivo": 0,
    }
    distribuicao: Counter[str] = Counter()
    for linha in linhas:
        if len(linha) != len(cabecalho_esperado):
            continue
        _, acao, protocolo, nome_arquivo, _ = linha
        distribuicao[acao] += 1
        if acao not in ACOES:
            problemas["acao_invalida"] += 1
        elif acao == "enviar":
            problemas["enviar_sem_protocolo_ou_arquivo"] += int(not protocolo or not nome_arquivo)
        else:
            problemas["protocolo_ou_arquivo_fora_de_enviar"] += int(bool(protocolo or nome_arquivo))
    return {
        "ok": not any(problemas.values()),
        "total_linhas": len(linhas),
        "problemas": problemas,
        "distribuicao_acao": dict(sorted(distribuicao.items())),
    }


def _escrever_csv(caminho: Path, cabecalho: list[str], linhas: list[list[str]]) -> None:
    """Grava num temporário vizinho e troca no fim: uma falha não deixa CSV parcial."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name(caminho.name + ".tmp")
    with temporario.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.writer(arquivo)
        escritor.writerow(cabecalho)
        escritor.writerows(linhas)
    os.replace(temporario, caminho)


def executar_previsao(
    conexao: duckdb.DuckDBPyConnection,
    *,
    caminho_saida: Path,
    caminho_metricas: Path,
    caminho_treino: Path,
    com_llm: bool = True,
    max_chamadas: int = 600,
    llm: LLMMontado | None = None,
    conexao_cache: duckdb.DuckDBPyConnection | None = None,
    configuracao: Configuracao | None = None,
    total_esperado: int | None = None,
) -> dict[str, Any]:
    """Roda os pedidos sem gabarito no grafo, grava o CSV e o resumo agregado.

    Com `com_llm` e sem `llm` pronto, monta o provedor sobre `conexao_cache` com teto de
    `max_chamadas` (que vale mais que o do `.env`). `llm` permite injetar um provedor falso.
    """
    cabecalho = ler_cabecalho_treino(caminho_treino)
    if llm is None and com_llm:
        if conexao_cache is None:
            raise ValueError("com_llm exige conexao_cache (ou um llm pronto)")
        config = (configuracao or Configuracao()).model_copy(
            update={"llm_max_chamadas": max_chamadas}
        )
        llm = montar_provedor_llm(conexao_cache, configuracao=config)
    elif not com_llm:
        llm = None
    grafo = montar_grafo_duckdb(conexao, com_auditoria=False, llm=llm)

    ids = ids_a_prever(conexao)
    linhas: list[list[str]] = []
    violacoes: Counter[str] = Counter()
    por_acao: Counter[str] = Counter()
    por_canal: Counter[str] = Counter()
    sem_llm = 0
    latencias: list[float] = []
    inicio = time.perf_counter()
    for posicao in range(0, len(ids), TAMANHO_LOTE_LEITURA):
        for pedido in _ler_lote(conexao, ids[posicao : posicao + TAMANHO_LOTE_LEITURA]):
            t0 = time.perf_counter()
            estado = grafo.executar(pedido)
            latencias.append((time.perf_counter() - t0) * 1000)
            decisao = estado.decisao
            if decisao is None:
                raise ValueError(f"estado sem decisão: {pedido.id_pedido}")
            enviar = decisao.acao == "enviar"
            linhas.append(
                [
                    pedido.id_pedido,
                    decisao.acao,
                    decisao.protocolo if enviar else "",
                    decisao.arquivo if enviar else "",
                    decisao.motivo,
                ]
            )
            violacoes.update(violacoes_de_um_caso(estado))
            por_acao[decisao.acao] += 1
            por_canal[pedido.canal] += 1
            sem_llm += not estado.uso_llm
    tempo_total = time.perf_counter() - inicio

    _escrever_csv(caminho_saida, cabecalho, linhas)
    validacao = validar_csv_predicoes(
        caminho_saida,
        ids_do_gabarito(conexao),
        cabecalho,
        len(ids) if total_esperado is None else total_esperado,
    )
    total = len(linhas)
    detalhe = {nome: violacoes[nome] for nome in VIOLACOES}
    contadores = llm.contadores() if llm is not None else {}
    metricas: dict[str, Any] = {
        "gerado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "total": total,
        "distribuicao_acao": {
            acao: {"n": por_acao[acao], "pct": _razao(por_acao[acao], total)} for acao in ACOES
        },
        "distribuicao_canal": dict(sorted(por_canal.items())),
        "pct_sem_llm": _razao(sem_llm, total),
        "com_llm": llm is not None,
        "modelo": (configuracao or Configuracao()).llm_modelo if llm is not None else None,
        "max_chamadas": max_chamadas if llm is not None else 0,
        "chamadas_provedor": int(contadores.get("chamadas_provedor", 0)),
        "cache_hits": int(contadores.get("cache_hits", 0)),
        "falhas": int(contadores.get("falhas", 0)),
        "bloqueios_orcamento": int(contadores.get("bloqueios_orcamento", 0)),
        "tokens_entrada": int(contadores.get("tokens_entrada", 0)),
        "tokens_saida": int(contadores.get("tokens_saida", 0)),
        "tempo_total_s": round(tempo_total, 3),
        "latencia_media_ms": round(sum(latencias) / len(latencias), 3) if latencias else 0.0,
        "violacoes_integridade": {**detalhe, "total": sum(detalhe.values())},
        "validacao_csv": validacao,
    }
    caminho_metricas.parent.mkdir(parents=True, exist_ok=True)
    caminho_metricas.write_text(
        json.dumps(metricas, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metricas
