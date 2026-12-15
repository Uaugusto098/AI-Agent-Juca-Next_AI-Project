"""Leitor de `.eml` → `Pedido`. O solicitante vem só do endereço do cabeçalho `From`."""

import html
import re
from datetime import datetime
from email import policy
from email.headerregistry import Address
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path

from ...dominio.modelos import Pedido
from ..cadastros import IndiceSolicitantes
from .leitor_slack import FUSO_BRASILIA

_BLOCOS_HTML = re.compile(r"(?i)<\s*(br|/p|/div|/li|/tr)\s*/?>")
_SCRIPT_ESTILO = re.compile(r"(?is)<(script|style)\b.*?</\1\s*>")
_TAGS = re.compile(r"<[^>]+>")


def _html_para_texto(conteudo: str) -> str:
    sem_scripts = _SCRIPT_ESTILO.sub("", conteudo)
    com_quebras = _BLOCOS_HTML.sub("\n", sem_scripts)
    return html.unescape(_TAGS.sub("", com_quebras))


def _corpo(msg: EmailMessage) -> str:
    parte = msg.get_body(preferencelist=("plain", "html"))
    if parte is None:
        return ""
    conteudo = parte.get_content()
    return _html_para_texto(conteudo) if parte.get_content_subtype() == "html" else conteudo


def _sem_citacao(texto: str) -> str:
    linhas = [ln for ln in texto.splitlines() if not ln.lstrip().startswith(">")]
    return "\n".join(linhas).strip()


def _remetente(msg: EmailMessage) -> str | None:
    cabecalho = msg["From"]
    enderecos: list[Address] = list(getattr(cabecalho, "addresses", []))
    return enderecos[0].addr_spec if len(enderecos) == 1 else None


def _data(msg: EmailMessage) -> datetime:
    momento: datetime = msg["Date"].datetime
    if momento.tzinfo is not None:
        momento = momento.astimezone(FUSO_BRASILIA).replace(tzinfo=None)
    return momento


def ler_pedido_eml(caminho: Path, solicitantes: IndiceSolicitantes) -> Pedido:
    msg = BytesParser(policy=policy.default).parsebytes(caminho.read_bytes())
    assert isinstance(msg, EmailMessage)
    achado = solicitantes.por_email(_remetente(msg))
    return Pedido(
        id_pedido=caminho.stem,
        canal="email",
        solicitante_id=achado.chave if achado else None,
        texto=_sem_citacao(_corpo(msg)),
        data_envio=_data(msg),
    )


def ler_pedidos_eml(pasta: Path, solicitantes: IndiceSolicitantes) -> list[Pedido]:
    return [ler_pedido_eml(c, solicitantes) for c in sorted(pasta.glob("*.eml"))]
