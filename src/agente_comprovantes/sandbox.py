"""Sandbox da demo (Fase 11): banco sintético isolado e execução dos cenários em YAML.

`AMBIENTE=sandbox` usa só `dados/processados/sandbox.duckdb`. Os dados aqui são 100% fictícios
(e-mails `.example`, CNPJs `99…`, contas inventadas) e seguem o mesmo esquema da carga.
Os cenários passam apenas por `GerenciadorSessoes` e `GrafoAgente`, sem LLM e sem custo.
"""

import random
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import yaml

from agente_comprovantes.adaptadores.repositorio.duckdb import RepositorioDuckDB
from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.sessao import GerenciadorSessoes, ResumoConversa
from agente_comprovantes.config import Configuracao
from agente_comprovantes.container import montar_grafo_duckdb
from agente_comprovantes.tratamento.carga import (
    _ESQUEMA_CENTROS_CUSTO,
    _ESQUEMA_COMPROVANTES,
    _ESQUEMA_FORNECEDORES,
    _ESQUEMA_SOLICITANTES,
    _VISAO_PAGAMENTOS,
    _tabela,
)
from agente_comprovantes.tratamento.normalizacao import nome_normalizado

# Relógio fixo: datas sem ano ("10/03") resolvem sempre contra este dia.
AGORA_SANDBOX = datetime(2025, 3, 20, 9, 0)
RESOLVIDO_POR_PADRAO = "financeiro.sandbox@olx.example"

_TABELAS_BASE_REAL = frozenset({"pedidos", "gabarito_treino", "quarentena"})
_TABELAS_DINAMICAS = (
    "conversas",
    "escalonamentos",
    "aliases_aprendidos",
    "memoria_casos",
    "auditoria",
)

CODIGO_BARRAS_44 = "".join(str((i * 7 + 3) % 10) for i in range(44))
CODIGO_BARRAS_47 = "".join(str((i * 3 + 1) % 10) for i in range(47))

ARQUIVO_AURORA_VIGENTE = "sbx_aurora_2via_b.xml"

# --- dados sintéticos --------------------------------------------------------

_CENTROS = [
    ("CC-MKT-01", "Campanhas e mídia", "Marketing", "não"),
    ("CC-TI-01", "Infraestrutura e nuvem", "TI", "não"),
    ("CC-RH-02", "Folha de pagamento", "RH", "sim (RH e Finanças)"),
    ("CC-JUR-01", "Contencioso e contratos", "Jurídico", "sim (Jurídico)"),
    ("CC-FIN-01", "Tesouraria", "Finanças", "não"),
]
_SOLICITANTES = [
    ("Marta Souza", "marta.souza@olx.example", "Marketing", "U-SBX-001"),
    ("Tiago Lima", "tiago.lima@olx.example", "TI", "U-SBX-002"),
    ("Rita Alves", "rita.alves@olx.example", "RH", "U-SBX-003"),
    ("Fábio Costa", "fabio.costa@olx.example", "Finanças", "U-SBX-004"),
]
# razão social, documento (CNPJ fictício), centro de custo padrão
_FORNECEDORES = [
    ("Gráfica Aurora", "99000000000101", "CC-MKT-01"),
    ("Studio Pixel", "99000000000202", "CC-MKT-01"),
    ("Azul Publicidade Digital", "99000000000303", "CC-MKT-01"),
    ("Locadora Vila Verde", "99000000000404", "CC-MKT-01"),
    ("Distribuidora Norte", "99000000000505", "CC-TI-01"),
    ("Cloud Servidores", "99000000000606", "CC-TI-01"),
    ("Folha de Pagamento Interna", "99000000000707", "CC-RH-02"),
    ("Escritório Lex Associados", "99000000000808", "CC-JUR-01"),
]
_DOCUMENTO = {nome: doc for nome, doc, _ in _FORNECEDORES}


def _comp(
    protocolo: str,
    fornecedor: str,
    dia: date,
    valor: str,
    centro: str,
    forma: str,
    arquivo: str,
    *,
    conta: str | None = None,
    barras: str | None = None,
    via: int = 1,
    emitido: datetime | None = None,
    linha: int = 1,
) -> dict[str, Any]:
    return {
        "protocolo": protocolo,
        "data": dia,
        "valor": Decimal(valor),
        "favorecido": fornecedor,
        "favorecido_normalizado": nome_normalizado(fornecedor),
        "documento": _DOCUMENTO[fornecedor],
        "tipo_documento": "CNPJ",
        "centro_custo": centro,
        "cc_origem": "arquivo",
        "forma": forma,
        "conta_destino": conta,
        "codigo_barras": barras,
        "via": via,
        "emitido": emitido or datetime(dia.year, dia.month, dia.day, 10, 0),
        "descricao": "pagamento sintético da demo",
        "autenticacao": None,
        "arquivo": arquivo,
        "linha_origem": linha,
        "aba": None,
        "layout": "sintetico",
        "origem": "sandbox",
    }


def _comprovantes() -> list[dict[str, Any]]:
    return [
        # 1 protocolo, 3 vias: vale a 2ª via de emissão mais recente (Regra 3 / visão `pagamentos`)
        _comp(
            "PAG-2025-900001",
            "Gráfica Aurora",
            date(2025, 3, 10),
            "4850.00",
            "CC-MKT-01",
            "PIX",
            "sbx_aurora_via1.xml",
            conta="0001-48501-7",
            via=1,
            emitido=datetime(2025, 3, 10, 10, 0),
        ),
        _comp(
            "PAG-2025-900001",
            "Gráfica Aurora",
            date(2025, 3, 10),
            "4850.00",
            "CC-MKT-01",
            "PIX",
            "sbx_aurora_2via_a.xml",
            conta="0001-48501-7",
            via=2,
            emitido=datetime(2025, 3, 11, 9, 0),
        ),
        _comp(
            "PAG-2025-900001",
            "Gráfica Aurora",
            date(2025, 3, 10),
            "4850.00",
            "CC-MKT-01",
            "PIX",
            ARQUIVO_AURORA_VIGENTE,
            conta="0001-48501-7",
            via=2,
            emitido=datetime(2025, 3, 12, 15, 30),
        ),
        _comp(
            "PAG-2025-900002",
            "Studio Pixel",
            date(2025, 3, 4),
            "1200.00",
            "CC-MKT-01",
            "PIX",
            "sbx_studio_pixel.xml",
            conta="0237-12009-4",
        ),
        # dois pagamentos distintos do mesmo fornecedor (ambiguidade)
        _comp(
            "PAG-2025-900010",
            "Distribuidora Norte",
            date(2025, 2, 14),
            "3300.00",
            "CC-TI-01",
            "PIX",
            "sbx_norte_fev.xml",
            conta="0341-33007-2",
        ),
        _comp(
            "PAG-2025-900011",
            "Distribuidora Norte",
            date(2025, 3, 14),
            "3900.00",
            "CC-TI-01",
            "TED",
            "sbx_norte_mar.xml",
            conta="0341-33007-2",
        ),
        # fornecedor só de TI: um PIX e um BOLETO (44 dígitos) com conta
        _comp(
            "PAG-2025-900020",
            "Cloud Servidores",
            date(2025, 2, 8),
            "6980.00",
            "CC-TI-01",
            "PIX",
            "sbx_cloud_fev.xml",
            conta="0104-69802-5",
        ),
        _comp(
            "PAG-2025-900021",
            "Cloud Servidores",
            date(2025, 3, 8),
            "7420.00",
            "CC-TI-01",
            "BOLETO",
            "sbx_cloud_boleto.xml",
            conta="0104-74208-1",
            barras=CODIGO_BARRAS_44,
        ),
        # folha: centro restrito (lido da coluna `restrito`, nunca hardcodado)
        _comp(
            "PAG-2025-900030",
            "Folha de Pagamento Interna",
            date(2025, 3, 5),
            "182340.00",
            "CC-RH-02",
            "TED",
            "sbx_folha_mar.xml",
            conta="0001-18234-0",
        ),
        # fornecedor que o financeiro vai apelidar na demo ("Agência Azul")
        _comp(
            "PAG-2025-900040",
            "Azul Publicidade Digital",
            date(2025, 3, 12),
            "2980.00",
            "CC-MKT-01",
            "PIX",
            "sbx_azul_mar.xml",
            conta="0033-29804-9",
        ),
        _comp(
            "PAG-2025-900050",
            "Locadora Vila Verde",
            date(2025, 3, 17),
            "1560.00",
            "CC-MKT-01",
            "BOLETO",
            "sbx_vilaverde.xml",
            barras=CODIGO_BARRAS_47,
        ),
        _comp(
            "PAG-2025-900060",
            "Escritório Lex Associados",
            date(2025, 3, 6),
            "9800.00",
            "CC-JUR-01",
            "TED",
            "sbx_lex.xml",
            conta="0745-98006-3",
        ),
    ]


# --- porte e seed -------------------------------------------------------------

# Total de linhas em `comprovantes` (os comprovantes-base entram na conta).
TOTAL_POR_TAMANHO: dict[str, int] = {"pequena": 50, "media": 5_000, "grande": 150_000}
_FORNECEDORES_EXTRAS = 50
# Datas sintéticas só em 2021-2022: nenhum pedido dos cenários (datas de 2025 ou sem ano
# contra `AGORA_SANDBOX`) as alcança, então os 7 cenários não mudam de resultado.
_INICIO_EXTRAS = date(2021, 1, 1)
_DIAS_EXTRAS = 730
_PRIMEIRO_NUMERO_EXTRA = 100_001  # os cenários usam PAG-2025-9000xx
_FORMAS = ("PIX", "TED", "BOLETO")


def _validar_tamanho(tamanho: str) -> int:
    if tamanho not in TOTAL_POR_TAMANHO:
        raise ValueError(
            f"tamanho de sandbox inválido: {tamanho!r} (use {list(TOTAL_POR_TAMANHO)})"
        )
    return TOTAL_POR_TAMANHO[tamanho]


def _fornecedores_extras(rng: random.Random) -> list[tuple[str, str, str]]:
    """`FORNECEDOR SANDBOX 001..050`, com CNPJ fictício `99…` e centro padrão sorteado."""
    centros = [c[0] for c in _CENTROS]
    return [
        (f"FORNECEDOR SANDBOX {n:03d}", f"99{1000 + n:012d}", rng.choice(centros))
        for n in range(1, _FORNECEDORES_EXTRAS + 1)
    ]


def _comprovantes_extras(
    rng: random.Random, fornecedores: list[tuple[str, str, str]], quantidade: int
) -> pa.Table:
    """Linhas sintéticas determinísticas, geradas por coluna (sem um dict por linha)."""
    colunas: dict[str, list[Any]] = {nome: [] for nome in _ESQUEMA_COMPROVANTES.names}
    for i in range(quantidade):
        nome, documento, centro = rng.choice(fornecedores)
        dia = _INICIO_EXTRAS + timedelta(days=rng.randrange(_DIAS_EXTRAS))
        forma = rng.choice(_FORMAS)
        barras = "".join(rng.choices("0123456789", k=44)) if forma == "BOLETO" else None
        conta = None
        if forma != "BOLETO" or rng.random() < 0.5:
            conta = (
                f"{rng.randrange(1, 9999):04d}-{rng.randrange(10000, 99999)}-{rng.randrange(10)}"
            )
        colunas["protocolo"].append(f"PAG-{dia.year}-{_PRIMEIRO_NUMERO_EXTRA + i:06d}")
        colunas["data"].append(dia)
        colunas["valor"].append(Decimal(rng.randrange(1_000, 5_000_000)).scaleb(-2))
        colunas["favorecido"].append(nome)
        colunas["favorecido_normalizado"].append(nome_normalizado(nome))
        colunas["documento"].append(documento)
        colunas["centro_custo"].append(centro)
        colunas["forma"].append(forma)
        colunas["conta_destino"].append(conta)
        colunas["codigo_barras"].append(barras)
        colunas["emitido"].append(datetime(dia.year, dia.month, dia.day, 10, 0))
        colunas["arquivo"].append(f"sbx_syn_{i + 1:06d}.xml")
    constantes: dict[str, Any] = {
        "tipo_documento": "CNPJ",
        "cc_origem": "arquivo",
        "via": 1,
        "descricao": "pagamento sintético da demo",
        "autenticacao": None,
        "linha_origem": 1,
        "aba": None,
        "layout": "sintetico",
        "origem": "sandbox",
    }
    for nome_coluna, valor in constantes.items():
        colunas[nome_coluna] = [valor] * quantidade
    arrays = [pa.array(colunas[campo.name], type=campo.type) for campo in _ESQUEMA_COMPROVANTES]
    return pa.Table.from_arrays(arrays, schema=_ESQUEMA_COMPROVANTES)


def _recusar_base_oficial(conexao: duckdb.DuckDBPyConnection) -> None:
    existentes = {
        str(linha[0])
        for linha in conexao.execute("SELECT table_name FROM information_schema.tables").fetchall()
    }
    if existentes & _TABELAS_BASE_REAL:
        raise ValueError("a conexão parece ser a base oficial: o sandbox não a sobrescreve")


def limpar_dinamicas(conexao: duckdb.DuckDBPyConnection) -> None:
    """Apaga conversas, escalonamentos, memória e auditoria: volta ao estado inicial da demo."""
    _recusar_base_oficial(conexao)
    for tabela in _TABELAS_DINAMICAS:
        conexao.execute(f"DROP TABLE IF EXISTS {tabela}")


def popular_sandbox(
    conexao: duckdb.DuckDBPyConnection, *, tamanho: str = "pequena", seed: int = 42
) -> None:
    """Cria e popula do zero os cadastros, `comprovantes` e a visão `pagamentos`.

    Os 12 comprovantes-base dos cenários ficam sempre intactos; o restante até o total do
    `tamanho` é sintético e determinístico (`random.Random(seed)`), com fornecedores próprios.
    Também apaga as tabelas de conversa, memória e auditoria, para cada execução partir do
    mesmo ponto. Recusa uma conexão que já tenha tabelas da base oficial.
    """
    total = _validar_tamanho(tamanho)
    _recusar_base_oficial(conexao)
    conexao.execute("DROP VIEW IF EXISTS pagamentos")
    limpar_dinamicas(conexao)
    rng = random.Random(seed)
    extras = _fornecedores_extras(rng)
    base = _comprovantes()
    adicionais = _comprovantes_extras(rng, extras, max(total - len(base), 0))

    def linhas(esquema_colunas: list[str], dados: list[tuple[Any, ...]]) -> list[dict[str, Any]]:
        return [dict(zip(esquema_colunas, linha, strict=True)) for linha in dados]

    _tabela(
        conexao,
        "centros_custo",
        linhas(["codigo", "descricao", "area_dona", "restrito"], _CENTROS),
        _ESQUEMA_CENTROS_CUSTO,
    )
    _tabela(
        conexao,
        "solicitantes",
        linhas(["nome", "email", "area", "id_slack"], _SOLICITANTES),
        _ESQUEMA_SOLICITANTES,
    )
    _tabela(
        conexao,
        "fornecedores",
        linhas(["razao_social", "documento", "centro_custo_padrao"], [*_FORNECEDORES, *extras]),
        _ESQUEMA_FORNECEDORES,
    )
    comprovantes = pa.concat_tables(
        [pa.Table.from_pylist(base, schema=_ESQUEMA_COMPROVANTES), adicionais]
    )
    conexao.register("lote_comprovantes", comprovantes)
    try:
        conexao.execute("CREATE OR REPLACE TABLE comprovantes AS SELECT * FROM lote_comprovantes")
    finally:
        conexao.unregister("lote_comprovantes")
    conexao.execute(_VISAO_PAGAMENTOS)


def recriar_sandbox(caminho: Path, *, tamanho: str = "pequena", seed: int = 42) -> None:
    """Apaga o arquivo anterior e recria o banco em `caminho`. Nunca aceita `agente.duckdb`."""
    base = Configuracao().caminho_duckdb_base
    if caminho.name == base.name or caminho.resolve() == base.resolve():
        raise ValueError(f"{caminho.name} é a base oficial: o sandbox usa outro arquivo")
    _validar_tamanho(tamanho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    for arquivo in (caminho, caminho.with_name(caminho.name + ".wal")):
        arquivo.unlink(missing_ok=True)
    conexao = duckdb.connect(str(caminho))
    try:
        popular_sandbox(conexao, tamanho=tamanho, seed=seed)
    finally:
        conexao.close()


# --- cenários ----------------------------------------------------------------


@dataclass(frozen=True)
class ResultadoCenario:
    nome: str
    arquivo: str
    passou: bool
    falhas: tuple[str, ...] = ()


def carregar_cenarios(pasta: Path) -> list[dict[str, Any]]:
    """Lê `*.yaml` em ordem de nome. Cada dicionário ganha a chave `arquivo`."""
    cenarios: list[dict[str, Any]] = []
    for caminho in sorted(pasta.glob("*.yaml")):
        dados = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        if not isinstance(dados, dict) or not isinstance(dados.get("passos"), list):
            raise ValueError(f"cenário inválido (falta `passos`): {caminho.name}")
        cenarios.append({**dados, "arquivo": caminho.name})
    return cenarios


_PROTOCOLO = re.compile(r"PAG-\d{4}-\d{6}")
_DIGITOS_LONGOS = re.compile(r"\d{5,}")
_MAX_LINHAS = 5


class _Falha(Exception):
    """Divergência entre o esperado e o observado em um passo (mensagem sem dados sensíveis)."""


@dataclass
class _Observado:
    acao: str
    regra: str
    uso_llm: bool
    protocolo: str
    arquivo: str | None
    mensagens: list[str]
    opcoes: int
    pode_enviar: bool | None = None


class _Execucao:
    def __init__(self, conexao: duckdb.DuckDBPyConnection) -> None:
        self._con = conexao
        grafo = montar_grafo_duckdb(conexao, com_auditoria=False, com_llm=False, com_memoria=True)
        repositorio = RepositorioDuckDB(conexao)
        centros = {c.codigo: c for c in repositorio.listar_centros()}
        self._ger = GerenciadorSessoes(
            conexao,
            grafo,
            repositorio,
            centros,
            agora=lambda: AGORA_SANDBOX,
            memoria=grafo.memoria,
        )
        self._segredos = self._ler_segredos()
        self._id_conversa: str | None = None
        self._id_escalonamento: str | None = None

    def _ler_segredos(self) -> set[str]:
        """Contas e códigos de barras do seed: nenhum pode aparecer em resposta alguma."""
        linhas = self._con.execute(
            "SELECT conta_destino, codigo_barras FROM comprovantes"
        ).fetchall()
        segredos: set[str] = set()
        for valor in (v for linha in linhas for v in linha if v):
            segredos.add(str(valor))
            segredos.add(re.sub(r"\D", "", str(valor)))
        segredos.discard("")
        return segredos

    # --- leitura de verificação -------------------------------------------

    def _estado(self, id_conversa: str) -> EstadoPedido:
        """Só leitura, para validar `protocolo`, `arquivo` e `uso_llm` da decisão salva."""
        linha = self._con.execute(
            "SELECT estado_json FROM conversas WHERE id_conversa = ?", [id_conversa]
        ).fetchone()
        if linha is None:
            raise _Falha("conversa não encontrada após o passo")
        return EstadoPedido.model_validate_json(linha[0])

    def _observar_conversa(self, resumo: ResumoConversa) -> _Observado:
        estado = self._estado(resumo.id_conversa)
        decisao = estado.decisao
        if decisao is None:
            raise _Falha("conversa sem decisão")
        pode_enviar: bool | None = None
        if resumo.id_escalonamento:
            self._id_escalonamento = resumo.id_escalonamento
            item = self._ger.obter_escalado(resumo.id_escalonamento)
            pode_enviar = item.pode_enviar if item else None
        return _Observado(
            acao=decisao.acao,
            regra=decisao.regra,
            uso_llm=estado.uso_llm,
            protocolo=decisao.protocolo,
            arquivo=decisao.arquivo,
            mensagens=[m.texto for m in resumo.mensagens if m.papel == "agente"],
            opcoes=len(resumo.opcoes),
            pode_enviar=pode_enviar,
        )

    # --- passos -------------------------------------------------------------

    def _chamar(self, passo: dict[str, Any]) -> _Observado:
        tipo = passo["acao"]
        if tipo == "iniciar":
            resumo = self._ger.iniciar_conversa(passo["solicitante"], passo["texto"])
            self._id_conversa, self._id_escalonamento = resumo.id_conversa, None
            return self._observar_conversa(resumo)
        if tipo in ("responder", "escolher"):
            if self._id_conversa is None:
                raise _Falha("passo sem conversa iniciada")
            if tipo == "responder":
                resumo = self._ger.responder_mensagem(self._id_conversa, passo["texto"])
            else:
                resumo = self._ger.escolher_opcao(self._id_conversa, int(passo["indice"]))
            return self._observar_conversa(resumo)
        if tipo == "resolver_escalado":
            return self._resolver(passo)
        raise _Falha(f"tipo de passo desconhecido: {tipo!r}")

    def _resolver(self, passo: dict[str, Any]) -> _Observado:
        if self._id_escalonamento is None:
            raise _Falha("passo sem escalonamento aberto")
        acao_financeiro = passo["acao_financeiro"]
        item = self._ger.resolver_escalado(
            self._id_escalonamento,
            acao_financeiro=acao_financeiro,
            protocolo=passo.get("protocolo"),
            justificativa=passo.get("justificativa", ""),
            resolvido_por=passo.get("resolvido_por", RESOLVIDO_POR_PADRAO),
            alias_aprendido=passo.get("alias_aprendido"),
        )
        resumo = self._ger.obter_conversa(item.id_conversa)
        if resumo is None:
            raise _Falha("conversa sumiu após resolver o escalado")
        return _Observado(
            acao=resumo.acao or "",
            regra=item.regra,
            uso_llm=self._estado(item.id_conversa).uso_llm,
            protocolo=item.protocolo or "",
            arquivo=None if acao_financeiro == "enviar" else "",
            mensagens=[m.texto for m in resumo.mensagens if m.papel == "agente"],
            opcoes=len(resumo.opcoes),
            pode_enviar=item.pode_enviar,
        )

    # --- verificações -------------------------------------------------------

    def _vazamentos(self, mensagens: list[str]) -> list[str]:
        problemas: list[str] = []
        for texto in mensagens:
            if len([x for x in texto.splitlines() if x.strip()]) > _MAX_LINHAS:
                problemas.append(f"resposta com mais de {_MAX_LINHAS} linhas")
            if _DIGITOS_LONGOS.search(_PROTOCOLO.sub("", texto)):
                problemas.append("resposta com mais de 4 dígitos seguidos")
            if any(segredo in texto for segredo in self._segredos):
                problemas.append("resposta com conta ou código de barras do cadastro")
        return problemas

    def _verificar(self, esperado: dict[str, Any], obs: _Observado) -> list[str]:
        problemas: list[str] = []

        def conferir(campo: str, obtido: object) -> None:
            if campo in esperado and esperado[campo] != obtido:
                problemas.append(f"{campo}: esperado {esperado[campo]!r}, obtido {obtido!r}")

        if "acao" not in esperado:
            problemas.append("`esperado.acao` ausente no YAML")
        conferir("acao", obs.acao)
        conferir("regra", obs.regra)
        conferir("protocolo", obs.protocolo)
        conferir("arquivo", obs.arquivo)
        conferir("opcoes", obs.opcoes)
        conferir("pode_enviar", obs.pode_enviar)
        if esperado.get("uso_llm", False) != obs.uso_llm:
            problemas.append(f"uso_llm: esperado {esperado.get('uso_llm', False)!r}")
        if obs.acao != "enviar" and (obs.protocolo or obs.arquivo):
            problemas.append("protocolo/arquivo preenchidos fora de `enviar`")
        if obs.acao == "enviar" and not obs.protocolo:
            problemas.append("`enviar` sem protocolo")
        ultima = obs.mensagens[-1] if obs.mensagens else ""
        problemas += [
            f"resposta sem o trecho esperado {t!r}"
            for t in esperado.get("contem", [])
            if t not in ultima
        ]
        problemas += [
            f"resposta traz o trecho proibido {t!r}"
            for t in esperado.get("nao_contem", [])
            if t in ultima
        ]
        if "aliases_contem" in esperado:
            aliases = {a.alias_normalizado for a in self._ger.listar_aliases()}
            problemas += [
                f"alias não aprendido: {a!r}"
                for a in esperado["aliases_contem"]
                if nome_normalizado(a) not in aliases
            ]
        return problemas + self._vazamentos(obs.mensagens)

    def passo(self, passo: dict[str, Any]) -> list[str]:
        """Executa um passo e devolve as divergências (lista vazia = passou)."""
        esperado = passo.get("esperado", {})
        esperar_erro = passo.get("esperar_erro")
        try:
            obs = self._chamar(passo)
        except (ValueError, LookupError) as erro:
            if esperar_erro != type(erro).__name__:
                return [f"erro inesperado {type(erro).__name__}: {erro}"]
            trecho = passo.get("mensagem_contem")
            if trecho and trecho not in str(erro):
                return [f"mensagem do erro sem {trecho!r}"]
            return []
        if esperar_erro:
            return [f"esperava {esperar_erro}, mas o passo foi aceito"]
        return self._verificar(esperado, obs)


def _executar_cenario(
    cenario: dict[str, Any], conexao: duckdb.DuckDBPyConnection
) -> ResultadoCenario:
    nome, arquivo = str(cenario.get("nome", cenario["arquivo"])), str(cenario["arquivo"])
    try:
        limpar_dinamicas(conexao)  # cadastros e comprovantes não mudam entre cenários
        execucao = _Execucao(conexao)
        for numero, passo in enumerate(cenario["passos"], start=1):
            try:
                problemas = execucao.passo(passo)
            except _Falha as falha:
                problemas = [str(falha)]
            if problemas:
                falhas = tuple(f"passo {numero} ({passo.get('acao')}): {p}" for p in problemas)
                return ResultadoCenario(nome, arquivo, False, falhas)
    except Exception as erro:  # um cenário quebrado não pode derrubar os demais
        return ResultadoCenario(nome, arquivo, False, (f"{type(erro).__name__}: {erro}",))
    return ResultadoCenario(nome, arquivo, True)


def executar_cenarios(
    pasta: Path,
    *,
    conexao: duckdb.DuckDBPyConnection,
    tamanho: str = "pequena",
    seed: int = 42,
    repopular: bool = True,
) -> list[ResultadoCenario]:
    """Roda cada YAML em ordem, cada um com as tabelas dinâmicas zeradas. Sem LLM.

    Popula o sandbox uma vez (`repopular=True`); quem já populou a conexão passa `False`.
    """
    cenarios = carregar_cenarios(pasta)
    if repopular:
        popular_sandbox(conexao, tamanho=tamanho, seed=seed)
    return [_executar_cenario(c, conexao) for c in cenarios]
