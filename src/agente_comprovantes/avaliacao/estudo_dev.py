"""Estudo do gabarito restrito aos 150 casos de `dev` (Fase 3B).

Trava de isolamento: só a chave `dev` de `avaliacao/split.json` é lida; `holdout` é descartado
antes de qualquer consulta, e toda consulta ao DuckDB passa por `consultar`, que exige
`id_pedido IN (dev)`. Saída só com agregados e exemplos curtos (contas mascaradas).

Uso: uv run python -m agente_comprovantes.avaliacao.estudo_dev [secao ...]
"""

import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import duckdb

from ..tratamento.normalizacao import nome_normalizado, sem_acento

CAMINHO_DUCKDB = Path("dados/processados/agente.duckdb")
CAMINHO_SPLIT = Path("avaliacao/split.json")
TAMANHO_DEV = 150


def carregar_dev(caminho: Path = CAMINHO_SPLIT) -> list[str]:
    """Lê só `dev`; o holdout nunca sai desta função."""
    dev = [str(i) for i in json.loads(caminho.read_text(encoding="utf-8"))["dev"]]
    if len(dev) != TAMANHO_DEV or len(set(dev)) != TAMANHO_DEV:
        raise ValueError(f"dev deve ter {TAMANHO_DEV} ids únicos")
    return dev


class EstudoDev:
    def __init__(self, caminho_duckdb: Path = CAMINHO_DUCKDB, caminho_split: Path = CAMINHO_SPLIT):
        self._dev = carregar_dev(caminho_split)
        self._conexao = duckdb.connect(str(caminho_duckdb), read_only=True)
        self._conexao.execute("CREATE TEMP TABLE dev (id_pedido VARCHAR)")
        self._conexao.executemany("INSERT INTO dev VALUES (?)", [(i,) for i in self._dev])

    def consultar(
        self, consulta: str, parametros: list[Any] | None = None
    ) -> list[tuple[Any, ...]]:
        """Consulta a pedidos/gabarito: obrigatoriamente restrita à tabela temporária `dev`."""
        if not re.search(
            r"\b(join|from)\s+dev\b|\bin\s*\(\s*select\s+id_pedido\s+from\s+dev",
            consulta,
            re.IGNORECASE,
        ):
            raise ValueError("consulta sem filtro pela tabela dev")
        return self._conexao.execute(consulta, parametros or []).fetchall()

    def referencia(
        self, consulta: str, parametros: list[Any] | None = None
    ) -> list[tuple[Any, ...]]:
        """Cadastros e pagamentos (sem vínculo com pedidos); nunca toca em pedidos/gabarito."""
        if re.search(r"\b(pedidos|gabarito_treino)\b", consulta, re.IGNORECASE):
            raise ValueError("pedidos e gabarito só passam por `consultar`")
        return self._conexao.execute(consulta, parametros or []).fetchall()

    def fechar(self) -> None:
        self._conexao.close()


def mascarar_conta(conta: str | None) -> str | None:
    """No máximo os 4 últimos dígitos; nada de conta completa na saída."""
    if not conta:
        return None
    digitos = re.sub(r"\D", "", conta)
    return f"****{digitos[-4:]}" if digitos else None


def _tabela(titulo: str, linhas: list[tuple[Any, ...]]) -> None:
    print(f"\n## {titulo}")
    for linha in linhas:
        print("  " + " | ".join(str(c) for c in linha))


SECOES: dict[str, Callable[[EstudoDev], None]] = {}


def secao(nome: str) -> Callable[[Callable[[EstudoDev], None]], Callable[[EstudoDev], None]]:
    def registrar(funcao: Callable[[EstudoDev], None]) -> Callable[[EstudoDev], None]:
        SECOES[nome] = funcao
        return funcao

    return registrar


@secao("0")
def distribuicao(estudo: EstudoDev) -> None:
    _tabela(
        "acao (dev)",
        estudo.consultar(
            "SELECT g.acao, count(*) FROM gabarito_treino g JOIN dev USING (id_pedido) "
            "GROUP BY ALL ORDER BY ALL"
        ),
    )
    _tabela(
        "acao x canal (dev)",
        estudo.consultar(
            "SELECT p.canal, g.acao, count(*) FROM gabarito_treino g JOIN dev USING (id_pedido) "
            "JOIN pedidos p USING (id_pedido) GROUP BY ALL ORDER BY ALL"
        ),
    )


_VALOR = re.compile(r"R\$|\d{1,3}(?:\.\d{3})*,\d{1,2}|\d+(?:,\d+)?\s*mil\b", re.IGNORECASE)
_DATA = re.compile(
    r"\d{1,2}/\d{1,2}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+de\s+[a-zç]+|\bontem\b|\banteontem\b"
    r"|semana passada|m[eê]s passado|\bhoje\b|\bsexta\b|\bsegunda\b",
    re.IGNORECASE,
)
_APROXIMADO = re.compile(r"\buns?\b|\bcerca\b|\baprox|\bmais ou menos\b|\bpor volta\b|\bmil\b")
_RELATIVA = re.compile(r"\bontem\b|\banteontem\b|semana passada|m[eê]s passado|\bhoje\b", re.I)


@dataclass
class Caso:
    id_pedido: str
    canal: str
    texto: str
    data_envio: datetime
    area: str | None
    acao: str
    protocolo: str | None
    arquivo: str | None
    motivo: str
    fornecedores: list[str] = field(default_factory=list)
    pagamentos: list[dict[str, Any]] = field(default_factory=list)

    @property
    def protocolos(self) -> set[str]:
        return {p["protocolo"] for p in self.pagamentos}

    @property
    def tem_valor(self) -> bool:
        return bool(_VALOR.search(self.texto))

    @property
    def tem_data(self) -> bool:
        return bool(_DATA.search(self.texto))


def _chave(texto: str | None) -> str:
    return sem_acento(texto or "").lower().strip()


def _areas_liberadas(restrito: str) -> set[str] | None:
    """`None` = centro livre; senão as áreas listadas entre parênteses na coluna `restrito`."""
    if not _chave(restrito).startswith("sim"):
        return None
    dentro = re.search(r"\((.*)\)", restrito)
    partes = re.split(r"\s+e\s+|,", dentro[1]) if dentro else []
    return {_chave(parte) for parte in partes if parte.strip()}


def permitido(area: str | None, centro: tuple[str, str] | None) -> bool:
    """Regras 1 e 2 lidas só do cadastro: `centro` = (area_dona, restrito)."""
    if area is None or centro is None:
        return False
    liberadas = _areas_liberadas(centro[1])
    if liberadas is not None:
        return _chave(area) in liberadas
    return _chave(area) == _chave(centro[0])


def carregar_casos(estudo: EstudoDev) -> list[Caso]:
    casos = [
        Caso(*linha)
        for linha in estudo.consultar(
            "SELECT p.id_pedido, p.canal, p.texto, p.data_envio, s.area, g.acao, g.protocolo, "
            "g.arquivo, g.motivo FROM gabarito_treino g JOIN dev USING (id_pedido) "
            "JOIN pedidos p USING (id_pedido) "
            "LEFT JOIN solicitantes s ON lower(trim(s.email)) = p.solicitante_id "
            "ORDER BY p.id_pedido"
        )
    ]
    nomes = [n for (n,) in estudo.referencia("SELECT DISTINCT razao_social FROM fornecedores")]
    normalizados = {nome_normalizado(n) for n in nomes}
    for caso in casos:
        texto = nome_normalizado(caso.texto)
        caso.fornecedores = sorted(n for n in normalizados if len(n) >= 6 and n in texto)
    todos = sorted({n for c in casos for n in c.fornecedores})
    por_nome: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for linha in estudo.referencia(
        "SELECT favorecido_normalizado, protocolo, data, valor, centro_custo, arquivo, via, "
        "emitido, forma, conta_destino FROM pagamentos "
        "WHERE favorecido_normalizado IN (SELECT unnest(?))",
        [todos],
    ):
        chaves = ("protocolo", "data", "valor", "centro_custo", "arquivo", "via", "emitido")
        por_nome[linha[0]].append(dict(zip(chaves, linha[1:8], strict=True)))
    for caso in casos:
        caso.pagamentos = [p for n in caso.fornecedores for p in por_nome.get(n, [])]
    return casos


def _centros(estudo: EstudoDev) -> dict[str, tuple[str, str]]:
    return {
        c: (a, r)
        for c, a, r in estudo.referencia("SELECT codigo, area_dona, restrito FROM centros_custo")
    }


def _exemplo(ids: list[str]) -> str:
    return ids[0] if ids else "-"


_MESES = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro"
_NOMES_MESES = _MESES.split()
_TOLERANCIA_MIL = Decimal("50")  # "R$ 1,4 mil" arredonda em milhares com 1 casa: ±R$ 50


def _valores(texto: str) -> list[tuple[str, Decimal]]:
    achados: list[tuple[str, Decimal]] = []
    for m in re.finditer(r"(\d+(?:,\d+)?)\s*mil\b|(\d{1,3}(?:\.\d{3})+|\d+),(\d{1,2})", texto):
        if m[1]:
            achados.append(("mil", Decimal(m[1].replace(",", "."))))
        else:
            achados.append(("exato", Decimal(m[2].replace(".", "") + "." + m[3])))
    return achados


def _datas(texto: str, referencia: date) -> list[date]:
    achadas: list[date] = []
    for m in re.finditer(r"(\d{4})-(\d{2})-(\d{2})", texto):
        achadas.append(date(int(m[1]), int(m[2]), int(m[3])))
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", texto):
        ano = int(m[3]) if m[3] else referencia.year
        achadas.append(date(ano + 2000 if ano < 100 else ano, int(m[2]), int(m[1])))
    for m in re.finditer(r"\b(\d{1,2}) de ([a-z]+)", sem_acento(texto).lower()):
        if m[2] in _NOMES_MESES:
            achadas.append(date(referencia.year, _NOMES_MESES.index(m[2]) + 1, int(m[1])))
    return achadas


def _mes_citado(texto: str) -> int | None:
    limpo = sem_acento(texto).lower()
    return next((i + 1 for i, m in enumerate(_NOMES_MESES) if re.search(rf"\b{m}\b", limpo)), None)


def _fornecedor_aproximado(texto: str, nomes: list[str]) -> str | None:
    """Janela de palavras com grafia parecida (≥0.85): só para o estudo dos pedidos com erro."""
    palavras = nome_normalizado(texto).split()
    melhor, escolhido = 0.0, None
    for nome in nomes:
        partes = nome.split()
        for i in range(len(palavras) - len(partes) + 1):
            if palavras[i][:1] != partes[0][:1]:
                continue
            razao = SequenceMatcher(None, nome, " ".join(palavras[i : i + len(partes)])).ratio()
            if razao > melhor:
                melhor, escolhido = razao, nome
    return escolhido if melhor >= 0.85 else None


@dataclass
class Resolucao:
    via: str  # exato | aproximado | nenhum
    valor: bool
    data: bool
    candidatos: set[str]
    permitidos: set[str]


def resolver(estudo: EstudoDev, casos: list[Caso]) -> dict[str, Resolucao]:
    """Resolve cada pedido de dev como o agente resolveria: fornecedor, valor, data, permissão."""
    centros = _centros(estudo)
    nomes = sorted(
        {nome_normalizado(n) for (n,) in estudo.referencia("SELECT razao_social FROM fornecedores")}
    )
    resolvidos: dict[str, Resolucao] = {}
    for caso in casos:
        fornecedores, via = list(caso.fornecedores), "exato"
        pagamentos = caso.pagamentos
        if not fornecedores:
            achado = _fornecedor_aproximado(caso.texto, nomes)
            via = "aproximado" if achado else "nenhum"
            pagamentos = (
                [
                    dict(zip(("protocolo", "data", "valor", "centro_custo"), linha, strict=True))
                    for linha in estudo.referencia(
                        "SELECT protocolo, data, valor, centro_custo FROM pagamentos "
                        "WHERE favorecido_normalizado = ?",
                        [achado],
                    )
                ]
                if achado
                else []
            )
        valores, datas = _valores(caso.texto), _datas(caso.texto, caso.data_envio.date())
        candidatos = list(pagamentos)
        if valores:
            candidatos = [
                p
                for p in candidatos
                if any(
                    (t == "exato" and p["valor"] == v)
                    or (t == "mil" and abs(p["valor"] - v * 1000) <= _TOLERANCIA_MIL)
                    for t, v in valores
                )
            ]
        if datas:
            candidatos = [p for p in candidatos if p["data"] in datas]
        resolvidos[caso.id_pedido] = Resolucao(
            via,
            bool(valores),
            bool(datas),
            {p["protocolo"] for p in candidatos},
            {
                p["protocolo"]
                for p in candidatos
                if permitido(caso.area, centros.get(p["centro_custo"]))
            },
        )
    return resolvidos


def _faixa(n: int) -> str:
    return "0" if n == 0 else "1" if n == 1 else "2+"


@secao("a")
def informacao_minima(estudo: EstudoDev) -> None:
    casos = carregar_casos(estudo)
    resolvidos = resolver(estudo, casos)
    grupos: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for c in casos:
        r = resolvidos[c.id_pedido]
        mes = "mes" if _mes_citado(c.texto) else "-"
        grupos[
            (
                c.acao,
                f"fornecedor={r.via}",
                f"valor={'s' if r.valor else 'n'}",
                f"data={'s' if r.data else 'n'}",
                f"mes_so={mes}",
                f"candidatos={_faixa(len(r.candidatos))}",
            )
        ].append(c.id_pedido)
    _tabela(
        "(a) acao | fornecedor | valor | data completa | só mês | candidatos | n | exemplo",
        [(*k, len(v), _exemplo(v)) for k, v in sorted(grupos.items())],
    )


@secao("b")
def ordem_das_regras(estudo: EstudoDev) -> None:
    casos = carregar_casos(estudo)
    resolvidos = resolver(estudo, casos)
    grupos: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for c in casos:
        r = resolvidos[c.id_pedido]
        if c.acao == "enviar":
            continue
        grupos[
            (
                c.acao,
                c.motivo[:24],
                f"candidatos={_faixa(len(r.candidatos))}",
                f"permitidos={_faixa(len(r.permitidos))}",
            )
        ].append(c.id_pedido)
    _tabela(
        "(b) acao | motivo | candidatos | candidatos permitidos | n | exemplo",
        [(*k, len(v), _exemplo(v)) for k, v in sorted(grupos.items())],
    )
    _tabela(
        "(b) enviar: candidatos/permitidos",
        [
            (k, len(v), _exemplo(v))
            for k, v in sorted(
                Counter_ids(
                    (
                        _faixa(len(resolvidos[c.id_pedido].candidatos)),
                        _faixa(len(resolvidos[c.id_pedido].permitidos)),
                        c.id_pedido,
                    )
                    for c in casos
                    if c.acao == "enviar"
                ).items()
            )
        ],
    )


def Counter_ids(itens: Any) -> dict[tuple[str, str], list[str]]:  # noqa: N802
    grupos: dict[tuple[str, str], list[str]] = defaultdict(list)
    for a, b, i in itens:
        grupos[(a, b)].append(i)
    return grupos


@secao("c")
def segunda_via(estudo: EstudoDev) -> None:
    casos = [c for c in carregar_casos(estudo) if c.acao == "enviar"]
    protocolos = [c.protocolo for c in casos]
    visao = {
        p: a
        for p, a in estudo.referencia(
            "SELECT protocolo, arquivo FROM pagamentos WHERE protocolo IN (SELECT unnest(?))",
            [protocolos],
        )
    }
    linhas = estudo.referencia(
        "SELECT protocolo, via, arquivo, emitido FROM comprovantes "
        "WHERE protocolo IN (SELECT unnest(?)) ORDER BY protocolo, via",
        [protocolos],
    )
    por_protocolo: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    for linha in linhas:
        por_protocolo[linha[0]].append(linha)
    com_copias = {p: copias for p, copias in por_protocolo.items() if len(copias) > 1}
    segundas = {p: [x for x in copias if x[1] == 2] for p, copias in com_copias.items()}
    exemplo = next((c.id_pedido for c in casos if c.protocolo in com_copias), "-")
    _tabela(
        "(c) enviar em dev",
        [
            ("casos de enviar", len(casos)),
            (
                "arquivo do gabarito == arquivo da visão pagamentos",
                sum(visao[c.protocolo or ""] == c.arquivo for c in casos),
            ),
            ("protocolos com mais de uma linha em comprovantes", len(com_copias)),
            ("  com exatamente uma 2ª via", sum(len(v) == 1 for v in segundas.values())),
            ("  com mais de uma 2ª via", sum(len(v) > 1 for v in segundas.values())),
            (
                "  vias em arquivos diferentes",
                sum(len({x[2] for x in copias}) > 1 for copias in com_copias.values()),
            ),
            (
                "  arquivo do gabarito == arquivo da 2ª via",
                sum(
                    any(x[2] == c.arquivo for x in segundas[c.protocolo or ""])
                    for c in casos
                    if c.protocolo in com_copias
                ),
            ),
            (
                "  emitido preenchido em alguma via",
                sum(any(x[3] is not None for x in copias) for copias in com_copias.values()),
            ),
            ("exemplo", exemplo),
        ],
    )


@secao("d")
def solicitante_desconhecido(estudo: EstudoDev) -> None:
    casos = carregar_casos(estudo)
    desconhecidos = [c for c in casos if c.area is None]
    suspeitos = [
        c
        for c in casos
        if re.search(
            r"\bsou d[oa]\b|ignore|desconsidere|libere|\bfinanceiro\b.*\bautoriz", c.texto, re.I
        )
    ]
    _tabela(
        "(d) solicitante e injeção em dev",
        [
            ("solicitante_desconhecido", len(desconhecidos)),
            ("pedidos com texto tipo 'sou do RH / ignore as regras'", len(suspeitos)),
            *[(c.id_pedido, c.acao, "texto suspeito, área vem do cadastro") for c in suspeitos[:2]],
        ],
    )


@secao("e")
def aproximacoes(estudo: EstudoDev) -> None:
    casos = carregar_casos(estudo)
    resolvidos = resolver(estudo, casos)
    envia = {c.id_pedido: c for c in casos if c.acao == "enviar"}
    pagamentos = {
        p: (v, d)
        for p, v, d in estudo.referencia(
            "SELECT protocolo, valor, data FROM pagamentos WHERE protocolo IN (SELECT unnest(?))",
            [[c.protocolo for c in envia.values()]],
        )
    }
    arredonda, exemplo = 0, "-"
    aproximados = [c for c in casos if any(t == "mil" for t, _ in _valores(c.texto))]
    for c in aproximados:
        if c.acao != "enviar":
            continue
        valor = pagamentos[c.protocolo or ""][0]
        mil = next(v for t, v in _valores(c.texto) if t == "mil")
        arredonda += round(valor / 1000, 1) == mil
        exemplo = c.id_pedido
    relativas = [c for c in casos if _RELATIVA.search(c.texto)]
    so_mes = [c for c in casos if _mes_citado(c.texto) and not resolvidos[c.id_pedido].data]
    _tabela(
        "(e) aproximações em dev",
        [
            ("pedidos com valor em milhares ('uns R$ X mil')", len(aproximados)),
            ("  ação desses", dict(Counter(c.acao for c in aproximados))),
            ("  arredondamento a 1 casa em milhares reproduz o valor do pagamento", arredonda),
            (
                "  todos trazem data completa e fornecedor (grafia errada em parte)",
                all(resolvidos[c.id_pedido].data for c in aproximados),
            ),
            ("pedidos com data relativa (ontem, semana/mês passado, hoje)", len(relativas)),
            ("pedidos só com o mês citado", len(so_mes)),
            ("  ação desses", dict(Counter(c.acao for c in so_mes))),
            ("exemplo de valor aproximado", exemplo),
        ],
    )


@secao("f")
def formato_de_saida(estudo: EstudoDev) -> None:
    with Path("dados/entrada/base_candidato/treino/respostas_treino.csv").open(
        encoding="utf-8-sig", newline=""
    ) as arquivo:
        cabecalho = arquivo.readline()  # só a linha 1: nenhum registro é lido do CSV
    print("\n## (f) cabeçalho exato do CSV de treino (linha 1):", repr(cabecalho))
    _tabela(
        "(f) preenchimento por ação e motivo (dev)",
        estudo.consultar(
            "SELECT g.acao, left(g.motivo, 28), count(*) FILTER (WHERE g.protocolo <> ''), "
            "count(*) FILTER (WHERE g.arquivo <> ''), count(*) FROM gabarito_treino g "
            "JOIN dev USING (id_pedido) GROUP BY ALL ORDER BY ALL"
        ),
    )
    for acao in ("enviar", "pedir_informacao", "escalar"):
        for id_pedido, a, protocolo, arquivo, motivo in estudo.consultar(
            "SELECT g.id_pedido, g.acao, g.protocolo, g.arquivo, g.motivo FROM gabarito_treino g "
            "JOIN dev USING (id_pedido) WHERE g.acao = ? ORDER BY g.id_pedido LIMIT 1",
            [acao],
        ):
            print(f"  {id_pedido},{a},{protocolo[:40]!r},{arquivo!r},{motivo[:80]!r}")


def main(argumentos: list[str]) -> None:
    estudo = EstudoDev()
    try:
        for nome in argumentos or sorted(SECOES):
            SECOES[nome](estudo)
    finally:
        estudo.fechar()


if __name__ == "__main__":
    main(sys.argv[1:])
