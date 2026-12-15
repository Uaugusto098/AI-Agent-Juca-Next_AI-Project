"""Mascaramento de dados bancários e código de barras em textos, respostas e logs.

`mascarar_conta` e `omitir_boleto` vêm da política (Regra 4); aqui entram o saneamento de
texto livre e o processador `structlog` que aplica isso a todo evento de log.
"""

import re
from collections.abc import MutableMapping
from typing import Any

from agente_comprovantes.dominio.politica import mascarar_conta, omitir_boleto

__all__ = [
    "CHAVES_IDENTIFICADORES",
    "mascarar_conta",
    "omitir_boleto",
    "processador_mascaramento",
    "sanitizar_identificador",
    "sanitizar_texto_log",
]

# Protocolo (ex.: PAG-2025-000123) tem 6 dígitos seguidos e não é dado bancário.
_PROTOCOLO_OU_DIGITOS = re.compile(r"PAG-\d{4}-\d{6}|\d{5,}")

# Campos que são chaves de rastreio: só se removem códigos de barras, para não
# corromper nomes de arquivo (ex.: `comprovantes_20250315.xml`) nem ids de pedido.
CHAVES_IDENTIFICADORES = frozenset({"id_pedido", "protocolo", "arquivo"})


def _mascarar_sequencia(achado: re.Match[str]) -> str:
    trecho = achado.group(0)
    return trecho if trecho.startswith("PAG-") else mascarar_conta(trecho)


def sanitizar_texto_log(texto: str) -> str:
    """Garante que o texto não tenha código de barras nem mais de 4 dígitos seguidos.

    Linhas digitáveis longas viram `[código de barras omitido]`; qualquer outra sequência
    de 5+ dígitos (conta, documento) vira `****-NNNN`. Protocolos `PAG-AAAA-NNNNNN` ficam.
    """
    return _PROTOCOLO_OU_DIGITOS.sub(_mascarar_sequencia, omitir_boleto(texto))


def sanitizar_identificador(texto: str) -> str:
    """Para chaves de rastreio (id, protocolo, arquivo): só remove código de barras."""
    return omitir_boleto(texto)


def _sanear(valor: Any, *, identificador: bool = False) -> Any:
    if isinstance(valor, str):
        return sanitizar_identificador(valor) if identificador else sanitizar_texto_log(valor)
    if isinstance(valor, MutableMapping):
        return {
            chave: _sanear(item, identificador=str(chave) in CHAVES_IDENTIFICADORES)
            for chave, item in valor.items()
        }
    if isinstance(valor, list | tuple | set | frozenset):
        return [_sanear(item, identificador=identificador) for item in valor]
    return valor


def processador_mascaramento(
    _logger: Any, _metodo: str, evento: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """Processador `structlog`: sanea todo valor textual do evento antes de renderizar."""
    for chave in list(evento):
        evento[chave] = _sanear(evento[chave], identificador=chave in CHAVES_IDENTIFICADORES)
    return evento
