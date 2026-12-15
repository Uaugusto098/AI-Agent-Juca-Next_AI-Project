from pathlib import Path

import duckdb
import pytest

from agente_comprovantes.avaliacao.split import gerar_split_estratificado, gravar_split

# 200 itens sintéticos: 100 enviar, 60 pedir_informacao, 40 escalar
ITENS = (
    [(f"PED-{i:04d}", "enviar") for i in range(100)]
    + [(f"PED-{i:04d}", "pedir_informacao") for i in range(100, 160)]
    + [(f"PED-{i:04d}", "escalar") for i in range(160, 200)]
)


def test_mesma_semente_gera_o_mesmo_split() -> None:
    assert gerar_split_estratificado(ITENS) == gerar_split_estratificado(list(reversed(ITENS)))
    assert gerar_split_estratificado(ITENS, semente=1) != gerar_split_estratificado(ITENS)


def test_tamanhos_e_isolamento() -> None:
    split = gerar_split_estratificado(ITENS)
    assert (len(split["dev"]), len(split["holdout"])) == (150, 50)
    assert (split["n_dev"], split["n_holdout"], split["total"], split["semente"]) == (
        150,
        50,
        200,
        42,
    )
    assert set(split["dev"]).isdisjoint(split["holdout"])
    assert set(split["dev"]) | set(split["holdout"]) == {i for i, _ in ITENS}
    assert split["dev"] == sorted(split["dev"]) and split["holdout"] == sorted(split["holdout"])


def test_estratificacao_preserva_a_proporcao() -> None:
    split = gerar_split_estratificado(ITENS)
    assert split["contagem_holdout"] == {"enviar": 25, "escalar": 10, "pedir_informacao": 15}
    assert split["contagem_dev"] == {"enviar": 75, "escalar": 30, "pedir_informacao": 45}
    acao_de = dict(ITENS)
    assert {a: sum(acao_de[i] == a for i in split["holdout"]) for a in ("enviar", "escalar")} == {
        "enviar": 25,
        "escalar": 10,
    }


def test_cotas_com_resto_somam_o_holdout() -> None:
    itens = [(f"A{i}", "x") for i in range(7)] + [(f"B{i}", "y") for i in range(5)]
    split = gerar_split_estratificado(itens, tamanho_holdout=5)
    assert split["n_holdout"] == 5
    assert sum(split["contagem_holdout"].values()) == 5


def test_id_duplicado_e_tamanho_invalido() -> None:
    with pytest.raises(ValueError, match="duplicado"):
        gerar_split_estratificado([*ITENS, ("PED-0000", "escalar")])
    with pytest.raises(ValueError, match="inválido"):
        gerar_split_estratificado(ITENS[:10], tamanho_holdout=10)
    with pytest.raises(ValueError, match="inválido"):
        gerar_split_estratificado(ITENS, tamanho_holdout=0)


def test_gravar_split_le_so_id_e_acao_e_nao_sobrescreve(tmp_path: Path) -> None:
    banco = tmp_path / "t.duckdb"
    with duckdb.connect(str(banco)) as conexao:
        conexao.execute(
            "CREATE TABLE gabarito_treino (id_pedido VARCHAR, acao VARCHAR, motivo VARCHAR)"
        )
        conexao.executemany("INSERT INTO gabarito_treino VALUES (?, ?, 'x')", ITENS)
    saida = tmp_path / "avaliacao" / "split.json"

    split = gravar_split(banco, saida)

    assert saida.exists() and split["n_holdout"] == 50
    with pytest.raises(FileExistsError):
        gravar_split(banco, saida)
    assert gravar_split(banco, saida, sobrescrever=True) == split
