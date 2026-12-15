"""Leitor de `pedidos.csv` → `Pedido`. O solicitante vem só do e-mail (ou do nome, sem a coluna)."""

import csv
import io
from datetime import datetime
from pathlib import Path

from ...dominio.modelos import Pedido
from ..cadastros import IndiceSolicitantes

_FORMATOS_DATA = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d")


def _decodificar(caminho: Path) -> str:
    bruto = caminho.read_bytes()
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        return bruto.decode("cp1252")


def _data(texto: str) -> datetime:
    texto = texto.strip()
    for formato in _FORMATOS_DATA:
        try:
            return datetime.strptime(texto, formato)
        except ValueError:
            continue
    return datetime.fromisoformat(texto)


def ler_pedidos_csv(caminho: Path, solicitantes: IndiceSolicitantes) -> list[Pedido]:
    leitor = csv.DictReader(io.StringIO(_decodificar(caminho), newline=""))
    tem_email = "email" in (leitor.fieldnames or [])
    pedidos = []
    for linha in leitor:
        if not (linha.get("id_pedido") or "").strip():
            continue
        achado = solicitantes.identificar_csv(
            email=(linha.get("email") or "") if tem_email else None,
            nome=linha.get("solicitante"),
        )
        pedidos.append(
            Pedido(
                id_pedido=linha["id_pedido"].strip(),
                canal="csv",
                solicitante_id=achado.chave if achado else None,
                texto=linha.get("texto") or "",
                data_envio=_data(linha["data_hora"]),
            )
        )
    return pedidos
