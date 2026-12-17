"""Conversa em sessão: guarda o `EstadoPedido` quando o agente pergunta e retoma dele.

A API (Fase 9B) só chama este gerenciador. Aqui não há regra de negócio nova: identidade,
permissão, ambiguidade e resposta continuam nos nós do grafo e em `dominio/politica.py`.
Destinatário fixo: toda resposta é anexada à conversa do solicitante original.
"""

import json
import re
import threading
import unicodedata
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable

import duckdb
from pydantic import BaseModel, Field

from agente_comprovantes.agente.copiloto import analisar_escalonamento
from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.grafo import GrafoAgente
from agente_comprovantes.aprendizado.aliases import AliasAprendido, MemoriaCasosDuckDB
from agente_comprovantes.dominio.modelos import (
    MAX_LINHAS_RESPOSTA,
    Acao,
    CentroCusto,
    Decisao,
    Pagamento,
    Pedido,
)
from agente_comprovantes.dominio.modelos import Canal as CanalPedido
from agente_comprovantes.dominio.politica import (
    REGRA_1,
    REGRA_2,
    REGRA_ENVIO,
    REGRA_SOLICITANTE,
    mascarar_conta,
    pagamentos_distintos,
    tem_permissao,
)
from agente_comprovantes.dominio.portas import MemoriaCasos, RepositorioComprovantes
from agente_comprovantes.resposta.mascaramento import sanitizar_texto_log
from agente_comprovantes.resposta.templates import gerar_resposta_enviar

StatusConversa = Literal["aguardando", "escalada", "concluida"]
_STATUS_POR_ACAO: dict[Acao, StatusConversa] = {
    "pedir_informacao": "aguardando",
    "escalar": "escalada",
    "enviar": "concluida",
}
REGRAS_SEM_ENVIO = frozenset({REGRA_1, REGRA_2, REGRA_SOLICITANTE})
MAX_OPCOES_CLICAVEIS = 5
REGRA_CORTESIA = "cortesia"
_RESPOSTA_CORTESIA = "Por nada! Se precisar de outro comprovante, é só chamar."

# Cortesia por lista fechada: uma palavra fora daqui ("comprovante", "preciso", "não"...) manda o
# texto ao grafo. Só entra aqui quem agradece, confirma que resolveu ou se despede.
_NUCLEO_CORTESIA = frozenset(
    {
        "obrigado", "obrigada", "obrigadao", "obg", "brigado", "brigada", "valeu", "vlw",
        "agradeco", "agradecido", "agradecida", "grato", "grata", "resolvido", "resolvida",
        "tchau","super",
    "bastante",
    "realmente",
    "sinceramente",
    "novamente",
    "sempre",
    "mais",
    "breve",
    "amanha",
    "depois",
    "aqui",
    "ai",
    "blz",
    "top",
    "joia",
    "massa",
    "legal",
    "excelente",
    "maravilha",
    "maravilhoso",
    "maravilhosa",
    "sensacional",
    "otima",
    "perfeita",
    "certinho",
    "tranquilo",
    "tranquila",
    "suave",
    "combinado",
    "entendido",
    "ciente",
    "recebido",
    "recebida",
    "ajudou",
    "salvou",
    "funcionou",
    "deu",
    "recebi",
    "entendi",
    "consegui",
    "ficou",
    "ta",
    "estou",
    "estamos",
    "tenha",
    "tenham",
    "fique",
    "fiquem",
    "agilidade",
    "rapidez",
    "presteza",
    "gentileza",
    "prontidao",
    "forca",
    "apoio",
    "suporte",
    "auxilio",
    "colaboracao",
    "parceria",
    "clareza",
    "explicacao",
    "orientacao",
    "informacao",
    "dica",
    "favor",
    "disposicao",
    "vez",
    "bom",
    "boa",
    "dia",
    "tarde",
    "noite",
    "semana",
    "trabalho",
    "descanso",
    "fim",
    "pessoal",
    "galera",
    "financeiro",
    "agente",
    "juca",
    "vc",
    "vcs",
    "voce",
    "voces",
    "pra",
    "para",
    "com",
    "em",
    "no",
    "na",
    "nos",
    "nas",
    "ao",
    "aos",
    "das",
    "dos",
    "um",
    "uma",
    "esse",
    "essa",
    "meu",
    "minha",
    "sim",
    "claro"
    }
)  # fmt: skip
_APOIO_CORTESIA = frozenset(
    {
        "muito", "muita", "demais", "mesmo", "pela", "pelo", "pelas", "pelos", "a", "o", "as",
        "os", "de", "da", "do", "e", "por", "isso", "resposta", "ajuda", "atencao", "retorno",
        "atendimento", "rapido", "rapida", "ok", "okay", "certo", "tudo", "bem", "beleza", "show",
        "perfeito", "otimo", "ate", "logo", "viu", "gente", "time", "equipe", "ja", "foi", "esta",
        "problema", "obgd",
    "obgdo",
    "obgda",
    "brigadao",
    "obrigadissimo",
    "obrigadissima",
    "agradecemos",
    "gratidao",
    "tmj",
    "thanks",
    "tks",
    "thx",
    "flw",
    "falou",
    "abraco",
    "abracos",
    "abs",
    "tchauzinho",
    "adeus",
    "fechou",
    "resolvidos",
    "concluido",
    "concluida",
    "finalizado",
    "finalizada",
    "encerrado",
    "encerrada"
    }
)  # fmt: skip
_MAX_PALAVRAS_CORTESIA = 8
_PROTOCOLO = re.compile(r"PAG-\d{4}-\d{6}")
_VALOR_BRL = re.compile(r"R\$\s*\d[\d.,]*")
_OMITIDO = "[informação omitida]"

_CRIAR_CONVERSAS = """
CREATE TABLE IF NOT EXISTS conversas (
    id_conversa VARCHAR PRIMARY KEY,
    id_pedido VARCHAR NOT NULL,
    solicitante_id VARCHAR,
    canal VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    acao VARCHAR,
    regra VARCHAR,
    resposta VARCHAR,
    estado_json VARCHAR NOT NULL,
    mensagens_json VARCHAR NOT NULL,
    criado_em TIMESTAMP NOT NULL,
    atualizado_em TIMESTAMP NOT NULL
)
"""
_CRIAR_ESCALONAMENTOS = """
CREATE TABLE IF NOT EXISTS escalonamentos (
    id_escalonamento VARCHAR PRIMARY KEY,
    id_conversa VARCHAR NOT NULL,
    id_pedido VARCHAR NOT NULL,
    solicitante_id VARCHAR,
    regra VARCHAR NOT NULL,
    motivo VARCHAR NOT NULL,
    rastro VARCHAR NOT NULL,
    pode_enviar BOOLEAN NOT NULL,
    status VARCHAR NOT NULL,
    acao_financeiro VARCHAR,
    protocolo VARCHAR,
    justificativa VARCHAR,
    resolvido_por VARCHAR,
    criado_em TIMESTAMP NOT NULL,
    resolvido_em TIMESTAMP
)
"""

_RESPOSTA_ENCERRADO = (
    "Olá! O time financeiro analisou o seu pedido e não poderá enviar o comprovante.",
    "Se precisar, faça um novo pedido com mais detalhes ou procure o financeiro.",
)


# --- contratos ---------------------------------------------------------------


class MensagemConversa(BaseModel):
    papel: Literal["usuario", "agente"]
    texto: str
    em: datetime


class OpcaoAmbiguidade(BaseModel):
    """Só o que o solicitante precisa para escolher: nunca protocolo nem conta."""

    indice: int
    data: date
    valor: Decimal


class ResumoConversa(BaseModel):
    id_conversa: str
    id_pedido: str
    solicitante_id: str | None
    canal: CanalPedido
    status: StatusConversa
    acao: Acao | None
    regra: str | None
    resposta: str
    opcoes: list[OpcaoAmbiguidade] = Field(default_factory=list)
    mensagens: list[MensagemConversa] = Field(default_factory=list)
    id_escalonamento: str | None = None
    criado_em: datetime
    atualizado_em: datetime


class ItemEscalado(BaseModel):
    id_escalonamento: str
    id_conversa: str
    id_pedido: str
    solicitante_id: str | None
    area: str | None
    texto_pedido: str
    regra: str
    motivo: str
    rastro: str
    pode_enviar: bool
    status: Literal["aberto", "resolvido"]
    criado_em: datetime
    resolvido_em: datetime | None = None
    resolvido_por: str | None = None
    acao_financeiro: Literal["enviar", "encerrar"] | None = None
    protocolo: str | None = None
    justificativa: str | None = None
    resumo_copiloto: str = ""
    rascunho_copiloto: str = ""
    acao_sugerida: Literal["encerrar_sem_envio", "localizar_e_enviar"] = "encerrar_sem_envio"


class PagamentoPainel(BaseModel):
    """Linha da consulta do financeiro: conta sempre mascarada e nunca código de barras."""

    protocolo: str
    data: date
    valor: Decimal
    fornecedor: str
    centro_custo: str
    area_dona: str | None
    restrito: bool
    forma: str | None
    conta_mascarada: str | None
    arquivo: str


@runtime_checkable
class RepositorioPesquisavel(Protocol):
    """Capacidade opcional do adaptador DuckDB; repositórios em memória não a têm."""

    def pesquisar_pagamentos_painel(
        self, termo: str = "", *, limite: int = 50
    ) -> list[dict[str, Any]]: ...


def _opcoes_ordenadas(estado: EstadoPedido) -> list[Pagamento]:
    """Mesma ordem do template (data, valor), limitada a 5; o índice de `escolher_opcao` é estável.

    É a única fonte da lista exposta ao solicitante e do mapeamento do índice escolhido.
    """
    ordenadas = sorted(estado.opcoes_ambiguas, key=lambda p: (p.data, p.valor, p.protocolo))
    return ordenadas[:MAX_OPCOES_CLICAVEIS]


def _sanear_mensagem(
    texto: str | None, *, pode_enviar: bool, protocolo_autorizado: str | None
) -> str | None:
    """Sanitiza a mensagem editada pelo financeiro. `None` = usar o texto padrão.

    Só um protocolo autorizado pela política sobrevive; sem permissão (Regra 1/2/solicitante
    desconhecido) nem protocolo nem valor monetário saem, para não confirmar que o pagamento existe.
    """
    if texto is None or not texto.strip():
        return None
    limpo = sanitizar_texto_log(texto.strip())
    limpo = _PROTOCOLO.sub(
        lambda m: (
            m.group(0)
            if pode_enviar and protocolo_autorizado and m.group(0) == protocolo_autorizado
            else _OMITIDO
        ),
        limpo,
    )
    if not pode_enviar:
        limpo = _VALOR_BRL.sub(_OMITIDO, limpo)
    if len([linha for linha in limpo.splitlines() if linha.strip()]) > MAX_LINHAS_RESPOSTA:
        raise ValueError(f"mensagem ao solicitante excede {MAX_LINHAS_RESPOSTA} linhas")
    return limpo


def eh_cortesia(texto: str) -> bool:
    """Mensagem curta só de agradecimento/encerramento: sem dígito e só com palavras da lista.

    Dígito algum (protocolo, valor, data) e nenhuma palavra fora do vocabulário (indício de
    pedido de comprovante) — na dúvida, devolve `False` e o pedido segue para o grafo.
    """
    if any(c.isdigit() for c in texto):
        return False
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", texto.lower()) if not unicodedata.combining(c)
    )
    palavras = re.sub(r"[^a-z]+", " ", sem_acento).split()
    if not 1 <= len(palavras) <= _MAX_PALAVRAS_CORTESIA:
        return False
    if not all(p in _NUCLEO_CORTESIA or p in _APOIO_CORTESIA for p in palavras):
        return False
    return any(p in _NUCLEO_CORTESIA for p in palavras)


def _resposta_final(estado: EstadoPedido) -> str:
    return estado.decisao.resposta_rascunho if estado.decisao else ""


class GerenciadorSessoes:
    """Uma única conexão DuckDB; todas as operações são serializadas por um lock."""

    def __init__(
        self,
        conexao: duckdb.DuckDBPyConnection,
        grafo: GrafoAgente,
        repositorio: RepositorioComprovantes,
        centros: Mapping[str, CentroCusto],
        *,
        agora: Callable[[], datetime] = datetime.now,
        memoria: MemoriaCasos | None = None,
    ) -> None:
        self._con = conexao
        self._grafo = grafo
        self._repo = repositorio
        self._centros = centros
        self._memoria = memoria
        self._agora = agora
        self._lock = threading.RLock()
        self._con.execute(_CRIAR_CONVERSAS)
        self._con.execute(_CRIAR_ESCALONAMENTOS)

    # --- infraestrutura -----------------------------------------------------

    @contextmanager
    def _transacao(self) -> Iterator[None]:
        with self._lock:
            self._con.begin()
            try:
                yield
            except BaseException:
                self._con.rollback()
                raise
            self._con.commit()

    def _carregar(self, id_conversa: str) -> tuple[EstadoPedido, dict[str, object]]:
        linha = self._con.execute(
            "SELECT estado_json, mensagens_json, status, canal, criado_em "
            "FROM conversas WHERE id_conversa = ?",
            [id_conversa],
        ).fetchone()
        if linha is None:
            raise LookupError(f"conversa não encontrada: {id_conversa}")
        estado = EstadoPedido.model_validate_json(linha[0])
        extra: dict[str, object] = {
            "mensagens": [MensagemConversa(**m) for m in json.loads(linha[1])],
            "status": linha[2],
            "canal": linha[3],
            "criado_em": linha[4],
        }
        return estado, extra

    @staticmethod
    def _serializar_mensagens(mensagens: list[MensagemConversa]) -> str:
        return json.dumps([m.model_dump(mode="json") for m in mensagens])

    def _novo_escalonamento(self, id_conversa: str, estado: EstadoPedido) -> str:
        decisao = estado.decisao
        assert decisao is not None
        id_esc = f"ESC-{uuid.uuid4().hex[:12]}"
        self._con.execute(
            "INSERT INTO escalonamentos (id_escalonamento, id_conversa, id_pedido, "
            "solicitante_id, regra, motivo, rastro, pode_enviar, status, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'aberto', ?)",
            [
                id_esc,
                id_conversa,
                estado.pedido.id_pedido,
                estado.pedido.solicitante_id,
                decisao.regra,
                decisao.motivo,
                " -> ".join(e.no for e in estado.eventos),
                decisao.regra not in REGRAS_SEM_ENVIO,
                self._agora(),
            ],
        )
        return id_esc

    def _gravar_resultado(
        self,
        id_conversa: str,
        estado: EstadoPedido,
        mensagens: list[MensagemConversa],
    ) -> None:
        """Atualiza `conversas` conforme a decisão e abre escalonamento se virou `escalar`."""
        decisao = estado.decisao
        assert decisao is not None
        status: StatusConversa = _STATUS_POR_ACAO[decisao.acao]
        agora = self._agora()
        mensagens.append(
            MensagemConversa(papel="agente", texto=decisao.resposta_rascunho, em=agora)
        )
        self._con.execute(
            "UPDATE conversas SET status = ?, acao = ?, regra = ?, resposta = ?, "
            "estado_json = ?, mensagens_json = ?, atualizado_em = ? WHERE id_conversa = ?",
            [
                status,
                decisao.acao,
                decisao.regra,
                decisao.resposta_rascunho,
                estado.model_dump_json(),
                self._serializar_mensagens(mensagens),
                agora,
                id_conversa,
            ],
        )
        if decisao.acao == "escalar":
            self._novo_escalonamento(id_conversa, estado)

    def _gravar_cortesia(
        self, id_conversa: str, pedido: Pedido, mensagens: list[MensagemConversa]
    ) -> None:
        """Conversa concluída por cortesia: `acao` nula, regra `cortesia`, sem escalonamento."""
        agora = self._agora()
        mensagens.append(MensagemConversa(papel="agente", texto=_RESPOSTA_CORTESIA, em=agora))
        self._con.execute(
            "INSERT INTO conversas (id_conversa, id_pedido, solicitante_id, canal, status, acao, "
            "regra, resposta, estado_json, mensagens_json, criado_em, atualizado_em) "
            "VALUES (?, ?, ?, ?, 'concluida', NULL, ?, ?, ?, ?, ?, ?)",
            [
                id_conversa,
                pedido.id_pedido,
                pedido.solicitante_id,
                pedido.canal,
                REGRA_CORTESIA,
                _RESPOSTA_CORTESIA,
                EstadoPedido(pedido=pedido).model_dump_json(),
                self._serializar_mensagens(mensagens),
                agora,
                agora,
            ],
        )

    # --- conversa -----------------------------------------------------------

    def iniciar_conversa(
        self, solicitante_id: str, texto: str, *, canal: CanalPedido = "slack"
    ) -> ResumoConversa:
        with self._transacao():
            agora = self._agora()
            id_conversa = f"CONV-{uuid.uuid4().hex[:12]}"
            pedido = Pedido(
                id_pedido=f"PED-{uuid.uuid4().hex[:12]}",
                canal=canal,
                solicitante_id=solicitante_id,
                texto=texto,
                data_envio=agora,
            )
            mensagens = [MensagemConversa(papel="usuario", texto=texto, em=agora)]
            if eh_cortesia(texto):
                # sem grafo (logo sem LLM), sem decisão e sem escalonamento
                self._gravar_cortesia(id_conversa, pedido, mensagens)
            else:
                estado = self._grafo.executar(pedido)
                self._con.execute(
                    "INSERT INTO conversas (id_conversa, id_pedido, solicitante_id, canal, "
                    "status, estado_json, mensagens_json, criado_em, atualizado_em) "
                    "VALUES (?, ?, ?, ?, 'aguardando', ?, ?, ?, ?)",
                    [
                        id_conversa,
                        pedido.id_pedido,
                        solicitante_id,
                        canal,
                        estado.model_dump_json(),
                        self._serializar_mensagens(mensagens),
                        agora,
                        agora,
                    ],
                )
                self._gravar_resultado(id_conversa, estado, mensagens)
        resumo = self.obter_conversa(id_conversa)
        assert resumo is not None
        return resumo

    def obter_conversa(self, id_conversa: str) -> ResumoConversa | None:
        with self._lock:
            linha = self._con.execute(
                "SELECT id_pedido, solicitante_id, canal, status, acao, regra, resposta, "
                "estado_json, mensagens_json, criado_em, atualizado_em "
                "FROM conversas WHERE id_conversa = ?",
                [id_conversa],
            ).fetchone()
            if linha is None:
                return None
            esc = self._con.execute(
                "SELECT id_escalonamento FROM escalonamentos WHERE id_conversa = ? "
                "ORDER BY criado_em DESC LIMIT 1",
                [id_conversa],
            ).fetchone()
        estado = EstadoPedido.model_validate_json(linha[7])
        opcoes = (
            [
                OpcaoAmbiguidade(indice=i, data=p.data, valor=p.valor)
                for i, p in enumerate(_opcoes_ordenadas(estado))
            ]
            if linha[3] == "aguardando"
            else []
        )
        return ResumoConversa(
            id_conversa=id_conversa,
            id_pedido=linha[0],
            solicitante_id=linha[1],
            canal=linha[2],
            status=linha[3],
            acao=linha[4],
            regra=linha[5],
            resposta=linha[6] or "",
            opcoes=opcoes,
            mensagens=[MensagemConversa(**m) for m in json.loads(linha[8])],
            id_escalonamento=esc[0] if esc else None,
            criado_em=linha[9],
            atualizado_em=linha[10],
        )

    def _carregar_aguardando(
        self, id_conversa: str, solicitante_id: str | None
    ) -> tuple[EstadoPedido, list[MensagemConversa]]:
        estado, extra = self._carregar(id_conversa)
        if extra["status"] != "aguardando":
            raise ValueError(
                f"conversa {id_conversa} não está aguardando (status {extra['status']})"
            )
        if solicitante_id is not None and solicitante_id != estado.pedido.solicitante_id:
            raise ValueError("solicitante diferente do original da conversa")
        mensagens = extra["mensagens"]
        assert isinstance(mensagens, list)
        return estado, mensagens

    @staticmethod
    def _limpar_para_retomada(estado: EstadoPedido) -> None:
        estado.decisao = None
        estado.candidatos = []
        estado.candidatos_permitidos = []
        estado.opcoes_ambiguas = []
        estado.regra_bloqueio = None

    def responder_mensagem(
        self, id_conversa: str, texto_usuario: str, *, solicitante_id: str | None = None
    ) -> ResumoConversa:
        with self._transacao():
            estado, mensagens = self._carregar_aguardando(id_conversa, solicitante_id)
            mensagens.append(
                MensagemConversa(papel="usuario", texto=texto_usuario, em=self._agora())
            )
            self._limpar_para_retomada(estado)
            estado = self._grafo.extrair_campos_mensagem(estado, texto_usuario)
            if estado.decisao is None:
                estado = self._grafo.executar_a_partir_de(estado, "verificar_info")
            self._gravar_resultado(id_conversa, estado, mensagens)
        resumo = self.obter_conversa(id_conversa)
        assert resumo is not None
        return resumo

    def escolher_opcao(
        self, id_conversa: str, indice: int, *, solicitante_id: str | None = None
    ) -> ResumoConversa:
        with self._transacao():
            estado, mensagens = self._carregar_aguardando(id_conversa, solicitante_id)
            opcoes = _opcoes_ordenadas(estado)
            if not opcoes:
                raise ValueError("conversa sem opções de ambiguidade")
            if not 0 <= indice < len(opcoes):
                raise ValueError(f"índice de opção inválido: {indice}")
            escolhida = opcoes[indice]
            if estado.solicitante is None:
                raise ValueError("conversa sem solicitante identificado")
            permitido, _ = tem_permissao(estado.solicitante, escolhida, self._centros)
            if not permitido:
                raise ValueError("opção não permitida pela política")
            self._limpar_para_retomada(estado)
            estado.candidatos_permitidos = [escolhida]
            estado = self._grafo.executar_a_partir_de(estado, "responder")
            self._gravar_resultado(id_conversa, estado, mensagens)
        resumo = self.obter_conversa(id_conversa)
        assert resumo is not None
        return resumo

    # --- escalados ----------------------------------------------------------

    _COLUNAS_ESC = (
        "e.id_escalonamento, e.id_conversa, e.id_pedido, e.solicitante_id, e.regra, e.motivo, "
        "e.rastro, e.pode_enviar, e.status, e.criado_em, e.resolvido_em, e.resolvido_por, "
        "e.acao_financeiro, e.protocolo, e.justificativa, c.estado_json"
    )

    def _item(self, linha: tuple[object, ...]) -> ItemEscalado:
        estado = EstadoPedido.model_validate_json(str(linha[15]))
        pode_enviar = bool(linha[7])
        # Copiloto é função pura do estado salvo: calculado na leitura, sem coluna nem migração.
        analise = analisar_escalonamento(estado, pode_enviar=pode_enviar, centros=self._centros)
        return ItemEscalado(
            resumo_copiloto=analise.resumo,
            rascunho_copiloto=analise.rascunho_resposta,
            acao_sugerida=analise.acao_sugerida,
            id_escalonamento=str(linha[0]),
            id_conversa=str(linha[1]),
            id_pedido=str(linha[2]),
            solicitante_id=None if linha[3] is None else str(linha[3]),
            area=estado.solicitante.area if estado.solicitante else None,
            texto_pedido=estado.pedido.texto,
            regra=str(linha[4]),
            motivo=str(linha[5]),
            rastro=str(linha[6]),
            pode_enviar=pode_enviar,
            status=linha[8],  # type: ignore[arg-type]
            criado_em=linha[9],  # type: ignore[arg-type]
            resolvido_em=linha[10],  # type: ignore[arg-type]
            resolvido_por=linha[11],  # type: ignore[arg-type]
            acao_financeiro=linha[12],  # type: ignore[arg-type]
            protocolo=linha[13],  # type: ignore[arg-type]
            justificativa=linha[14],  # type: ignore[arg-type]
        )

    def listar_escalados(self, status: str | None = "aberto") -> list[ItemEscalado]:
        sql = (
            f"SELECT {self._COLUNAS_ESC} FROM escalonamentos e JOIN conversas c USING (id_conversa)"
        )
        parametros: list[str] = []
        if status is not None:
            sql += " WHERE e.status = ?"
            parametros.append(status)
        with self._lock:
            linhas = self._con.execute(
                sql + " ORDER BY e.criado_em, e.id_escalonamento", parametros
            )
            return [self._item(linha) for linha in linhas.fetchall()]

    def obter_escalado(self, id_escalonamento: str) -> ItemEscalado | None:
        with self._lock:
            linha = self._con.execute(
                f"SELECT {self._COLUNAS_ESC} FROM escalonamentos e "
                "JOIN conversas c USING (id_conversa) WHERE e.id_escalonamento = ?",
                [id_escalonamento],
            ).fetchone()
        return self._item(linha) if linha else None

    def pesquisar_pagamentos(self, termo: str = "", *, limite: int = 50) -> list[PagamentoPainel]:
        """Consulta do painel do financeiro. O SQL vive no repositório; aqui só se mascara."""
        if not isinstance(self._repo, RepositorioPesquisavel):
            return []
        with self._lock:
            linhas = self._repo.pesquisar_pagamentos_painel(termo, limite=limite)
        resultado: list[PagamentoPainel] = []
        for linha in linhas:
            centro = self._centros.get(linha["centro_custo"])
            conta = linha.get("conta_destino")
            resultado.append(
                PagamentoPainel(
                    protocolo=linha["protocolo"],
                    data=linha["data"],
                    valor=linha["valor"],
                    fornecedor=linha["fornecedor"],
                    centro_custo=linha["centro_custo"],
                    area_dona=linha.get("area_dona"),
                    restrito=centro.e_restrito if centro else False,
                    forma=linha.get("forma"),
                    conta_mascarada=mascarar_conta(conta) if conta else None,
                    arquivo=linha["arquivo"],
                )
            )
        return resultado

    def listar_aliases(self) -> list[AliasAprendido]:
        """Aliases confirmados pelo financeiro. A leitura vive no adaptador de memória."""
        if not isinstance(self._memoria, MemoriaCasosDuckDB):
            return []
        with self._lock:
            return self._memoria.listar_aliases()

    def _aprender(
        self,
        estado: EstadoPedido,
        *,
        decisao: Decisao,
        resolvido_por: str,
        alias: str | None,
        pagamento: Pagamento | None,
    ) -> None:
        """Única porta de gravação da memória: só após o financeiro resolver o escalado."""
        if self._memoria is None:
            return
        self._memoria.registrar_caso(estado.pedido, decisao, confirmado_por=resolvido_por)
        if pagamento is not None and alias is not None and alias.strip():
            self._memoria.registrar_alias(
                alias, pagamento.favorecido_normalizado, confirmado_por=resolvido_por
            )

    def _resposta_envio(
        self, item: ItemEscalado, estado: EstadoPedido, protocolo: str | None
    ) -> tuple[str, Pagamento]:
        """Reexecuta a política em código sobre o pagamento escolhido pelo financeiro."""
        if not item.pode_enviar:
            raise ValueError("escalado bloqueado por permissão: não pode ser enviado")
        if not protocolo or not protocolo.strip():
            raise ValueError("enviar exige o protocolo escolhido")
        if estado.solicitante is None:
            raise ValueError("solicitante não identificado: não pode receber envio")
        achados = pagamentos_distintos(self._repo.buscar_pagamentos(protocolo=protocolo.strip()))
        if not achados:
            raise ValueError("protocolo não encontrado")
        pagamento = achados[0]
        permitido, _ = tem_permissao(estado.solicitante, pagamento, self._centros)
        if not permitido:
            raise ValueError("a política nega o envio deste pagamento ao solicitante")
        return gerar_resposta_enviar(pagamento), pagamento

    def resolver_escalado(
        self,
        id_escalonamento: str,
        *,
        acao_financeiro: Literal["enviar", "encerrar"],
        protocolo: str | None = None,
        justificativa: str = "",
        justificativa_interna: str | None = None,
        mensagem_solicitante: str | None = None,
        resolvido_por: str,
        alias_aprendido: str | None = None,
    ) -> ItemEscalado:
        with self._transacao():
            item = self.obter_escalado(id_escalonamento)
            if item is None:
                raise LookupError(f"escalado não encontrado: {id_escalonamento}")
            if item.status != "aberto":
                raise ValueError("escalado já resolvido")
            if not resolvido_por.strip():
                raise ValueError("resolvido_por é obrigatório")
            estado, extra = self._carregar(item.id_conversa)
            pagamento: Pagamento | None = None
            # Auditoria interna: a nova prevalece; `justificativa` fica por retrocompatibilidade.
            interna = sanitizar_texto_log(
                (justificativa_interna or "").strip() or justificativa.strip()
            )
            if acao_financeiro == "enviar":
                resposta, pagamento = self._resposta_envio(item, estado, protocolo)
                resposta = (
                    _sanear_mensagem(
                        mensagem_solicitante,
                        pode_enviar=item.pode_enviar,
                        protocolo_autorizado=pagamento.protocolo,
                    )
                    or resposta
                )
                acao_final: Acao = "enviar"
                decisao_caso = Decisao(
                    acao="enviar",
                    protocolo=pagamento.protocolo,
                    arquivo=pagamento.arquivo,
                    motivo="Envio confirmado pelo financeiro após revalidação da política.",
                    regra=REGRA_ENVIO,
                    resposta_rascunho=resposta,
                )
            elif acao_financeiro == "encerrar":
                resposta = _sanear_mensagem(
                    mensagem_solicitante, pode_enviar=item.pode_enviar, protocolo_autorizado=None
                ) or sanitizar_texto_log("\n".join(_RESPOSTA_ENCERRADO))
                acao_final = "escalar"
                decisao_caso = Decisao(
                    acao="escalar",
                    motivo=interna or "Encerrado pelo financeiro sem envio.",
                    regra=item.regra,
                    resposta_rascunho=resposta,
                )
            else:
                raise ValueError(f"ação inválida: {acao_financeiro!r}")
            agora = self._agora()
            mensagens = extra["mensagens"]
            assert isinstance(mensagens, list)
            mensagens.append(MensagemConversa(papel="agente", texto=resposta, em=agora))
            self._con.execute(
                "UPDATE escalonamentos SET status = 'resolvido', acao_financeiro = ?, "
                "protocolo = ?, justificativa = ?, resolvido_por = ?, resolvido_em = ? "
                "WHERE id_escalonamento = ?",
                [
                    acao_financeiro,
                    protocolo.strip() if acao_financeiro == "enviar" and protocolo else None,
                    interna,
                    resolvido_por.strip(),
                    agora,
                    id_escalonamento,
                ],
            )
            self._con.execute(
                "UPDATE conversas SET status = 'concluida', acao = ?, resposta = ?, "
                "mensagens_json = ?, atualizado_em = ? WHERE id_conversa = ?",
                [
                    acao_final,
                    resposta,
                    self._serializar_mensagens(mensagens),
                    agora,
                    item.id_conversa,
                ],
            )
            self._aprender(
                estado,
                decisao=decisao_caso,
                resolvido_por=resolvido_por.strip(),
                alias=alias_aprendido,
                pagamento=pagamento,
            )
        resolvido = self.obter_escalado(id_escalonamento)
        assert resolvido is not None
        return resolvido
