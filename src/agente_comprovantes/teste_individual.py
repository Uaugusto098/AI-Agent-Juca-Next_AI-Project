"""Sandbox de Teste Individual: conversar com o agente com frases livres, sem tocar em nada oficial.

Cada sessão vive num DuckDB `:memory:` populado por `popular_sandbox` (dados 100% sintéticos) e
descartado ao fechar: nem `agente.duckdb` nem `sandbox.duckdb` são abertos. Resoluções do
financeiro e apelidos aprendidos existem só nessa sessão. Pelo mesmo motivo, o relógio é o do
sandbox (`AGORA_SANDBOX`), para que datas sem ano resolvam como nos cenários oficiais.

Disco só com intenção explícita:
- `salvar_artefatos=True` grava o pacote sanitizado em `saida/teste_individual/<id_sessao>/`
  (ignorado no Git);
- `exportar_yaml` grava um cenário no formato de `sandbox.py` exclusivamente em
  `cenarios/propostos/` (quarentena: a promoção para `cenarios/` é manual, após revisão).
"""

import json
import re
import shlex
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, NamedTuple, Self

import duckdb
import yaml

from agente_comprovantes.adaptadores.llm.provedor_api import Transporte
from agente_comprovantes.adaptadores.repositorio.duckdb import RepositorioDuckDB
from agente_comprovantes.agente.estado import EstadoPedido, EventoNo
from agente_comprovantes.agente.grafo import GrafoAgente
from agente_comprovantes.agente.sessao import GerenciadorSessoes, ItemEscalado, ResumoConversa
from agente_comprovantes.config import Configuracao
from agente_comprovantes.container import LLMMontado, montar_memoria_duckdb, montar_provedor_llm
from agente_comprovantes.dominio.modelos import MAX_LINHAS_RESPOSTA
from agente_comprovantes.resposta.mascaramento import (
    processador_mascaramento,
    sanitizar_identificador,
)
from agente_comprovantes.sandbox import (
    _SOLICITANTES,
    AGORA_SANDBOX,
    RESOLVIDO_POR_PADRAO,
    popular_sandbox,
)
from agente_comprovantes.tratamento.normalizacao import nome_normalizado, sem_acento

PASTA_SAIDA = Path("saida/teste_individual")
PASTA_PROPOSTOS = Path("cenarios/propostos")
NOME_PASTA_QUARENTENA = "propostos"

_PROTOCOLO = re.compile(r"PAG-\d{4}-\d{6}")
_DIGITOS_LONGOS = re.compile(r"\d{5,}")
_MAX_SLUG = 60

AcaoFinanceiro = Literal["enviar", "encerrar"]


class Perfil(NamedTuple):
    nome: str
    email: str
    area: str


def resolver_solicitante(chave: str) -> Perfil:
    """Solicitante do seed por e-mail ou por área (sem caixa nem acento)."""
    perfis = [Perfil(nome, email, area) for nome, email, area, _ in _SOLICITANTES]
    alvo = chave.strip()
    por_email = [p for p in perfis if p.email == alvo.lower()]
    if por_email:
        return por_email[0]
    por_area = [p for p in perfis if nome_normalizado(p.area) == nome_normalizado(alvo) != ""]
    if len(por_area) == 1:
        return por_area[0]
    opcoes = "; ".join(f"{p.area} ({p.email})" for p in perfis)
    raise ValueError(f"solicitante inválido {alvo!r}: use um e-mail ou uma área entre {opcoes}")


def _slug(nome: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", sem_acento(nome).lower()).strip("-")[:_MAX_SLUG].strip("-")
    if not slug:
        raise ValueError("nome de cenário inválido: use letras ou números")
    return slug


def _mascarar(dados: dict[str, Any]) -> dict[str, Any]:
    """Mesmo saneamento dos logs: sem código de barras nem mais de 4 dígitos seguidos."""
    return dict(processador_mascaramento(None, "", dados))


def _tem_vazamento(mensagens: Iterable[str]) -> bool:
    for texto in mensagens:
        if len([x for x in texto.splitlines() if x.strip()]) > MAX_LINHAS_RESPOSTA:
            return True
        if _DIGITOS_LONGOS.search(_PROTOCOLO.sub("", texto)):
            return True
    return False


@dataclass
class _Passo:
    """Um passo já no formato de `sandbox.py`, mais o que só serve para os artefatos."""

    entrada: dict[str, Any]
    esperado: dict[str, Any] = field(default_factory=dict)
    erro: str | None = None
    mensagem_erro: str = ""
    agente: list[str] = field(default_factory=list)
    eventos: list[dict[str, Any]] = field(default_factory=list)
    extraidos: dict[str, Any] = field(default_factory=dict)
    vazamento: bool = False

    def como_yaml(self) -> dict[str, Any]:
        if self.erro is not None:
            erro = {"esperar_erro": self.erro, "mensagem_contem": self.mensagem_erro}
            return {**self.entrada, **erro}
        return {**self.entrada, "esperado": self.esperado}


class SessaoIndividual:
    """Uma sessão de Teste Individual. Use como gerenciador de contexto (`with`)."""

    def __init__(
        self,
        *,
        solicitante: str = "Marketing",
        com_llm: bool = False,
        salvar_artefatos: bool = False,
        pasta_saida: Path = PASTA_SAIDA,
        pasta_propostos: Path = PASTA_PROPOSTOS,
        configuracao: Configuracao | None = None,
        transporte: Transporte | None = None,
        id_sessao: str | None = None,
    ) -> None:
        if pasta_propostos.name != NOME_PASTA_QUARENTENA:
            raise ValueError(
                f"a quarentena dos cenários exportados precisa se chamar `{NOME_PASTA_QUARENTENA}`"
            )
        self.solicitante = resolver_solicitante(solicitante)
        self.com_llm = com_llm
        self.id_sessao = id_sessao or f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        self._salvar = salvar_artefatos
        self._pasta_saida = pasta_saida
        self._pasta_propostos = pasta_propostos
        self._passos: list[_Passo] = []
        self._conversa: ResumoConversa | None = None
        self._estado_conversa: EstadoPedido | None = None
        self._estado_final: EstadoPedido | None = None
        self._eventos_turno: list[dict[str, Any]] = []
        self._llm: LLMMontado | None = None
        self._fechada = False

        # banco efêmero: nunca um arquivo, nunca `agente.duckdb` nem `sandbox.duckdb`
        self._con = duckdb.connect(":memory:")
        try:
            popular_sandbox(self._con)
            repositorio = RepositorioDuckDB(self._con)
            centros = {c.codigo: c for c in repositorio.listar_centros()}
            memoria = montar_memoria_duckdb(self._con)
            if com_llm:
                self._llm = montar_provedor_llm(
                    self._con, configuracao=configuracao, transporte=transporte
                )
            grafo = GrafoAgente(
                repositorio,
                centros=centros,
                fornecedores_conhecidos=repositorio.listar_fornecedores_conhecidos(),
                provedor_llm=self._llm.provedor if self._llm is not None else None,
                ao_evento=self._capturar,
                memoria=memoria,
            )
            self._ger = GerenciadorSessoes(
                self._con,
                grafo,
                repositorio,
                centros,
                agora=lambda: AGORA_SANDBOX,
                memoria=memoria,
            )
        except BaseException:
            self._con.close()
            raise

    # --- ciclo de vida ------------------------------------------------------

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        erro: BaseException | None,
        rastro: TracebackType | None,
    ) -> None:
        self.fechar()

    def fechar(self) -> None:
        """Grava os artefatos (só com a flag) e descarta o banco da sessão."""
        if self._fechada:
            return
        try:
            self.gravar_artefatos()
        finally:
            self._con.close()
            self._fechada = True

    @property
    def modo(self) -> str:
        return "com-llm" if self.com_llm else "sem-llm"

    @property
    def conversa(self) -> ResumoConversa | None:
        return self._conversa

    @property
    def total_passos(self) -> int:
        return len(self._passos)

    # --- captura do que o grafo fez -----------------------------------------

    def _capturar(self, estado: EstadoPedido, evento: EventoNo) -> None:
        self._eventos_turno.append(
            {
                "no": evento.no,
                "detalhe": evento.detalhe,
                # sem microssegundos: 5+ dígitos seguidos seriam mascarados nos artefatos
                "em": evento.timestamp.isoformat(timespec="seconds"),
            }
        )
        if estado.decisao is not None and evento is estado.eventos[-1]:
            self._estado_final = estado.model_copy(deep=True)

    def _extraidos(self, estado: EstadoPedido | None) -> dict[str, Any]:
        if estado is None:
            return {}
        campos = estado.campos
        achados = {
            "protocolo": campos.protocolo,
            "fornecedor": campos.fornecedor,
            "valor": campos.valor,
            "data": campos.data,
        }
        return {
            nome: {"valor": str(campo.valor), "origem": campo.origem}
            for nome, campo in achados.items()
            if campo is not None
        }

    # --- turnos do solicitante ----------------------------------------------

    def _executar(
        self,
        entrada: dict[str, Any],
        chamada: Callable[[], ResumoConversa],
    ) -> ResumoConversa:
        self._eventos_turno = []
        self._estado_final = None
        try:
            resumo = chamada()
        except (ValueError, LookupError) as erro:
            self._passos.append(
                _Passo(entrada, erro=type(erro).__name__, mensagem_erro=_sem_barras(str(erro)))
            )
            raise
        self._conversa = resumo
        self._passos.append(self._observar(entrada, resumo))
        return resumo

    def _observar(self, entrada: dict[str, Any], resumo: ResumoConversa) -> _Passo:
        estado = self._estado_final
        if estado is not None:
            self._estado_conversa = estado
        decisao = estado.decisao if estado is not None else None
        esperado: dict[str, Any] = {
            "acao": decisao.acao if decisao else (resumo.acao or ""),
            "regra": decisao.regra if decisao else (resumo.regra or ""),
            "uso_llm": estado.uso_llm if estado is not None else False,
        }
        if decisao is not None:
            esperado["protocolo"] = decisao.protocolo
            esperado["arquivo"] = decisao.arquivo
        if resumo.opcoes:
            esperado["opcoes"] = len(resumo.opcoes)
        if resumo.id_escalonamento:
            item = self._ger.obter_escalado(resumo.id_escalonamento)
            if item is not None:
                esperado["pode_enviar"] = item.pode_enviar
        agente = [m.texto for m in resumo.mensagens if m.papel == "agente"]
        return _Passo(
            entrada,
            esperado=esperado,
            agente=agente,
            eventos=list(self._eventos_turno),
            extraidos=self._extraidos(estado),
            vazamento=_tem_vazamento(agente),
        )

    def enviar(self, texto: str) -> ResumoConversa:
        """Pedido novo, ou a resposta à pergunta do agente se a conversa está `aguardando`."""
        if not texto.strip():
            raise ValueError("texto vazio")
        atual = self._conversa
        if atual is not None and atual.status == "aguardando":
            entrada = {"acao": "responder", "texto": _sem_barras(texto)}
            return self._executar(
                entrada, lambda: self._ger.responder_mensagem(atual.id_conversa, texto)
            )
        self._estado_conversa = None
        entrada = {
            "acao": "iniciar",
            "solicitante": self.solicitante.email,
            "texto": _sem_barras(texto),
        }
        return self._executar(
            entrada, lambda: self._ger.iniciar_conversa(self.solicitante.email, texto)
        )

    def escolher(self, indice: int) -> ResumoConversa:
        atual = self._conversa
        if atual is None:
            raise ValueError("nenhuma conversa em andamento")
        entrada = {"acao": "escolher", "indice": indice}
        return self._executar(entrada, lambda: self._ger.escolher_opcao(atual.id_conversa, indice))

    def nova_conversa(self) -> None:
        """Descarta a conversa atual (o escalado, se houver, continua aberto na fila)."""
        self._conversa = None
        self._estado_conversa = None

    # --- financeiro simulado ------------------------------------------------

    def listar_escalados(self) -> list[ItemEscalado]:
        return self._ger.listar_escalados("aberto")

    def resolver(
        self,
        acao: AcaoFinanceiro,
        *,
        protocolo: str | None = None,
        justificativa: str = "",
        resolvido_por: str = RESOLVIDO_POR_PADRAO,
        alias: str | None = None,
    ) -> ItemEscalado:
        """Resolve o escalado da conversa atual pelo mesmo caminho (e travas) do backend."""
        atual = self._conversa
        if atual is None or atual.id_escalonamento is None:
            raise ValueError("a conversa atual não tem escalado para resolver")
        entrada: dict[str, Any] = {"acao": "resolver_escalado", "acao_financeiro": acao}
        if protocolo:
            entrada["protocolo"] = protocolo
        if justificativa:
            entrada["justificativa"] = _sem_barras(justificativa)
        entrada["resolvido_por"] = resolvido_por
        if alias and alias.strip():
            entrada["alias_aprendido"] = alias.strip()
        try:
            item = self._ger.resolver_escalado(
                atual.id_escalonamento,
                acao_financeiro=acao,
                protocolo=protocolo,
                justificativa=justificativa,
                resolvido_por=resolvido_por,
                alias_aprendido=alias,
            )
        except (ValueError, LookupError) as erro:
            self._passos.append(
                _Passo(entrada, erro=type(erro).__name__, mensagem_erro=_sem_barras(str(erro)))
            )
            raise
        resumo = self._ger.obter_conversa(item.id_conversa)
        if resumo is None:
            raise LookupError("conversa sumiu após resolver o escalado")
        self._conversa = resumo
        esperado: dict[str, Any] = {
            "acao": resumo.acao or "",
            "regra": item.regra,
            "uso_llm": self._estado_conversa.uso_llm if self._estado_conversa else False,
            "protocolo": item.protocolo or "",
            "pode_enviar": item.pode_enviar,
        }
        if acao == "encerrar":
            esperado["arquivo"] = ""
        if acao == "enviar" and alias and alias.strip():
            esperado["aliases_contem"] = [alias.strip()]
        agente = [m.texto for m in resumo.mensagens if m.papel == "agente"]
        self._passos.append(
            _Passo(
                entrada,
                esperado=esperado,
                agente=agente,
                eventos=[
                    {
                        "no": "resolucao_simulada",
                        "detalhe": f"{acao} por {resolvido_por}",
                        "em": AGORA_SANDBOX.isoformat(),
                    }
                ],
                vazamento=_tem_vazamento(agente),
            )
        )
        return item

    # --- saídas em disco (só sob intenção explícita) -------------------------

    def gravar_artefatos(self) -> Path | None:
        """Pacote sanitizado da sessão. `None` (e nada em disco) sem `salvar_artefatos`."""
        if not self._salvar:
            return None
        pasta = self._pasta_saida / self.id_sessao
        pasta.mkdir(parents=True, exist_ok=True)
        contadores = self._llm.contadores() if self._llm is not None else None
        parametros = {
            "id_sessao": self.id_sessao,
            "modo": self.modo,
            "area": self.solicitante.area,
            "solicitante": self.solicitante.email,
            "relogio_sandbox": AGORA_SANDBOX.isoformat(),
            "banco": ":memory: (descartado ao encerrar)",
            "passos": len(self._passos),
            "consumo_llm": contadores,
        }
        conversa = {
            "passos": [
                {
                    "n": n,
                    "entrada": p.entrada,
                    "esperado": p.esperado,
                    "erro": p.erro,
                    "mensagem_erro": p.mensagem_erro,
                    "mensagens_agente": p.agente,
                    "parametros_extraidos": p.extraidos,
                    "mascaramento": "violado" if p.vazamento else "ok",
                }
                for n, p in enumerate(self._passos, start=1)
            ],
            "historico_ultima_conversa": [
                {"papel": m.papel, "texto": m.texto}
                for m in (self._conversa.mensagens if self._conversa else [])
            ],
        }
        eventos = {
            "eventos": [
                {"passo": n, **e} for n, p in enumerate(self._passos, start=1) for e in p.eventos
            ]
        }
        for nome, dados in (
            ("parametros.json", parametros),
            ("conversa.json", conversa),
            ("eventos.json", eventos),
        ):
            texto = json.dumps(_mascarar(dados), ensure_ascii=False, indent=2, default=str)
            (pasta / nome).write_text(texto, encoding="utf-8")
        return pasta

    def exportar_yaml(self, nome: str) -> Path:
        """Cenário proposto, no formato de `sandbox.py`, só em `cenarios/propostos/`."""
        if not self._passos:
            raise ValueError("a sessão ainda não tem passos para exportar")
        slug = _slug(nome)
        raiz = self._pasta_propostos.resolve()
        destino = (self._pasta_propostos / f"{slug}.yaml").resolve()
        if destino.parent != raiz:
            raise ValueError("destino fora da quarentena de cenários propostos")
        if destino.exists():
            raise ValueError(f"já existe um cenário proposto com esse nome: {destino.name}")
        descricao = (
            f"Proposto a partir do Teste Individual {self.id_sessao} (modo {self.modo}). "
            "Em quarentena: revise o `esperado`, acrescente `contem`/`nao_contem` e só então "
            "mova para `cenarios/`. O texto digitado vai como foi escrito (só código de barras "
            "é removido): confira que não há dado real."
        )
        if self.com_llm:
            descricao += (
                " Gravado com LLM: passos com `uso_llm: true` não reproduzem no Teste Técnico."
            )
        cenario = {
            "nome": f"Proposto: {_sem_barras(nome.strip())}",
            "descricao": descricao,
            "passos": [p.como_yaml() for p in self._passos],
        }
        raiz.mkdir(parents=True, exist_ok=True)
        destino.write_text(
            yaml.safe_dump(cenario, allow_unicode=True, sort_keys=False, width=100),
            encoding="utf-8",
        )
        return destino


def _sem_barras(texto: str) -> str:
    """Só remove código de barras: valores e datas digitados precisam ficar para o replay."""
    return sanitizar_identificador(texto)


# --- REPL ---------------------------------------------------------------------

AJUDA = (
    "texto livre            envia o pedido (ou responde à pergunta do agente)\n"
    "/escolher N            escolhe a opção N de uma ambiguidade\n"
    "/fila                  lista os escalados abertos (visão do financeiro)\n"
    "/resolver encerrar [--por QUEM] [--just TEXTO]\n"
    "/resolver enviar PROTOCOLO [--alias APELIDO] [--por QUEM] [--just TEXTO]\n"
    "/nova                  começa uma conversa nova\n"
    "/exportar NOME         grava o cenário em cenarios/propostos/ (quarentena)\n"
    "/salvar                grava o pacote de artefatos (só com --salvar-artefatos)\n"
    "/ajuda   /sair"
)


def _brl(valor: object) -> str:
    texto = f"{float(str(valor)):,.2f}"
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _mostrar_turno(resumo: ResumoConversa, saida: Callable[[str], None]) -> None:
    saida(f"[{resumo.status}] ação={resumo.acao or '-'} regra={resumo.regra or '-'}")
    agente = [m.texto for m in resumo.mensagens if m.papel == "agente"]
    if agente:
        for linha in agente[-1].splitlines():
            saida(f"  agente: {linha}")
    if resumo.status == "aguardando":
        for opcao in resumo.opcoes:
            saida(f"  [{opcao.indice}] {opcao.data:%d/%m/%Y} · {_brl(opcao.valor)}")
    if resumo.id_escalonamento and resumo.status == "escalada":
        saida("  (escalado: veja /fila e use /resolver)")


def _argumentos_resolver(args: list[str]) -> tuple[AcaoFinanceiro, dict[str, str]]:
    uso = "uso: /resolver encerrar|enviar [PROTOCOLO] [--alias X] [--por Y] [--just TEXTO]"
    if not args or args[0] not in ("enviar", "encerrar"):
        raise ValueError(uso)
    acao: AcaoFinanceiro = "enviar" if args[0] == "enviar" else "encerrar"
    opcoes = {"--alias": "alias", "--por": "resolvido_por", "--just": "justificativa"}
    kw: dict[str, str] = {}
    resto, i = args[1:], 0
    while i < len(resto):
        token = resto[i]
        if token in opcoes:
            if i + 1 >= len(resto):
                raise ValueError(f"{token} exige um valor")
            kw[opcoes[token]] = resto[i + 1]
            i += 2
        elif "protocolo" not in kw and not token.startswith("--"):
            kw["protocolo"] = token
            i += 1
        else:
            raise ValueError(f"argumento inesperado: {token}")
    return acao, kw


def _comando(sessao: SessaoIndividual, linha: str, saida: Callable[[str], None]) -> None:
    partes = shlex.split(linha)
    comando, args = partes[0].lower(), partes[1:]
    if comando == "/escolher":
        try:
            indice = int(args[0])
        except (IndexError, ValueError):
            raise ValueError("uso: /escolher N (número da opção)") from None
        _mostrar_turno(sessao.escolher(indice), saida)
    elif comando == "/fila":
        itens = sessao.listar_escalados()
        for item in itens:
            saida(
                f"  {item.id_pedido} · {item.area or '-'} · {item.regra} · "
                f"pode_enviar={item.pode_enviar}"
            )
        if not itens:
            saida("  (nenhum escalado aberto)")
    elif comando == "/resolver":
        acao, kw = _argumentos_resolver(args)
        item = sessao.resolver(acao, **kw)
        saida(f"escalado {item.status}: {item.acao_financeiro} por {item.resolvido_por}")
        if sessao.conversa is not None:
            _mostrar_turno(sessao.conversa, saida)
    elif comando == "/nova":
        sessao.nova_conversa()
        saida("conversa nova.")
    elif comando == "/exportar":
        saida(f"cenário proposto gravado em {sessao.exportar_yaml(' '.join(args))}")
    elif comando == "/salvar":
        pasta = sessao.gravar_artefatos()
        saida(f"artefatos em {pasta}" if pasta else "artefatos desligados (--salvar-artefatos)")
    elif comando == "/ajuda":
        saida(AJUDA)
    else:
        raise ValueError(f"comando desconhecido: {comando} (veja /ajuda)")


def executar_repl(
    sessao: SessaoIndividual, linhas: Iterable[str], saida: Callable[[str], None]
) -> None:
    """Consome as linhas até `/sair`. Erros de regra viram mensagem, não derrubam a sessão."""
    saida(
        f"Teste Individual {sessao.id_sessao} | {sessao.solicitante.nome} "
        f"({sessao.solicitante.area}) | modo {sessao.modo} | banco :memory: (descartado ao sair)"
    )
    saida("Digite um pedido ou /ajuda. /sair encerra.")
    for bruta in linhas:
        linha = bruta.strip()
        if not linha:
            continue
        if linha.lower() in ("/sair", "/q"):
            break
        try:
            if linha.startswith("/"):
                _comando(sessao, linha, saida)
            else:
                _mostrar_turno(sessao.enviar(linha), saida)
        except (ValueError, LookupError) as erro:
            saida(f"erro: {erro}")
