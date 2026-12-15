"""Provedor de extração sobre a API de chat compatível com a da OpenAI (inclui Ollama local).

Só `urllib` da stdlib. O transporte é injetável: os testes nunca tocam a rede. Prompt Caching:
toda a parte fixa (tarefa, schema, exemplos, segurança) fica na mensagem `system`; a mensagem
`user` leva só o texto do pedido entre delimitadores. A LLM apenas extrai: identidade,
permissão e decisão continuam 100% no código.

Falha de rede/HTTP/timeout ou JSON inválido duas vezes nunca levanta: devolve um
`ResultadoExtracao` simples e vazio, que o `ProvedorComCache` não grava e o nó `extrair`
trata como degradação.
"""

import json
import re
import urllib.request
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from agente_comprovantes.adaptadores.llm.validacao import ResultadoBrutoLLM, SaidaBrutaLLM
from agente_comprovantes.config import Configuracao
from agente_comprovantes.dominio.modelos import CamposExtraidos, ResultadoExtracao

PASTA_PROMPTS = Path(__file__).parent / "prompts"

# url, cabeçalhos, corpo, timeout (s) → corpo da resposta
Transporte = Callable[[str, Mapping[str, str], bytes, float], bytes]

TENTATIVAS_JSON = 2
_VERSAO_VALIDA = re.compile(r"^[A-Za-z0-9_.-]+$")
_CERCA_JSON = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)
_DELIMITADOR = re.compile(r"</?\s*pedido\s*>", re.IGNORECASE)
_MAX_CHARS_PEDIDO = 4000
_ERROS_DE_ENVELOPE = (ValueError, KeyError, IndexError, TypeError, AttributeError)


def carregar_prompt(versao: str) -> str:
    """Lê `prompts/{versao}.md`. A versão só pode ter letras, dígitos, `_`, `.` e `-`."""
    if not _VERSAO_VALIDA.fullmatch(versao) or ".." in versao:
        raise ValueError(f"versão de prompt inválida: {versao!r}")
    return (PASTA_PROMPTS / f"{versao}.md").read_text(encoding="utf-8")


def montar_mensagem_usuario(texto: str) -> str:
    """Texto do pedido entre delimitadores; delimitadores dentro do texto são neutralizados."""
    limpo = _DELIMITADOR.sub("[pedido]", texto)[:_MAX_CHARS_PEDIDO]
    return f"<pedido>\n{limpo}\n</pedido>"


def _transporte_urllib(
    url: str, cabecalhos: Mapping[str, str], corpo: bytes, timeout: float
) -> bytes:
    requisicao = urllib.request.Request(url, data=corpo, headers=dict(cabecalhos), method="POST")
    with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
        return bytes(resposta.read())


def _limpar_json(conteudo: str) -> str:
    texto = conteudo.strip()
    cercado = _CERCA_JSON.match(texto)
    if cercado:
        texto = cercado.group(1)
    inicio, fim = texto.find("{"), texto.rfind("}")
    return texto[inicio : fim + 1] if 0 <= inicio < fim else texto


def _vazio() -> ResultadoExtracao:
    return ResultadoExtracao(campos=CamposExtraidos(), tipo_pedido="normal")


class ProvedorAPI:
    """Implementa `ProvedorLLM` sobre `POST {base_url}/chat/completions`.

    Contadores públicos (somam também as tentativas inválidas, que custaram de verdade):
    `chamadas_http`, `falhas`, `tokens_entrada`, `tokens_saida`.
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
        self._max_tokens = config.llm_max_tokens
        self._timeout = config.llm_timeout_s
        self._cabecalhos: dict[str, str] = {"Content-Type": "application/json"}
        if config.llm_api_key:
            self._cabecalhos["Authorization"] = f"Bearer {config.llm_api_key}"
        self._prompt = prompt if prompt is not None else carregar_prompt(config.llm_versao_prompt)
        self._transporte = transporte or _transporte_urllib
        self.chamadas_http = 0
        self.falhas = 0
        self.tokens_entrada = 0
        self.tokens_saida = 0

    @property
    def prompt(self) -> str:
        return self._prompt

    def _corpo(self, texto: str) -> bytes:
        return json.dumps(
            {
                "model": self._modelo,
                "temperature": 0,
                "max_tokens": self._max_tokens,
                "messages": [
                    {"role": "system", "content": self._prompt},
                    {"role": "user", "content": montar_mensagem_usuario(texto)},
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")

    def _tentar_uma_vez(self, corpo: bytes) -> ResultadoBrutoLLM | None:
        """`None` = resposta inválida (vale tentar de novo). Erro de transporte propaga."""
        self.chamadas_http += 1
        bruto = self._transporte(self._url, self._cabecalhos, corpo, self._timeout)
        try:
            dados = json.loads(bruto)
            conteudo = dados["choices"][0]["message"]["content"]
            uso = dados.get("usage") or {}
            entrada, saida = (
                int(uso.get("prompt_tokens") or 0),
                int(uso.get("completion_tokens") or 0),
            )
        except _ERROS_DE_ENVELOPE:
            return None
        self.tokens_entrada += entrada
        self.tokens_saida += saida
        if not isinstance(conteudo, str):
            return None
        try:
            bruta = SaidaBrutaLLM.model_validate_json(_limpar_json(conteudo))
        except ValueError:
            return None
        return ResultadoBrutoLLM.de_bruta(bruta, tokens_entrada=entrada, tokens_saida=saida)

    def extrair(self, texto: str, data_envio: datetime) -> ResultadoExtracao:
        """`data_envio` não vai no prompt: a LLM devolve a expressão e o código converte."""
        corpo = self._corpo(texto)
        for _ in range(TENTATIVAS_JSON):
            try:
                resultado = self._tentar_uma_vez(corpo)
            except Exception:  # rede, HTTP, timeout: não repete (custo e espera)
                break
            if resultado is not None:
                return resultado
        self.falhas += 1
        return _vazio()
