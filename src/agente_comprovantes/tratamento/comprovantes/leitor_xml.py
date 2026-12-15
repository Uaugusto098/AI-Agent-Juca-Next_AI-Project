"""Leitor dos XML: `<pagamento>` (v1) e `<Registro>` (v2), inclusive no mesmo arquivo."""

import re
from pathlib import Path

from lxml import etree

from .leitor_txt import decodificar
from .tipos import LinhaRejeitada, RegistroBruto, ResultadoLeitura

_ABERTURA = re.compile(r"<(pagamento|Registro)(?=[\s/>])")
_E_SOLTO = re.compile(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)")


def _texto(elemento: etree._Element, caminho: str) -> str | None:
    texto = elemento.findtext(caminho)
    return texto.strip() or None if texto else None


def _linha(elemento: etree._Element) -> int:
    linha: object = elemento.sourceline  # o lxml-stubs declara um tipo errado
    return linha if isinstance(linha, int) else 0


def _conta(elemento: etree._Element | None, atributos: tuple[str, str, str]) -> str | None:
    """Conta completa no formato banco/agência/conta."""
    if elemento is None:
        return None
    partes = [elemento.get(nome, "").strip() for nome in atributos]
    return "/".join(partes) if any(partes) else None


def _ler_pagamento(elemento: etree._Element, arquivo: str) -> RegistroBruto:
    segunda_via = elemento.find("segundaVia")
    return RegistroBruto(
        protocolo=_texto(elemento, "protocolo") or "",
        data=_texto(elemento, "dataPagamento"),
        valor=_texto(elemento, "valor"),
        favorecido=_texto(elemento, "favorecido/nome"),
        documento=_texto(elemento, "favorecido/cnpj"),
        centro_custo=_texto(elemento, "centroCusto"),
        forma=_texto(elemento, "tipo"),
        conta_destino=_conta(elemento.find("contaDestino"), ("banco", "agencia", "conta")),
        codigo_barras=_texto(elemento, "codigoBarras"),
        via=1 if segunda_via is None else 2,
        emitido=None if segunda_via is None else segunda_via.get("emitidoEm"),
        descricao=_texto(elemento, "descricao"),
        autenticacao=_texto(elemento, "autenticacao"),
        arquivo=arquivo,
        linha_origem=_linha(elemento),
        layout="pagamento",
    )


def _ler_registro(elemento: etree._Element, arquivo: str) -> RegistroBruto:
    favorecido = elemento.find("Fav")
    return RegistroBruto(
        protocolo=elemento.get("protocolo", "").strip(),
        data=elemento.get("data"),
        valor=elemento.get("vlr"),
        favorecido=_texto(elemento, "Fav"),
        documento=None if favorecido is None else favorecido.get("cnpj"),
        centro_custo=_texto(elemento, "CC"),
        forma=elemento.get("forma"),
        conta_destino=_conta(elemento.find("Conta"), ("b", "a", "c")),
        codigo_barras=_texto(elemento, "CodBarras"),
        via=elemento.get("via", "1"),
        emitido=elemento.get("emitido"),
        descricao=_texto(elemento, "Obs"),
        arquivo=arquivo,
        linha_origem=_linha(elemento),
        layout="registro",
    )


def _interpretar(bloco: str, parser: etree.XMLParser) -> etree._Element | None:
    """Tenta o bloco como está e, se falhar, escapando os `&` soltos dos nomes."""
    for tentativa in (bloco, _E_SOLTO.sub("&amp;", bloco)):
        try:
            return etree.fromstring(tentativa, parser)
        except etree.XMLSyntaxError:
            continue
    return None


def _processar(
    elemento: etree._Element, resultado: ResultadoLeitura, arquivo: str, deslocamento: int = 0
) -> None:
    registro = _LEITORES[str(elemento.tag)](elemento, arquivo)
    linha = registro.linha_origem + deslocamento
    if registro.protocolo:
        resultado.registros.append(registro.model_copy(update={"linha_origem": linha}))
    else:
        conteudo = etree.tostring(elemento, encoding="unicode").strip()
        resultado.rejeitadas.append(
            LinhaRejeitada(
                arquivo=arquivo, linha_origem=linha, conteudo=conteudo, motivo="sem_protocolo"
            )
        )


def _recortar(trecho: str) -> tuple[str, str]:
    """Separa o elemento que começa o trecho do que sobra depois do seu fechamento."""
    abertura = _ABERTURA.match(trecho)
    assert abertura is not None
    fim = trecho.find(">")
    if fim >= 0 and trecho[fim - 1] == "/":
        return trecho[: fim + 1], trecho[fim + 1 :]
    fechamento = f"</{abertura[1]}>"
    posicao = trecho.find(fechamento)
    if posicao < 0:
        return trecho, ""
    corte = posicao + len(fechamento)
    return trecho[:corte], trecho[corte:]


def _ler_por_blocos(caminho: Path) -> ResultadoLeitura:
    """Arquivo malformado: lê elemento por elemento e isola só os quebrados."""
    resultado = ResultadoLeitura()
    arquivo = caminho.name
    texto = decodificar(caminho.read_bytes())
    inicios = [m.start() for m in _ABERTURA.finditer(texto)]
    parser = etree.XMLParser(resolve_entities=False, no_network=True)

    def rejeitar(linha: int, conteudo: str) -> None:
        resultado.rejeitadas.append(
            LinhaRejeitada(
                arquivo=arquivo,
                linha_origem=linha,
                conteudo=conteudo.strip(),
                motivo="xml_malformado",
            )
        )

    linha, anterior = 1, 0
    for inicio, fim in zip(inicios, [*inicios[1:], len(texto)], strict=True):
        linha += texto.count("\n", anterior, inicio)
        anterior = inicio
        bloco, sobra = _recortar(texto[inicio:fim])
        elemento = _interpretar(bloco, parser)
        if elemento is None:
            rejeitar(linha, bloco)
        else:
            _processar(elemento, resultado, arquivo, deslocamento=linha - 1)
        # um elemento com a abertura quebrada fica na sobra do anterior
        if "<protocolo>" in sobra:
            rejeitar(linha + bloco.count("\n"), sobra)
    return resultado


def ler_xml(caminho: Path) -> ResultadoLeitura:
    resultado = ResultadoLeitura()
    arquivo = caminho.name
    try:
        for _, elemento in etree.iterparse(
            str(caminho),
            events=("end",),
            tag=tuple(_LEITORES),
            resolve_entities=False,
            no_network=True,
        ):
            _processar(elemento, resultado, arquivo)
            elemento.clear()
    except etree.XMLSyntaxError as erro:
        por_blocos = _ler_por_blocos(caminho)
        if por_blocos.registros or por_blocos.rejeitadas:
            return por_blocos
        resultado.rejeitadas.append(
            LinhaRejeitada(
                arquivo=arquivo,
                linha_origem=erro.lineno or 0,
                conteudo=str(erro.msg),
                motivo="xml_malformado",
            )
        )
    return resultado


_LEITORES = {"pagamento": _ler_pagamento, "Registro": _ler_registro}
