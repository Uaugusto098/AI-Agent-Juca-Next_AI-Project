"""Os 7 nós do grafo. Cada um recebe o `EstadoPedido` e nunca chama outro nó."""

from agente_comprovantes.agente.nos.ambiguidade import ambiguidade
from agente_comprovantes.agente.nos.buscar import buscar
from agente_comprovantes.agente.nos.extrair import extrair
from agente_comprovantes.agente.nos.identificar import identificar
from agente_comprovantes.agente.nos.permissao import permissao
from agente_comprovantes.agente.nos.responder import responder
from agente_comprovantes.agente.nos.verificar_info import verificar_info

__all__ = [
    "ambiguidade",
    "buscar",
    "extrair",
    "identificar",
    "permissao",
    "responder",
    "verificar_info",
]
