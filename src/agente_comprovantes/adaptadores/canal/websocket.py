"""Barramento de eventos por WebSocket e o `CanalNotificacao` que publica nele.

Uma fila FIFO por cliente. `publicar_sync` pode ser chamado de threads (rotas síncronas e
callbacks do grafo): entrega no event loop com `call_soon_threadsafe`, preservando a ordem.
"""

import asyncio
import contextlib
import sys
from collections.abc import Callable
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from agente_comprovantes.api.eventos import EventoPainel
from agente_comprovantes.dominio.modelos import Decisao, Pedido

Payload = dict[str, Any]
ManipuladorExcecao = Callable[[asyncio.AbstractEventLoop, dict[str, Any]], object]

_WINERROR_CONEXAO_RESETADA = 10054
_CALLBACK_PROACTOR = "_ProactorBasePipeTransport._call_connection_lost"


def _e_reset_benigno_do_proactor(contexto: dict[str, Any]) -> bool:
    """Só `ConnectionResetError` 10054 vindo de `_call_connection_lost` (aba fechada no Windows)."""
    erro = contexto.get("exception")
    if not isinstance(erro, ConnectionResetError):
        return False
    if getattr(erro, "winerror", None) != _WINERROR_CONEXAO_RESETADA:
        return False
    origem = f"{contexto.get('message', '')} {contexto.get('handle', '')}"
    return _CALLBACK_PROACTOR in origem


def criar_filtro_excecoes_loop(anterior: ManipuladorExcecao | None = None) -> ManipuladorExcecao:
    """Handler do event loop que silencia só o reset benigno; o resto segue o fluxo normal."""

    def manipulador(loop: asyncio.AbstractEventLoop, contexto: dict[str, Any]) -> None:
        if _e_reset_benigno_do_proactor(contexto):
            return
        if anterior is not None:
            anterior(loop, contexto)
        else:
            loop.default_exception_handler(contexto)

    return manipulador


def instalar_filtro_winerror_10054(loop: asyncio.AbstractEventLoop) -> None:
    """No Windows, instala o filtro no loop em execução; em outros sistemas não faz nada."""
    if sys.platform != "win32":
        return
    loop.set_exception_handler(criar_filtro_excecoes_loop(loop.get_exception_handler()))


def _consumir_resultado(tarefa: "asyncio.Task[Any]") -> None:
    """Marca a exceção da tarefa como lida: evita "Task exception was never retrieved"."""
    if not tarefa.cancelled():
        tarefa.exception()


class BarramentoWebSocket:
    def __init__(self) -> None:
        self._filas: list[asyncio.Queue[Payload]] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def clientes(self) -> int:
        return len(self._filas)

    async def conectar(self, websocket: WebSocket) -> asyncio.Queue[Payload]:
        """Registra a fila antes de aceitar: o cliente conectado já recebe tudo o que vier."""
        fila: asyncio.Queue[Payload] = asyncio.Queue()
        self._loop = asyncio.get_running_loop()
        self._filas.append(fila)
        await websocket.accept()
        return fila

    def desconectar(self, fila: asyncio.Queue[Payload]) -> None:
        if fila in self._filas:
            self._filas.remove(fila)

    def _entregar(self, payload: Payload) -> None:
        for fila in list(self._filas):
            fila.put_nowait(payload)

    async def publicar(self, evento: EventoPainel) -> None:
        self._entregar(evento.model_dump(mode="json"))

    def publicar_sync(self, evento: EventoPainel) -> None:
        loop = self._loop
        if loop is None or not self._filas:
            return
        with contextlib.suppress(RuntimeError):  # loop já fechado (encerramento)
            loop.call_soon_threadsafe(self._entregar, evento.model_dump(mode="json"))

    async def servir(self, websocket: WebSocket) -> None:
        """Envia os eventos ao cliente até ele desconectar."""
        fila = await self.conectar(websocket)
        receptor = asyncio.create_task(websocket.receive())
        proximo = asyncio.create_task(fila.get())
        try:
            while True:
                feitas, _ = await asyncio.wait(
                    {receptor, proximo}, return_when=asyncio.FIRST_COMPLETED
                )
                if proximo in feitas:
                    await websocket.send_json(proximo.result())
                    proximo = asyncio.create_task(fila.get())
                if receptor in feitas:
                    if receptor.result()["type"] == "websocket.disconnect":
                        break
                    receptor = asyncio.create_task(websocket.receive())
        except (WebSocketDisconnect, ConnectionResetError, RuntimeError):
            # aba recarregada/fechada: encerramento normal, sem traceback no console
            pass
        finally:
            # sem `await` aqui: esperar no `finally` abre uma janela em que o encerramento do
            # servidor cancela esta tarefa e o cliente vê `CancelledError`.
            for tarefa in (receptor, proximo):
                tarefa.cancel()
                tarefa.add_done_callback(_consumir_resultado)
            self.desconectar(fila)


class CanalWebSocket:
    """Implementa a porta `CanalNotificacao`: destinatário fixo, só o solicitante do pedido."""

    def __init__(
        self,
        barramento: BarramentoWebSocket,
        area_de: Callable[[str | None], str] = lambda _chave: "",
    ) -> None:
        self._barramento = barramento
        self._area_de = area_de

    def _publicar(self, tipo: str, pedido: Pedido, decisao: Decisao) -> None:
        self._barramento.publicar_sync(
            EventoPainel(
                tipo=tipo,  # type: ignore[arg-type]
                id_pedido=pedido.id_pedido,
                departamento=self._area_de(pedido.solicitante_id),
                detalhe=decisao.motivo
                if tipo == "escalado_financeiro"
                else decisao.resposta_rascunho,
                acao=decisao.acao,
                regra=decisao.regra,
            )
        )

    def responder_solicitante(self, pedido: Pedido, decisao: Decisao) -> None:
        self._publicar("notificacao_solicitante", pedido, decisao)

    def enfileirar_financeiro(self, pedido: Pedido, decisao: Decisao) -> None:
        self._publicar("escalado_financeiro", pedido, decisao)

    def notificar_resolucao(
        self, id_pedido: str, solicitante_id: str | None, acao: str, resposta: str
    ) -> None:
        """Fim de um escalado resolvido pelo financeiro (não passa pelo grafo)."""
        self._barramento.publicar_sync(
            EventoPainel(
                tipo="notificacao_solicitante",
                id_pedido=id_pedido,
                departamento=self._area_de(solicitante_id),
                detalhe=resposta,
                acao=acao,
                regra="resolucao_financeiro",
            )
        )
