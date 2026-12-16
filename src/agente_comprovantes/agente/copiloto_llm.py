"""Apoio LLM sob demanda (lazy) ao financeiro: rascunho de resposta e candidatos de alias.

Nada aqui roda sozinho: só quando o analista clica. A LLM nunca envia, nunca grava e nunca
decide permissão. Para o rascunho, ela recebe apenas os tópicos do analista (já mascarados), a
área e a situação genérica do caso — nunca o texto do pedido, protocolo, valor, fornecedor, conta
ou cadastros (anti-CAG e anti prompt injection). A saída passa por `sanitizar_texto_log` e pelo
teto de 5 linhas; qualquer erro, timeout, limite ou saída inválida cai no template determinístico
(`copiloto.py`, já presente em `ItemEscalado.rascunho_copiloto`).

A sugestão de alias é 100% determinística (`rapidfuzz`, no máximo 5 candidatos) e não grava nada:
`aliases_aprendidos` só recebe um apelido pelo `resolver`, com `confirmado_por`.
"""

import json
import re
import threading
from collections.abc import Iterable
from typing import Literal, Protocol
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict
from rapidfuzz import fuzz, process

from agente_comprovantes.adaptadores.llm.provedor_api import (
    Transporte,
    _transporte_urllib,
    carregar_prompt,
)
from agente_comprovantes.agente.sessao import ItemEscalado
from agente_comprovantes.config import Configuracao
from agente_comprovantes.dominio.modelos import MAX_LINHAS_RESPOSTA
from agente_comprovantes.resposta.mascaramento import sanitizar_texto_log
from agente_comprovantes.tratamento.normalizacao import nome_normalizado

TETO_TOKENS_RASCUNHO = 150
MAX_CANDIDATOS_ALIAS = 5
VERSAO_PROMPT_RASCUNHO = "rascunho_financeiro_v1"
MAX_RASCUNHOS_POR_ESCALADO = 3

_MAX_CHARS_TOPICOS = 500
_MAX_CHARS_TERMO_ALIAS = 200
_PONTUACAO_MINIMA_ALIAS = 40.0
_DELIMITADOR_TOPICOS = re.compile(r"</?\s*topicos\s*>", re.IGNORECASE)
# Com `pode_enviar == False` o rascunho nunca pode citar dado do pagamento.
_DADO_DE_PAGAMENTO = re.compile(r"PAG-|R\$|\d")

OrigemRascunho = Literal["llm", "template"]
MotivoFallback = Literal["sem_llm", "sem_topicos", "limite", "erro", "invalido"]

_SITUACAO = {
    "encerrar_sem_envio": "o pedido não pode ser atendido pela política de atendimento",
    "localizar_e_enviar": "o financeiro está localizando o comprovante",
}


class GeradorTexto(Protocol):
    """Geração curta de texto por uma LLM. Quem chama trata qualquer exceção como fallback."""

    def gerar(self, sistema: str, usuario: str, *, max_tokens: int) -> str: ...


class GeradorTextoAPI:
    """`GeradorTexto` sobre `POST {llm_base_url}/chat/completions` (OpenAI-compatível/Ollama).

    `max_tokens` nunca passa de `TETO_TOKENS_RASCUNHO`. O transporte é injetável: os testes
    nunca tocam a rede. Erros propagam; os contadores incluem as tentativas que falharam.
    """

    def __init__(
        self,
        configuracao: Configuracao | None = None,
        *,
        transporte: Transporte | None = None,
        prompt: str | None = None,
    ) -> None:
        config = configuracao or Configuracao()
        if urlparse(config.llm_base_url).scheme not in ("http", "https"):
            raise ValueError("llm_base_url precisa começar com http:// ou https://")
        self._url = config.llm_base_url.rstrip("/") + "/chat/completions"
        self._modelo = config.llm_modelo
        self._timeout = config.llm_timeout_s
        self._cabecalhos: dict[str, str] = {"Content-Type": "application/json"}
        if config.llm_api_key:
            self._cabecalhos["Authorization"] = f"Bearer {config.llm_api_key}"
        self._prompt = prompt if prompt is not None else carregar_prompt(VERSAO_PROMPT_RASCUNHO)
        self._transporte = transporte or _transporte_urllib
        self.chamadas = 0
        self.falhas = 0
        self.tokens_entrada = 0
        self.tokens_saida = 0

    @property
    def prompt(self) -> str:
        return self._prompt

    def gerar(self, sistema: str, usuario: str, *, max_tokens: int) -> str:
        corpo = json.dumps(
            {
                "model": self._modelo,
                "temperature": 0,
                "max_tokens": max(1, min(max_tokens, TETO_TOKENS_RASCUNHO)),
                "messages": [
                    {"role": "system", "content": sistema},
                    {"role": "user", "content": usuario},
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        self.chamadas += 1
        try:
            bruto = self._transporte(self._url, self._cabecalhos, corpo, self._timeout)
            dados = json.loads(bruto)
            conteudo = dados["choices"][0]["message"]["content"]
            uso = dados.get("usage") or {}
            self.tokens_entrada += int(uso.get("prompt_tokens") or 0)
            self.tokens_saida += int(uso.get("completion_tokens") or 0)
        except Exception:
            self.falhas += 1
            raise
        if not isinstance(conteudo, str):
            self.falhas += 1
            raise ValueError("resposta da LLM sem texto")
        return conteudo


class OrcamentoRascunho:
    """Teto de chamadas por escalonamento (1 chamada + regenerações limitadas)."""

    def __init__(self, max_por_escalado: int = MAX_RASCUNHOS_POR_ESCALADO) -> None:
        self._max = max_por_escalado
        self._usos: dict[str, int] = {}
        self._lock = threading.Lock()

    def consumir(self, id_escalonamento: str) -> bool:
        """Reserva uma chamada. `False` = orçamento do escalado esgotado (usar o template)."""
        with self._lock:
            usados = self._usos.get(id_escalonamento, 0)
            if usados >= self._max:
                return False
            self._usos[id_escalonamento] = usados + 1
            return True


class RascunhoSugerido(BaseModel):
    model_config = ConfigDict(frozen=True)

    texto: str
    origem: OrigemRascunho
    motivo_fallback: MotivoFallback | None = None


def _template(item: ItemEscalado, motivo: MotivoFallback) -> RascunhoSugerido:
    return RascunhoSugerido(
        texto=sanitizar_texto_log(item.rascunho_copiloto),
        origem="template",
        motivo_fallback=motivo,
    )


def _mensagem_usuario(item: ItemEscalado, topicos: str) -> str:
    """Só tópicos mascarados, área e situação genérica. Nunca o pedido nem dados do pagamento."""
    limpo = sanitizar_texto_log(_DELIMITADOR_TOPICOS.sub("[topicos]", topicos)).strip()
    situacao = _SITUACAO.get(item.acao_sugerida, _SITUACAO["encerrar_sem_envio"])
    return (
        f"Área do solicitante: {item.area or 'não informada'}\n"
        f"Situação: {situacao}\n"
        f"<topicos>\n{limpo[:_MAX_CHARS_TOPICOS]}\n</topicos>"
    )


def _validar(texto: str, *, pode_enviar: bool) -> str | None:
    """Texto final (sanitizado, até 5 linhas) ou `None` se a saída da LLM não serve."""
    limpo = sanitizar_texto_log(texto).strip().strip("\"'")
    linhas = [linha.strip() for linha in limpo.splitlines() if linha.strip()]
    if not linhas or len(linhas) > MAX_LINHAS_RESPOSTA:
        return None
    resultado = "\n".join(linhas)
    if not pode_enviar and _DADO_DE_PAGAMENTO.search(resultado):
        return None
    return resultado


def sugerir_rascunho_com_origem(
    item: ItemEscalado,
    topicos_analista: str,
    *,
    provedor: GeradorTexto | None = None,
    orcamento: OrcamentoRascunho | None = None,
) -> RascunhoSugerido:
    """Rascunho para o analista revisar. Nunca é enviado: o envio é do `resolver`."""
    if provedor is None:
        return _template(item, "sem_llm")
    if not topicos_analista.strip():
        return _template(item, "sem_topicos")
    if orcamento is not None and not orcamento.consumir(item.id_escalonamento):
        return _template(item, "limite")
    try:
        bruto = provedor.gerar(
            carregar_prompt(VERSAO_PROMPT_RASCUNHO),
            _mensagem_usuario(item, topicos_analista),
            max_tokens=TETO_TOKENS_RASCUNHO,
        )
    except Exception:  # rede, HTTP, timeout, cota: o atendimento segue pelo template
        return _template(item, "erro")
    texto = _validar(bruto, pode_enviar=item.pode_enviar)
    if texto is None:
        return _template(item, "invalido")
    return RascunhoSugerido(texto=texto, origem="llm")


def sugerir_rascunho_financeiro(
    item_escalado: ItemEscalado,
    topicos_analista: str,
    *,
    provedor: GeradorTexto | None = None,
) -> str:
    """Texto sanitizado de até 5 linhas; cai no template determinístico se `provedor` falhar."""
    return sugerir_rascunho_com_origem(item_escalado, topicos_analista, provedor=provedor).texto


class CandidatoAlias(BaseModel):
    model_config = ConfigDict(frozen=True)

    fornecedor: str
    pontuacao: float


def sugerir_aliases_candidatos(
    termo_desconhecido: str,
    fornecedores_conhecidos: Iterable[str],
    *,
    top_k: int = MAX_CANDIDATOS_ALIAS,
) -> list[CandidatoAlias]:
    """Até 5 fornecedores parecidos com o termo (anti-CAG). Não consulta nem grava no banco."""
    consulta = nome_normalizado(termo_desconhecido[:_MAX_CHARS_TERMO_ALIAS])
    limite = min(top_k, MAX_CANDIDATOS_ALIAS)
    if not consulta or limite < 1:
        return []
    nomes = list(dict.fromkeys(fornecedores_conhecidos))
    achados = process.extract(
        consulta, nomes, scorer=fuzz.WRatio, score_cutoff=_PONTUACAO_MINIMA_ALIAS, limit=None
    )
    ordenados = sorted(achados, key=lambda a: (-a[1], a[0]))[:limite]
    return [CandidatoAlias(fornecedor=n, pontuacao=round(nota, 1)) for n, nota, _ in ordenados]
