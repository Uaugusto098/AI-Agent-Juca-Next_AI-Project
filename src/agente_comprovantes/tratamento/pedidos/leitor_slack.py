"""Leitor de `slack_export.json` → `Pedido`. O solicitante vem só do campo `user` (id_slack)."""

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from ...dominio.modelos import Pedido
from ..cadastros import IndiceSolicitantes

# O fuso das datas dos pedidos é o de Brasília; `data_envio` fica sem fuso, como nos outros canais.
FUSO_BRASILIA = timezone(timedelta(hours=-3))


def _carregar(caminho: Path) -> dict[str, object]:
    bruto = caminho.read_bytes()
    try:
        texto = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = bruto.decode("cp1252")
    dados: dict[str, object] = json.loads(texto)
    return dados


def ler_pedidos_slack(caminho: Path, solicitantes: IndiceSolicitantes) -> list[Pedido]:
    mensagens = _carregar(caminho).get("messages", [])
    pedidos = []
    for msg in mensagens:  # type: ignore[attr-defined]
        if not msg.get("pedido_id"):
            continue
        achado = solicitantes.por_id_slack(msg.get("user"))
        momento = datetime.fromtimestamp(int(float(msg["ts"])), tz=UTC)
        pedidos.append(
            Pedido(
                id_pedido=str(msg["pedido_id"]).strip(),
                canal="slack",
                solicitante_id=achado.chave if achado else None,
                texto=msg.get("text") or "",
                data_envio=momento.astimezone(FUSO_BRASILIA).replace(tzinfo=None),
            )
        )
    return pedidos
