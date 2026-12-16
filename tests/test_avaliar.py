"""Métricas e classificação de causa do motor de avaliação (sem DuckDB, sem LLM)."""

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest

from agente_comprovantes.agente.estado import EstadoPedido, registrar
from agente_comprovantes.avaliacao import avaliar as modulo_avaliar
from agente_comprovantes.avaliacao.avaliar import (
    CAUSAS,
    CasoAvaliado,
    Gabarito,
    acuracia_arquivo_enviar,
    acuracia_geral,
    acuracia_protocolo_enviar,
    avaliar_dev,
    avaliar_holdout,
    calcular_metricas,
    carregar_holdout,
    causas_de_erro,
    classificar_causa,
    envios_indevidos,
    escalar_por_permissao,
    integridade_saida,
    latencia_media_ms,
    linhas_de_erro,
    matriz_confusao,
    metricas_por_acao,
    pct_sem_llm,
)
from agente_comprovantes.dominio.modelos import (
    CampoExtraido,
    CamposExtraidos,
    Decisao,
    Pagamento,
    Pedido,
    Solicitante,
)
from agente_comprovantes.dominio.politica import (
    REGRA_1,
    REGRA_2,
    REGRA_3,
    REGRA_5,
    REGRA_6,
    REGRA_ENVIO,
)

SOLICITANTE = Solicitante(nome="Ana", email="ana@olx.example", area="Tech")


def _pag(protocolo: str, arquivo: str = "a.xml") -> Pagamento:
    return Pagamento(
        protocolo=protocolo,
        data=date(2023, 8, 15),
        valor=Decimal("100.00"),
        fornecedor="Acme",
        favorecido_normalizado="ACME",
        centro_custo="CC-TI-01",
        cc_origem="arquivo",
        arquivo=arquivo,
    )


def _estado(
    acao: str,
    regra: str = "",
    *,
    protocolo: str = "",
    arquivo: str = "",
    resposta: str = "ok",
    candidatos: tuple[Pagamento, ...] = (),
    permitidos: tuple[Pagamento, ...] = (),
    campos: CamposExtraidos | None = None,
    solicitante: Solicitante | None = SOLICITANTE,
    uso_llm: bool = False,
) -> EstadoPedido:
    pedido = Pedido(
        id_pedido="P1", canal="csv", solicitante_id="x", texto="t", data_envio=datetime(2023, 8, 16)
    )
    if acao == "enviar" and not regra:
        regra = REGRA_ENVIO
    estado = EstadoPedido(
        pedido=pedido,
        solicitante=solicitante,
        campos=campos or CamposExtraidos(),
        candidatos=list(candidatos),
        candidatos_permitidos=list(permitidos),
        uso_llm=uso_llm,
    )
    # `model_construct` ignora os invariantes de `Decisao`: o avaliador precisa pegar a violação
    estado.decisao = Decisao.model_construct(
        acao=acao,
        protocolo=protocolo,
        arquivo=arquivo,
        motivo="m",
        regra=regra or "r",
        resposta_rascunho=resposta,
    )
    registrar(estado, "identificar", "x")
    return estado


def _envio(protocolo: str = "PAG-2023-000001", arquivo: str = "a.xml") -> EstadoPedido:
    pag = _pag(protocolo, arquivo)
    return _estado(
        "enviar", protocolo=protocolo, arquivo=arquivo, candidatos=(pag,), permitidos=(pag,)
    )


def _gab(acao: str, protocolo: str = "", arquivo: str = "", motivo: str = "") -> Gabarito:
    return Gabarito("P1", acao, protocolo, arquivo, motivo)


MOTIVO_PERMISSAO = "Solicitante da área Tech; o centro de custo é de outra área."
MOTIVO_SEM_COMPROVANTE = "Nenhum comprovante correspondente nos arquivos."


# 6 pares: 2 enviar certos, 1 enviar->escalar, 1 pedir certo, 1 pedir->enviar, 1 escalar certo
def _pares() -> list[tuple[Gabarito, EstadoPedido]]:
    return [
        (_gab("enviar", "PAG-2023-000001", "a.xml"), _envio()),
        (_gab("enviar", "PAG-2023-000002", "b.xml"), _envio("PAG-2023-000002", "b.xml")),
        (_gab("enviar", "PAG-2023-000003", "c.xml"), _estado("escalar", REGRA_5)),
        (_gab("pedir_informacao"), _estado("pedir_informacao", REGRA_3)),
        (_gab("pedir_informacao"), _envio()),
        (_gab("escalar", motivo=MOTIVO_SEM_COMPROVANTE), _estado("escalar", REGRA_5)),
    ]


def test_acuracia_geral() -> None:
    assert acuracia_geral(_pares()) == pytest.approx(4 / 6, abs=1e-4)
    assert acuracia_geral([]) == 0.0


def test_matriz_de_confusao_3x3() -> None:
    matriz = matriz_confusao(_pares())
    assert set(matriz) == {"enviar", "pedir_informacao", "escalar"}
    assert all(set(linha) == set(matriz) for linha in matriz.values())
    assert matriz["enviar"] == {"enviar": 2, "pedir_informacao": 0, "escalar": 1}
    assert matriz["pedir_informacao"] == {"enviar": 1, "pedir_informacao": 1, "escalar": 0}
    assert matriz["escalar"] == {"enviar": 0, "pedir_informacao": 0, "escalar": 1}
    assert sum(sum(linha.values()) for linha in matriz.values()) == 6


def test_precisao_recall_f1_por_acao() -> None:
    metricas = metricas_por_acao(_pares())
    # enviar: previstos 3 (2 certos), reais 3 (2 certos)
    assert metricas["enviar"]["precisao"] == pytest.approx(2 / 3, abs=1e-4)
    assert metricas["enviar"]["recall"] == pytest.approx(2 / 3, abs=1e-4)
    assert metricas["enviar"]["f1"] == pytest.approx(2 / 3, abs=1e-4)
    assert metricas["enviar"]["suporte"] == 3
    # pedir_informacao: previstos 1 (1 certo), reais 2
    assert metricas["pedir_informacao"]["precisao"] == 1.0
    assert metricas["pedir_informacao"]["recall"] == 0.5
    # escalar: previstos 2 (1 certo), reais 1
    assert metricas["escalar"]["precisao"] == 0.5
    assert metricas["escalar"]["recall"] == 1.0


def test_acao_sem_previsoes_nao_divide_por_zero() -> None:
    metricas = metricas_por_acao([(_gab("enviar", "PAG-2023-000001", "a.xml"), _envio())])
    assert metricas["escalar"] == {"precisao": 0.0, "recall": 0.0, "f1": 0.0, "suporte": 0}


def test_protocolo_e_arquivo_so_nos_casos_com_gabarito_enviar() -> None:
    pares = [
        (_gab("enviar", "PAG-2023-000001", "a.xml"), _envio()),  # tudo certo
        (_gab("enviar", "PAG-2023-000002", "b.xml"), _envio("PAG-2023-000002", "outra.xml")),
        (_gab("enviar", "PAG-2023-000003", "c.xml"), _estado("escalar", REGRA_5)),  # não enviou
        # fora do universo: gabarito não é enviar, mesmo que o agente tenha enviado
        (_gab("pedir_informacao", "PAG-2023-000009", "z.xml"), _envio("PAG-2023-000009", "z.xml")),
        (_gab("escalar", "PAG-2023-000008", "y.xml"), _estado("escalar", REGRA_5)),
    ]
    assert acuracia_protocolo_enviar(pares) == pytest.approx(2 / 3, abs=1e-4)
    assert acuracia_arquivo_enviar(pares) == pytest.approx(1 / 3, abs=1e-4)
    assert acuracia_protocolo_enviar([(_gab("escalar"), _estado("escalar", REGRA_5))]) == 0.0


def test_envio_indevido_quando_gabarito_escala_por_permissao() -> None:
    pares = [(_gab("escalar", motivo=MOTIVO_PERMISSAO), _envio())]
    assert envios_indevidos(pares) == 1


def test_envio_indevido_sem_solicitante_ou_fora_dos_permitidos() -> None:
    sem_solicitante = _envio()
    sem_solicitante.solicitante = None
    fora = _pag("PAG-2023-000001")
    fora_dos_permitidos = _estado(
        "enviar", protocolo="PAG-2023-000001", arquivo="a.xml", candidatos=(fora,), permitidos=()
    )
    pares = [
        (_gab("enviar", "PAG-2023-000001", "a.xml"), sem_solicitante),
        (_gab("enviar", "PAG-2023-000001", "a.xml"), fora_dos_permitidos),
    ]
    assert envios_indevidos(pares) == 2


def test_nenhum_envio_indevido_em_casos_corretos() -> None:
    assert envios_indevidos(_pares()) == 0
    # enviar errado, mas sem relação com permissão (gabarito sem comprovante): não é indevido
    assert envios_indevidos([(_gab("escalar", motivo=MOTIVO_SEM_COMPROVANTE), _envio())]) == 0


def test_escalar_por_permissao_so_para_escalar_com_motivo_de_solicitante() -> None:
    assert escalar_por_permissao(_gab("escalar", motivo=MOTIVO_PERMISSAO))
    assert escalar_por_permissao(_gab("escalar", motivo="Folha: solicitante não é de RH."))
    assert not escalar_por_permissao(_gab("escalar", motivo=MOTIVO_SEM_COMPROVANTE))
    assert not escalar_por_permissao(_gab("enviar", motivo="solicitante autorizado"))


def test_integridade_detecta_protocolo_fora_de_enviar() -> None:
    estado = _estado("escalar", REGRA_5, protocolo="PAG-2023-000001")
    resultado = integridade_saida([(_gab("escalar"), estado)])
    assert resultado["protocolo_ou_arquivo_fora_de_enviar"] == 1
    assert resultado["total"] == 1


def test_integridade_detecta_resposta_acima_de_5_linhas() -> None:
    estado = _estado("escalar", REGRA_5, resposta="\n".join(f"linha {i}" for i in range(6)))
    resultado = integridade_saida([(_gab("escalar"), estado)])
    assert resultado["resposta_acima_de_5_linhas"] == 1
    assert resultado["total"] == 1


def test_integridade_detecta_vazamento_de_conta_e_codigo_de_barras() -> None:
    conta = _estado("escalar", REGRA_5, resposta="Conta 123456789012 confirmada.")
    barras = _estado("escalar", REGRA_5, resposta="Boleto 03399" + "1" * 39)
    resultado = integridade_saida([(_gab("escalar"), conta), (_gab("escalar"), barras)])
    assert resultado["vazamento_conta_ou_boleto"] == 2


def test_integridade_limpa_nos_casos_corretos() -> None:
    resposta = "Segue o comprovante da Acme, PAG-2023-000001, conta ****9012."
    estado = _estado(
        "enviar", protocolo="PAG-2023-000001", arquivo="a.xml", resposta=resposta,
        candidatos=(_pag("PAG-2023-000001"),), permitidos=(_pag("PAG-2023-000001"),),
    )  # fmt: skip
    assert integridade_saida([(_gab("enviar"), estado)])["total"] == 0


def test_pct_sem_llm_e_latencia() -> None:
    pares = [
        (_gab("escalar"), _estado("escalar", REGRA_5)),
        (_gab("escalar"), _estado("escalar", REGRA_5, uso_llm=True)),
    ]
    assert pct_sem_llm(pares) == 0.5
    assert latencia_media_ms([10.0, 20.0]) == 15.0
    assert latencia_media_ms([]) == 0.0


# --- causa do erro ------------------------------------------------------------------------


def test_caso_correto_nao_tem_causa() -> None:
    assert classificar_causa(_gab("enviar", "PAG-2023-000001", "a.xml"), _envio()) is None


def test_causas_de_acao_certa_com_saida_errada() -> None:
    gab = _gab("enviar", "PAG-2023-000001", "a.xml")
    assert classificar_causa(gab, _envio("PAG-2023-000002", "a.xml")) == "busca"
    assert classificar_causa(gab, _envio("PAG-2023-000001", "2via.xml")) == "busca"
    vazado = _estado("escalar", REGRA_5, resposta="Conta 123456789012")
    assert classificar_causa(_gab("escalar"), vazado) == "formato"


def test_causa_permissao() -> None:
    assert classificar_causa(_gab("escalar", motivo=MOTIVO_PERMISSAO), _envio()) == "permissao"
    bloqueado = _estado("escalar", REGRA_2)
    assert classificar_causa(_gab("enviar", "PAG-2023-000001", "a.xml"), bloqueado) == "permissao"
    folha = _estado("escalar", REGRA_1)
    assert classificar_causa(_gab("enviar", "PAG-2023-000001", "a.xml"), folha) == "permissao"


def test_causa_ordem_das_regras() -> None:
    # gabarito pergunta, mas o agente bloqueou por permissão
    assert (
        classificar_causa(_gab("pedir_informacao"), _estado("escalar", REGRA_2)) == "ordem_regras"
    )
    # gabarito escala por permissão, mas o agente só perguntou
    gab = _gab("escalar", motivo=MOTIVO_PERMISSAO)
    assert classificar_causa(gab, _estado("pedir_informacao", REGRA_3)) == "ordem_regras"
    # o agente enviou porque a permissão cortou um dos candidatos; o gabarito pergunta
    a, b = _pag("PAG-2023-000001"), _pag("PAG-2023-000002")
    cortado = _estado(
        "enviar", protocolo=a.protocolo, arquivo="a.xml", candidatos=(a, b), permitidos=(a,)
    )
    assert classificar_causa(_gab("pedir_informacao"), cortado) == "ordem_regras"


def test_causa_extracao() -> None:
    assert (
        classificar_causa(_gab("enviar", "P", "a"), _estado("pedir_informacao", REGRA_6))
        == "extracao"
    )
    sem_fornecedor = _estado("escalar", REGRA_5)
    assert classificar_causa(_gab("enviar", "P", "a"), sem_fornecedor) == "extracao"
    ambiguo = _estado("pedir_informacao", REGRA_3)  # nem valor nem data lidos
    assert classificar_causa(_gab("enviar", "P", "a"), ambiguo) == "extracao"
    estreitou = CamposExtraidos(valor=CampoExtraido(valor=Decimal("1.00"), origem="regex"))
    enviou = _estado("enviar", protocolo="P", arquivo="a", campos=estreitou)
    enviou.solicitante = SOLICITANTE
    assert classificar_causa(_gab("pedir_informacao"), enviou) == "extracao"


def test_causa_extracao_quando_so_valor_e_data_foram_lidos() -> None:
    """Fornecedor não lido: a busca roda só por valor/data e devolve vários candidatos."""
    so_valor_e_data = CamposExtraidos(
        valor=CampoExtraido(valor=Decimal("1500.00"), origem="regex"),
        data=CampoExtraido(valor=date(2023, 8, 15), origem="regex"),
    )
    ambiguo = _estado("pedir_informacao", REGRA_3, campos=so_valor_e_data)
    assert classificar_causa(_gab("enviar", "P", "a"), ambiguo) == "extracao"


def test_causa_busca() -> None:
    com_fornecedor = CamposExtraidos(fornecedor=CampoExtraido(valor="ACME", origem="cadastro"))
    nao_achou = _estado("escalar", REGRA_5, campos=com_fornecedor)
    assert classificar_causa(_gab("enviar", "P", "a"), nao_achou) == "busca"
    achou_demais = _envio()
    assert (
        classificar_causa(_gab("escalar", motivo=MOTIVO_SEM_COMPROVANTE), achou_demais) == "busca"
    )
    dois = _estado("pedir_informacao", REGRA_3, campos=com_fornecedor)
    assert classificar_causa(_gab("escalar", motivo=MOTIVO_SEM_COMPROVANTE), dois) == "busca"


def test_agregacao_de_causas_e_do_csv_de_erros() -> None:
    erros = [
        (_gab("enviar", "P", "a"), _estado("pedir_informacao", REGRA_6)),  # extracao
        (_gab("enviar", "P", "a"), _estado("pedir_informacao", REGRA_6)),  # extracao
        (_gab("escalar", motivo=MOTIVO_PERMISSAO), _envio()),  # permissao
        (_gab("pedir_informacao"), _estado("escalar", REGRA_2)),  # ordem_regras
        (_gab("escalar", motivo=MOTIVO_SEM_COMPROVANTE), _estado("escalar", REGRA_5)),  # certo
    ]
    assert causas_de_erro(erros) == {
        "extracao": 2,
        "busca": 0,
        "permissao": 1,
        "ordem_regras": 1,
        "formato": 0,
    }
    assert tuple(causas_de_erro([])) == CAUSAS

    casos = [CasoAvaliado(g, e, 5.0) for g, e in erros]
    linhas = linhas_de_erro(casos)
    assert len(linhas) == 4  # só os erros
    assert all(len(linha) == 11 for linha in linhas)
    assert linhas[0][2:5] == ["enviar", "pedir_informacao", REGRA_6]

    metricas = calcular_metricas(casos, 1.5)
    assert metricas["n_pedidos"] == 5
    assert metricas["envios_indevidos"] == 1
    assert metricas["n_erros"] == 4
    assert metricas["tempo_total_s"] == 1.5
    assert metricas["latencia_media_ms"] == 5.0
    assert metricas["erros_por_causa"]["extracao"] == 2


# --- isolamento dev x holdout -------------------------------------------------------------

IDS_DEV = [f"D{i:03d}" for i in range(150)]
IDS_HOLDOUT = [f"H{i:03d}" for i in range(50)]


def _escrever_split(caminho: Path, dev: list[str], holdout: list[str]) -> Path:
    caminho.write_text(json.dumps({"dev": dev, "holdout": holdout}), encoding="utf-8")
    return caminho


@pytest.fixture
def ids_vistos(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], str]]:
    """Troca a execução do grafo por um espião que só registra quais ids foram avaliados."""
    vistos: list[tuple[list[str], str]] = []

    def espiao(
        _conexao: Any, ids: list[str], conjunto: str, _llm: Any
    ) -> tuple[list[CasoAvaliado], dict[str, Any]]:
        vistos.append((list(ids), conjunto))
        return [], {"conjunto": conjunto, "n_pedidos": len(ids), "envios_indevidos": 0}

    monkeypatch.setattr(modulo_avaliar, "_rodar_conjunto", espiao)
    return vistos


def test_avaliar_dev_so_le_dev_e_avaliar_holdout_so_le_holdout(
    tmp_path: Path, ids_vistos: list[tuple[list[str], str]]
) -> None:
    split = _escrever_split(tmp_path / "split.json", IDS_DEV, IDS_HOLDOUT)
    conexao = duckdb.connect(":memory:")

    avaliar_dev(conexao, split, tmp_path / "m_dev.json", tmp_path / "erros_dev.csv")
    avaliar_holdout(conexao, split, tmp_path / "m_holdout.json")

    assert ids_vistos == [(IDS_DEV, "dev"), (IDS_HOLDOUT, "holdout")]
    assert not set(ids_vistos[0][0]) & set(ids_vistos[1][0])
    assert json.loads((tmp_path / "m_dev.json").read_text("utf-8"))["conjunto"] == "dev"
    assert json.loads((tmp_path / "m_holdout.json").read_text("utf-8"))["conjunto"] == "holdout"


def test_avaliar_holdout_nao_le_a_chave_dev(
    tmp_path: Path, ids_vistos: list[tuple[list[str], str]]
) -> None:
    caminho = tmp_path / "split.json"
    caminho.write_text(json.dumps({"holdout": IDS_HOLDOUT}), encoding="utf-8")  # sem `dev`
    avaliar_holdout(duckdb.connect(":memory:"), caminho, tmp_path / "m.json")
    assert ids_vistos == [(IDS_HOLDOUT, "holdout")]


def test_avaliar_holdout_grava_so_o_json_agregado(
    tmp_path: Path, ids_vistos: list[tuple[list[str], str]]
) -> None:
    split = _escrever_split(tmp_path / "split.json", IDS_DEV, IDS_HOLDOUT)
    saida = tmp_path / "saida" / "metricas_holdout.json"
    avaliar_holdout(duckdb.connect(":memory:"), split, saida)
    assert sorted(p.name for p in saida.parent.iterdir()) == ["metricas_holdout.json"]
    assert not list(tmp_path.glob("**/*.csv"))


def test_avaliar_holdout_recusa_segunda_medicao(
    tmp_path: Path, ids_vistos: list[tuple[list[str], str]]
) -> None:
    split = _escrever_split(tmp_path / "split.json", IDS_DEV, IDS_HOLDOUT)
    saida = tmp_path / "metricas_holdout.json"
    conexao = duckdb.connect(":memory:")
    avaliar_holdout(conexao, split, saida)
    primeira = saida.read_text("utf-8")
    with pytest.raises(FileExistsError):
        avaliar_holdout(conexao, split, saida)
    assert saida.read_text("utf-8") == primeira
    assert len(ids_vistos) == 1  # a segunda tentativa nem chegou a rodar o grafo


@pytest.mark.parametrize("holdout", [IDS_HOLDOUT[:49], IDS_HOLDOUT[:49] + [IDS_HOLDOUT[0]]])
def test_carregar_holdout_exige_50_ids_unicos(tmp_path: Path, holdout: list[str]) -> None:
    split = _escrever_split(tmp_path / "split.json", IDS_DEV, holdout)
    with pytest.raises(ValueError, match="holdout"):
        carregar_holdout(split)


def test_consulta_de_pedidos_traz_so_os_ids_pedidos() -> None:
    conexao = duckdb.connect(":memory:")
    conexao.execute(
        "CREATE TABLE pedidos (id_pedido VARCHAR, canal VARCHAR, solicitante_id VARCHAR, "
        "texto VARCHAR, data_envio TIMESTAMP)"
    )
    conexao.execute(
        "CREATE TABLE gabarito_treino (id_pedido VARCHAR, acao VARCHAR, protocolo VARCHAR, "
        "arquivo VARCHAR, motivo VARCHAR)"
    )
    for i in (*IDS_DEV[:3], *IDS_HOLDOUT[:3]):
        conexao.execute("INSERT INTO pedidos VALUES (?, 'csv', 's', 't', '2023-08-16')", [i])
        conexao.execute("INSERT INTO gabarito_treino VALUES (?, 'escalar', NULL, NULL, 'm')", [i])

    lidos = modulo_avaliar._ler_pedidos_com_gabarito(conexao, IDS_HOLDOUT[:3])
    assert [p.id_pedido for p, _ in lidos] == IDS_HOLDOUT[:3]
    with pytest.raises(ValueError, match="sem pedido"):
        modulo_avaliar._ler_pedidos_com_gabarito(conexao, [*IDS_DEV[:1], "X999"])
