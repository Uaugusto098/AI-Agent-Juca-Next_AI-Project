"""Split estratificado dev/holdout do gabarito, gerado antes de inspecionar qualquer linha.

Uso (grava `avaliacao/split.json` e imprime só contagens por ação):
    uv run python -m agente_comprovantes.avaliacao.split
"""

import json
import random
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb

CAMINHO_DUCKDB = Path("dados/processados/agente.duckdb")
CAMINHO_SPLIT = Path("avaliacao/split.json")


def _cotas_holdout(totais: dict[str, int], tamanho_holdout: int) -> dict[str, int]:
    """Maior resto: soma exatamente `tamanho_holdout` e mantém a proporção de cada ação."""
    total = sum(totais.values())
    cotas = {a: n * tamanho_holdout // total for a, n in totais.items()}
    restos = sorted(
        totais, key=lambda a: (-(totais[a] * tamanho_holdout % total), a)
    )  # desempate estável pelo nome da ação
    for acao in restos[: tamanho_holdout - sum(cotas.values())]:
        cotas[acao] += 1
    return cotas


def gerar_split_estratificado(
    itens: Sequence[tuple[str, str]], tamanho_holdout: int = 50, semente: int = 42
) -> dict[str, Any]:
    ids = [i for i, _ in itens]
    if len(set(ids)) != len(ids):
        raise ValueError("id_pedido duplicado nos itens do split")
    if not 0 < tamanho_holdout < len(itens):
        raise ValueError(f"holdout de {tamanho_holdout} inválido para {len(itens)} itens")

    por_acao: dict[str, list[str]] = {}
    for id_pedido, acao in sorted(itens):
        por_acao.setdefault(acao, []).append(id_pedido)
    cotas = _cotas_holdout({a: len(v) for a, v in por_acao.items()}, tamanho_holdout)

    sorteio = random.Random(semente)
    holdout: list[str] = []
    for acao in sorted(por_acao):
        holdout.extend(sorteio.sample(por_acao[acao], cotas[acao]))
    escolhidos = set(holdout)
    dev = [i for i in ids if i not in escolhidos]

    acao_de = dict(itens)
    return {
        "semente": semente,
        "total": len(itens),
        "n_dev": len(dev),
        "n_holdout": len(holdout),
        "contagem_dev": dict(sorted(Counter(acao_de[i] for i in dev).items())),
        "contagem_holdout": dict(sorted(Counter(acao_de[i] for i in holdout).items())),
        "dev": sorted(dev),
        "holdout": sorted(holdout),
    }


def ler_gabarito(caminho_duckdb: Path) -> list[tuple[str, str]]:
    """Só `id_pedido` e `acao`: justificativas e demais colunas não são lidas."""
    with duckdb.connect(str(caminho_duckdb), read_only=True) as conexao:
        linhas = conexao.execute("SELECT id_pedido, acao FROM gabarito_treino").fetchall()
    return [(str(i), str(a)) for i, a in linhas]


def gravar_split(
    caminho_duckdb: Path = CAMINHO_DUCKDB,
    saida: Path = CAMINHO_SPLIT,
    *,
    tamanho_holdout: int = 50,
    semente: int = 42,
    sobrescrever: bool = False,
) -> dict[str, Any]:
    """Recusa sobrescrever: o split não pode mudar depois de começar a olhar os 150 de dev."""
    if saida.exists() and not sobrescrever:
        raise FileExistsError(f"{saida} já existe; o split é fixo (use sobrescrever=True)")
    split = gerar_split_estratificado(ler_gabarito(caminho_duckdb), tamanho_holdout, semente)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(split, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return split


def main() -> None:
    split = gravar_split()
    print(f"split gravado: {split['n_dev']} dev, {split['n_holdout']} holdout")
    for acao in sorted(split["contagem_dev"] | split["contagem_holdout"]):
        dev = split["contagem_dev"].get(acao, 0)
        holdout = split["contagem_holdout"].get(acao, 0)
        print(f"  {acao}: dev={dev} holdout={holdout}")


if __name__ == "__main__":
    main()
