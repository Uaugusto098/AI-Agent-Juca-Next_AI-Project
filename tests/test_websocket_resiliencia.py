"""WebSocket que não polui o console ao fechar a aba e filtro do reset benigno no Windows."""

import asyncio
import sys
from typing import Any

import pytest
from fastapi import WebSocketDisconnect

from agente_comprovantes.adaptadores.canal.websocket import (
    BarramentoWebSocket,
    criar_filtro_excecoes_loop,
    instalar_filtro_winerror_10054,
)

MENSAGEM_PROACTOR = "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)"


class _WebSocketFalso:
    def __init__(
        self, *, erro_receive: Exception | None = None, erro_send: Exception | None = None
    ):
        self._erro_receive = erro_receive
        self._erro_send = erro_send

    async def accept(self) -> None:
        return None

    async def receive(self) -> dict[str, Any]:
        if self._erro_receive is not None:
            raise self._erro_receive
        await asyncio.sleep(30)
        return {"type": "websocket.disconnect"}

    async def send_json(self, _dados: Any) -> None:
        if self._erro_send is not None:
            raise self._erro_send


@pytest.mark.parametrize("erro", [ConnectionResetError("reset"), WebSocketDisconnect()])
def test_servir_termina_em_silencio_quando_o_cliente_cai_no_receive(erro: Exception) -> None:
    barramento = BarramentoWebSocket()
    asyncio.run(barramento.servir(_WebSocketFalso(erro_receive=erro)))  # type: ignore[arg-type]
    assert barramento.clientes == 0


def test_servir_termina_em_silencio_quando_o_cliente_cai_no_envio() -> None:
    barramento = BarramentoWebSocket()

    async def principal() -> None:
        ws = _WebSocketFalso(erro_send=WebSocketDisconnect())
        tarefa = asyncio.create_task(barramento.servir(ws))  # type: ignore[arg-type]
        await asyncio.sleep(0.05)
        barramento._entregar({"tipo": "teste"})
        await asyncio.wait_for(tarefa, timeout=2)

    asyncio.run(principal())
    assert barramento.clientes == 0


def _reset(winerror: int | None) -> ConnectionResetError:
    erro = ConnectionResetError(10054, "reset")
    erro.winerror = winerror  # type: ignore[attr-defined]
    return erro


def test_filtro_silencia_so_o_10054_do_proactor() -> None:
    repassados: list[dict[str, Any]] = []
    filtro = criar_filtro_excecoes_loop(lambda _loop, ctx: repassados.append(ctx))
    loop = asyncio.new_event_loop()
    try:
        filtro(loop, {"message": MENSAGEM_PROACTOR, "exception": _reset(10054)})
        assert repassados == []
        outros = [
            {"message": MENSAGEM_PROACTOR, "exception": _reset(10053)},
            {"message": "Exception in callback outra_coisa()", "exception": _reset(10054)},
            {"message": MENSAGEM_PROACTOR, "exception": ValueError("x")},
            {"message": "sem exceção"},
        ]
        for contexto in outros:
            filtro(loop, contexto)
        assert repassados == outros
    finally:
        loop.close()


def test_instalar_filtro_so_age_no_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = asyncio.new_event_loop()
    try:
        monkeypatch.setattr(sys, "platform", "linux")
        instalar_filtro_winerror_10054(loop)
        assert loop.get_exception_handler() is None
        monkeypatch.setattr(sys, "platform", "win32")
        instalar_filtro_winerror_10054(loop)
        assert loop.get_exception_handler() is not None
    finally:
        loop.close()
