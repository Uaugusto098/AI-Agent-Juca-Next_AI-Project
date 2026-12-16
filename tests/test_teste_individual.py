"""Teste Individual: banco efêmero, isolamento do que é oficial, artefatos e quarentena de YAML.

100% offline: o modo `com-llm` usa um transporte falso e nenhuma chamada paga é feita.
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from typer.testing import CliRunner

from agente_comprovantes.cli import app as cli_app
from agente_comprovantes.config import Configuracao
from agente_comprovantes.sandbox import CODIGO_BARRAS_44, carregar_cenarios, executar_cenarios
from agente_comprovantes.teste_individual import (
    SessaoIndividual,
    executar_repl,
    resolver_solicitante,
)

RAIZ = Path(__file__).resolve().parents[1]
MARTA = "marta.souza@olx.example"

TEXTO_ENVIO = "Oi! Preciso do comprovante da Gráfica Aurora de 10/03, valor R$ 4.850,00."
TEXTO_VAGO = "Preciso de um comprovante, por favor."
TEXTO_VAGO_RESPOSTA = "Foi no dia 04/03, no valor de R$ 1.200,00."
TEXTO_AMBIGUO = "Preciso do comprovante da Distribuidora Norte."
TEXTO_FOLHA = "Preciso do comprovante da Folha de Pagamento Interna de 05/03."
TEXTO_ALIAS = "Preciso do comprovante da Agência Azul, paguei em 13/03."

PROTOCOLO_FOLHA = "PAG-2025-900030"
PROTOCOLO_AZUL = "PAG-2025-900040"
DIGITOS_LONGOS = re.compile(r"\d{5,}")
PROTOCOLO = re.compile(r"PAG-\d{4}-\d{6}")


def _sessao(tmp_path: Path, solicitante: str = "Marketing", **extra: Any) -> SessaoIndividual:
    return SessaoIndividual(
        solicitante=solicitante,
        pasta_saida=tmp_path / "saida",
        pasta_propostos=tmp_path / "cenarios" / "propostos",
        **extra,
    )


def _marca(caminho: Path) -> tuple[int, int] | None:
    if not caminho.exists():
        return None
    estatisticas = caminho.stat()
    return estatisticas.st_mtime_ns, estatisticas.st_size


def _oficiais() -> dict[str, tuple[int, int] | None]:
    configuracao = Configuracao()
    caminhos = [
        configuracao.caminho_duckdb_base,
        configuracao.caminho_duckdb_sandbox,
        Path("resultados/predicoes.csv"),
    ]
    return {str(c): _marca(RAIZ / c) for c in caminhos}


# --- fluxos (cada um devolve a sessão já usada, para exportar/inspecionar) ------------------


def _fluxo_envio(s: SessaoIndividual) -> None:
    assert s.enviar(TEXTO_ENVIO).acao == "enviar"


def _fluxo_vago(s: SessaoIndividual) -> None:
    assert s.enviar(TEXTO_VAGO).status == "aguardando"
    assert s.enviar(TEXTO_VAGO_RESPOSTA).acao == "enviar"


def _fluxo_ambiguo(s: SessaoIndividual) -> None:
    resumo = s.enviar(TEXTO_AMBIGUO)
    assert resumo.status == "aguardando" and len(resumo.opcoes) == 2
    assert s.escolher(0).acao == "enviar"


def _fluxo_folha(s: SessaoIndividual) -> None:
    resumo = s.enviar(TEXTO_FOLHA)
    assert resumo.status == "escalada"
    with pytest.raises(ValueError, match="bloqueado"):
        s.resolver("enviar", protocolo=PROTOCOLO_FOLHA)
    s.resolver("encerrar", justificativa="Solicitante sem permissão para a folha.")


def _fluxo_alias(s: SessaoIndividual) -> None:
    assert s.enviar(TEXTO_ALIAS).acao == "escalar"
    s.resolver("enviar", protocolo=PROTOCOLO_AZUL, alias="Agência Azul")
    assert s.enviar("Me manda de novo o comprovante da Agência Azul, por favor.").acao == "enviar"


FLUXOS = {
    "envio": _fluxo_envio,
    "vago": _fluxo_vago,
    "ambiguo": _fluxo_ambiguo,
    "folha": _fluxo_folha,
    "alias": _fluxo_alias,
}


# --- solicitante -------------------------------------------------------------------------------


def test_solicitante_por_email_ou_area_sem_acento() -> None:
    assert resolver_solicitante(MARTA).area == "Marketing"
    assert resolver_solicitante("  TIAGO.LIMA@olx.example ").area == "TI"
    assert resolver_solicitante("financas").email == "fabio.costa@olx.example"
    for invalido in ("", "Vendas", "ninguem@olx.example"):
        with pytest.raises(ValueError, match="solicitante inválido"):
            resolver_solicitante(invalido)


# --- isolamento --------------------------------------------------------------------------------


def test_so_abre_banco_em_memoria(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    abertos: list[object] = []
    original = duckdb.connect

    def espiao(*args: Any, **kwargs: Any) -> Any:
        abertos.append(args[0] if args else kwargs.get("database"))
        return original(*args, **kwargs)

    monkeypatch.setattr(duckdb, "connect", espiao)
    with _sessao(tmp_path) as s:
        _fluxo_alias(s)
    assert abertos == [":memory:"]


def test_nada_oficial_e_alterado(tmp_path: Path) -> None:
    antes = _oficiais()
    cenarios_antes = sorted(p.name for p in (RAIZ / "cenarios").iterdir())
    with _sessao(tmp_path, salvar_artefatos=True) as s:
        _fluxo_alias(s)
        s.exportar_yaml("alias aprendido")
    assert _oficiais() == antes
    assert sorted(p.name for p in (RAIZ / "cenarios").iterdir()) == cenarios_antes
    assert len(carregar_cenarios(RAIZ / "cenarios")) == 7


def test_alias_e_resolucao_morrem_com_a_sessao(tmp_path: Path) -> None:
    with _sessao(tmp_path) as primeira:
        _fluxo_alias(primeira)
    with _sessao(tmp_path) as segunda:
        # o apelido da sessão anterior não existe aqui: volta a escalar
        assert segunda.enviar(TEXTO_ALIAS).acao == "escalar"
        assert [i.regra for i in segunda.listar_escalados()] == ["regra_5_sem_comprovante"]


def test_sessoes_nao_compartilham_escalados(tmp_path: Path) -> None:
    with _sessao(tmp_path) as a, _sessao(tmp_path) as b:
        a.enviar(TEXTO_FOLHA)
        assert len(a.listar_escalados()) == 1
        assert b.listar_escalados() == []


# --- fluxos e travas ----------------------------------------------------------------------------


@pytest.mark.parametrize("nome", ["envio", "vago", "folha", "alias"])
def test_fluxos_de_marketing(tmp_path: Path, nome: str) -> None:
    with _sessao(tmp_path) as s:
        FLUXOS[nome](s)


def test_fluxo_de_ambiguidade_da_ti(tmp_path: Path) -> None:
    with _sessao(tmp_path, "TI") as s:
        _fluxo_ambiguo(s)


def test_folha_nao_pode_ser_enviada_e_encerrar_notifica_sem_dados(tmp_path: Path) -> None:
    with _sessao(tmp_path) as s:
        _fluxo_folha(s)
        assert s.conversa is not None
        ultima = s.conversa.mensagens[-1].texto
        assert "não poderá enviar" in ultima
        assert "182" not in ultima and "Folha" not in ultima


def test_respostas_tem_ate_5_linhas_e_sem_conta(tmp_path: Path) -> None:
    with _sessao(tmp_path) as s:
        resumo = s.enviar(TEXTO_ENVIO)
        texto = resumo.mensagens[-1].texto
        assert len([x for x in texto.splitlines() if x.strip()]) <= 5
        assert not DIGITOS_LONGOS.search(PROTOCOLO.sub("", texto))
        assert "48501" not in texto


def test_erros_de_uso_nao_derrubam_a_sessao(tmp_path: Path) -> None:
    with _sessao(tmp_path) as s:
        with pytest.raises(ValueError, match="texto vazio"):
            s.enviar("   ")
        with pytest.raises(ValueError, match="nenhuma conversa"):
            s.escolher(0)
        with pytest.raises(ValueError, match="não tem escalado"):
            s.resolver("encerrar")
        _fluxo_envio(s)


# --- artefatos ----------------------------------------------------------------------------------


def test_sem_flag_nada_e_gravado_em_disco(tmp_path: Path) -> None:
    with _sessao(tmp_path) as s:
        _fluxo_alias(s)
        assert s.gravar_artefatos() is None
    assert not (tmp_path / "saida").exists()
    assert not (tmp_path / "cenarios").exists()


def test_artefatos_so_na_pasta_da_sessao_e_sanitizados(tmp_path: Path) -> None:
    with _sessao(tmp_path, salvar_artefatos=True, id_sessao="sessao-teste") as s:
        _fluxo_alias(s)
        _fluxo_envio(s)
    pasta = tmp_path / "saida" / "sessao-teste"
    assert sorted(p.name for p in pasta.iterdir()) == [
        "conversa.json",
        "eventos.json",
        "parametros.json",
    ]
    assert [p.name for p in (tmp_path / "saida").iterdir()] == ["sessao-teste"]
    conteudo = {p.name: p.read_text(encoding="utf-8") for p in pasta.iterdir()}
    bruto = "".join(conteudo.values())
    for segredo in ("0001-48501-7", "48501", "0033-29804-9", CODIGO_BARRAS_44):
        assert segredo not in bruto
    assert not DIGITOS_LONGOS.search(PROTOCOLO.sub("", bruto))

    parametros = json.loads(conteudo["parametros.json"])
    assert parametros["modo"] == "sem-llm" and parametros["banco"].startswith(":memory:")
    conversa = json.loads(conteudo["conversa.json"])
    assert all(p["mascaramento"] == "ok" for p in conversa["passos"])
    assert any(p["parametros_extraidos"] for p in conversa["passos"])
    eventos = json.loads(conteudo["eventos.json"])["eventos"]
    assert {"extrair", "permissao", "resolucao_simulada"} <= {e["no"] for e in eventos}


# --- exportação ---------------------------------------------------------------------------------


@pytest.mark.parametrize("nome", sorted(FLUXOS))
def test_yaml_exportado_reexecuta_no_teste_tecnico(tmp_path: Path, nome: str) -> None:
    solicitante = "TI" if nome == "ambiguo" else "Marketing"
    with _sessao(tmp_path, solicitante) as s:
        FLUXOS[nome](s)
        destino = s.exportar_yaml(f"Caso {nome}")
    propostos = tmp_path / "cenarios" / "propostos"
    assert destino.parent == propostos.resolve()
    with duckdb.connect(":memory:") as conexao:
        (resultado,) = executar_cenarios(propostos, conexao=conexao)
    assert resultado.passou, resultado.falhas


def test_yaml_registra_o_erro_esperado_da_trava(tmp_path: Path) -> None:
    with _sessao(tmp_path) as s:
        _fluxo_folha(s)
        destino = s.exportar_yaml("folha bloqueada")
    documento = yaml.safe_load(destino.read_text(encoding="utf-8"))
    passos = documento["passos"]
    assert [p["acao"] for p in passos] == ["iniciar", "resolver_escalado", "resolver_escalado"]
    assert passos[1]["esperar_erro"] == "ValueError" and "bloqueado" in passos[1]["mensagem_contem"]
    assert passos[2]["esperado"]["pode_enviar"] is False
    assert "quarentena" in documento["descricao"].lower()


def test_exportacao_so_na_quarentena(tmp_path: Path) -> None:
    with _sessao(tmp_path) as s:
        with pytest.raises(ValueError, match="não tem passos"):
            s.exportar_yaml("vazio")
        _fluxo_envio(s)
        destino = s.exportar_yaml("../../fora do lugar")
        assert destino.parent == (tmp_path / "cenarios" / "propostos").resolve()
        assert destino.name == "fora-do-lugar.yaml"
        with pytest.raises(ValueError, match="já existe"):
            s.exportar_yaml("fora do lugar")
        with pytest.raises(ValueError, match="nome de cenário inválido"):
            s.exportar_yaml("***")
    assert [p.name for p in (tmp_path / "cenarios").iterdir()] == ["propostos"]
    assert list((tmp_path / "cenarios").glob("*.yaml")) == []


def test_quarentena_precisa_se_chamar_propostos(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="propostos"):
        SessaoIndividual(pasta_propostos=tmp_path / "cenarios")
    with pytest.raises(ValueError, match="propostos"):
        SessaoIndividual(pasta_propostos=RAIZ / "cenarios")


def test_cenarios_oficiais_nao_enxergam_os_propostos(tmp_path: Path) -> None:
    with _sessao(tmp_path) as s:
        _fluxo_envio(s)
        s.exportar_yaml("quarentena")
    assert len(list((tmp_path / "cenarios" / "propostos").glob("*.yaml"))) == 1
    assert carregar_cenarios(tmp_path / "cenarios") == []  # a suíte oficial não os lê


# --- modo com LLM (transporte falso) ------------------------------------------------------------


class _TransporteFalso:
    def __init__(self) -> None:
        self.chamadas = 0

    def __call__(
        self, url: str, cabecalhos: Mapping[str, str], corpo: bytes, timeout: float
    ) -> bytes:
        self.chamadas += 1
        return json.dumps(
            {
                "choices": [{"message": {"role": "assistant", "content": "{}"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            }
        ).encode()


def test_modo_com_llm_usa_so_o_transporte_injetado(tmp_path: Path) -> None:
    transporte = _TransporteFalso()
    config = Configuracao(
        _env_file=None,  # type: ignore[call-arg]
        llm_base_url="http://llm.test/v1",
        llm_api_key="chave-falsa",
    )
    with _sessao(
        tmp_path, com_llm=True, configuracao=config, transporte=transporte, salvar_artefatos=True
    ) as s:
        assert s.modo == "com-llm"
        assert s.enviar(TEXTO_VAGO).status == "aguardando"
        destino = s.exportar_yaml("vago com llm")
        pasta = tmp_path / "saida" / s.id_sessao
    assert transporte.chamadas >= 1
    parametros = json.loads((pasta / "parametros.json").read_text(encoding="utf-8"))
    assert parametros["modo"] == "com-llm"
    assert parametros["consumo_llm"]["chamadas_provedor"] >= 1
    documento = yaml.safe_load(destino.read_text(encoding="utf-8"))
    assert documento["passos"][0]["esperado"]["uso_llm"] is True
    assert "LLM" in documento["descricao"]


def test_modo_sem_llm_nao_usa_provedor(tmp_path: Path) -> None:
    with _sessao(tmp_path, salvar_artefatos=True) as s:
        assert s.modo == "sem-llm"
        s.enviar(TEXTO_VAGO)
    parametros = json.loads(
        (tmp_path / "saida" / s.id_sessao / "parametros.json").read_text(encoding="utf-8")
    )
    assert parametros["consumo_llm"] is None


# --- REPL e CLI ---------------------------------------------------------------------------------


def _repl(tmp_path: Path, solicitante: str, linhas: list[str]) -> str:
    saida: list[str] = []
    with _sessao(tmp_path, solicitante) as s:
        executar_repl(s, linhas, saida.append)
    return "\n".join(saida)


def test_repl_ambiguidade_fila_e_erros(tmp_path: Path) -> None:
    texto = _repl(
        tmp_path,
        "TI",
        [
            TEXTO_AMBIGUO,
            "/escolher x",
            "/escolher 0",
            "/fila",
            "/inexistente",
            "/salvar",
            "",
            "/sair",
            "isto não é lido",
        ],
    )
    assert "[aguardando]" in texto and "[0] " in texto and "[1] " in texto
    assert "[concluida] ação=enviar" in texto
    assert "erro: uso: /escolher N" in texto
    assert "(nenhum escalado aberto)" in texto
    assert "erro: comando desconhecido: /inexistente" in texto
    assert "artefatos desligados" in texto
    assert "isto não é lido" not in texto


def test_repl_resolucao_com_trava_e_alias(tmp_path: Path) -> None:
    texto = _repl(
        tmp_path,
        "Marketing",
        [
            TEXTO_FOLHA,
            "/fila",
            f"/resolver enviar {PROTOCOLO_FOLHA}",
            '/resolver encerrar --por "analista.teste" --just "sem permissão"',
            "/resolver",
            "/resolver encerrar --por",
            "/nova",
            TEXTO_ALIAS,
            f'/resolver enviar {PROTOCOLO_AZUL} --alias "Agência Azul"',
            "/exportar caso alias",
        ],
    )
    assert "pode_enviar=False" in texto
    assert "erro: escalado bloqueado por permissão" in texto
    assert "escalado resolvido: encerrar por analista.teste" in texto
    assert "erro: uso: /resolver" in texto
    assert "erro: --por exige um valor" in texto
    assert "conversa nova." in texto
    assert "escalado resolvido: enviar" in texto
    assert "cenário proposto gravado em" in texto


def test_cli_testar_individual_fluxo_e_isolamento(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    antes = _oficiais()
    resultado = CliRunner().invoke(
        cli_app,
        ["testar-individual", "--solicitante", "Marketing", "--salvar-artefatos"],
        input=f"{TEXTO_ENVIO}\n/sair\n",
    )
    assert resultado.exit_code == 0, resultado.output
    assert "Isolamento: banco DuckDB :memory:" in resultado.output
    assert "[concluida] ação=enviar" in resultado.output
    pastas = list((tmp_path / "saida" / "teste_individual").iterdir())
    assert len(pastas) == 1 and (pastas[0] / "conversa.json").is_file()
    assert _oficiais() == antes


def test_cli_sem_flag_nao_grava_e_eof_encerra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    resultado = CliRunner().invoke(cli_app, ["testar-individual"], input=f"{TEXTO_ENVIO}\n")
    assert resultado.exit_code == 0, resultado.output
    assert list(tmp_path.iterdir()) == []


def test_cli_rejeita_solicitante_invalido(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    resultado = CliRunner().invoke(cli_app, ["testar-individual", "--solicitante", "Vendas"])
    assert resultado.exit_code != 0
    assert list(tmp_path.iterdir()) == []
