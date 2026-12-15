"""Provedor falso: respostas fixas por substring, falhas controladas e contador de chamadas.

Serve para testar o fluxo inteiro do fallback com custo zero, sem rede nem API.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from agente_comprovantes.adaptadores.llm.validacao import ResultadoBrutoLLM, SaidaBrutaLLM
from agente_comprovantes.dominio.modelos import ResultadoExtracao
from agente_comprovantes.tratamento.normalizacao import sem_acento

Resposta = SaidaBrutaLLM | str | Mapping[str, Any]


def _minusculo(texto: str) -> str:
    return sem_acento(texto).lower()


class ProvedorFalso:
    """Implementa `ProvedorLLM`.

    `respostas` mapeia um trecho do texto (sem caixa nem acento) à resposta: um
    `SaidaBrutaLLM`, um dict ou um JSON em `str`. JSON inválido levanta na hora da chamada,
    como um provedor real que devolveu lixo. Sem trecho correspondente, a resposta é vazia.
    `falhar_vezes` faz as N primeiras chamadas levantarem `ValueError`.
    """

    def __init__(
        self, respostas: Mapping[str, Resposta] | None = None, *, falhar_vezes: int = 0
    ) -> None:
        self._respostas = {_minusculo(k): v for k, v in (respostas or {}).items()}
        self._falhas_restantes = falhar_vezes
        self.chamadas = 0
        self.textos_recebidos: list[str] = []

    def extrair(self, texto: str, data_envio: datetime) -> ResultadoExtracao:
        self.chamadas += 1
        self.textos_recebidos.append(texto)
        if self._falhas_restantes > 0:
            self._falhas_restantes -= 1
            raise ValueError("falha controlada do provedor falso")
        alvo = _minusculo(texto)
        for trecho, resposta in self._respostas.items():
            if trecho in alvo:
                return ResultadoBrutoLLM.de_bruta(_como_bruta(resposta))
        return ResultadoBrutoLLM.de_bruta(SaidaBrutaLLM())


def _como_bruta(resposta: Resposta) -> SaidaBrutaLLM:
    if isinstance(resposta, SaidaBrutaLLM):
        return resposta
    if isinstance(resposta, str):
        return SaidaBrutaLLM.model_validate_json(resposta)
    return SaidaBrutaLLM.model_validate(resposta)
