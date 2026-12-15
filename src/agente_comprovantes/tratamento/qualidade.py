"""Aplica o contrato `Comprovante`: corrige por regra documentada ou manda para a quarentena."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field

from pydantic import ValidationError

from ..dominio.modelos import Comprovante, OrigemCentroCusto
from . import normalizacao
from .cadastros import IndiceFornecedores
from .comprovantes.tipos import LinhaRejeitada, RegistroBruto, ResultadoLeitura


@dataclass
class ResultadoTratamento:
    """`avisos` conta correções e perdas de campos opcionais, sem guardar conteúdo."""

    comprovantes: list[Comprovante] = field(default_factory=list)
    quarentena: list[LinhaRejeitada] = field(default_factory=list)
    avisos: Counter[str] = field(default_factory=Counter)


def _motivo_ausente(campo: str, bruto: object) -> str:
    vazio = bruto is None or str(bruto).strip() == ""
    feminino = campo == "data"
    if vazio:
        return f"{campo}_ausente"
    return f"{campo}_invalida" if feminino else f"{campo}_invalido"


def converter(
    registro: RegistroBruto,
    fornecedores: IndiceFornecedores,
    centros_custo: Mapping[str, str],
    avisos: Counter[str],
) -> Comprovante | str:
    """Devolve o comprovante ou o motivo da quarentena."""
    protocolo = normalizacao.protocolo(registro.protocolo)
    if protocolo is None:
        return "protocolo_invalido"
    data = normalizacao.data(registro.data)
    if data is None:
        return _motivo_ausente("data", registro.data)
    valor = normalizacao.valor(registro.valor, em_centavos=registro.layout == "posicional")
    if valor is None or valor <= 0:
        return _motivo_ausente("valor", registro.valor)
    favorecido = (registro.favorecido or "").strip()
    if not favorecido:
        return "favorecido_ausente"
    via = normalizacao.via(registro.via)
    if via is None:
        return "via_invalida"

    documento = normalizacao.documento(registro.documento)
    fornecedor = fornecedores.buscar(documento[0] if documento else None, favorecido)

    informado = (registro.centro_custo or "").strip()
    centro_custo = normalizacao.centro_custo(informado, centros_custo) if informado else None
    centro_custo_reescrito = centro_custo is not None and centro_custo != informado.upper()
    cc_origem: OrigemCentroCusto = "arquivo"
    if not informado:
        if fornecedor is None or not fornecedor.centro_custo_padrao:
            return "centro_custo_ausente"
        centro_custo, cc_origem = fornecedor.centro_custo_padrao, "fornecedor_padrao"
    if centro_custo is None:
        return "centro_custo_invalido"

    documento_invalido = documento is None and registro.documento not in (None, "")
    documento_inferido = False
    if documento is None and fornecedor is not None:
        documento = normalizacao.documento(fornecedor.documento)
        documento_inferido = documento is not None

    forma = normalizacao.forma(registro.forma)
    emitido = normalizacao.momento(registro.emitido)
    conta, codigo_barras = normalizacao.destino(registro.conta_destino, registro.codigo_barras)
    try:
        comprovante = Comprovante(
            protocolo=protocolo,
            data=data,
            valor=valor,
            favorecido=favorecido,
            favorecido_normalizado=normalizacao.nome_normalizado(favorecido),
            documento=documento[0] if documento else None,
            tipo_documento=documento[1] if documento else None,
            centro_custo=centro_custo,
            cc_origem=cc_origem,
            forma=forma,
            conta_destino=conta,
            codigo_barras=codigo_barras,
            via=via,  # type: ignore[arg-type]
            emitido=emitido,
            descricao=registro.descricao,
            autenticacao=registro.autenticacao,
            arquivo=registro.arquivo,
            linha_origem=registro.linha_origem,
            aba=registro.aba,
            layout=registro.layout,
        )
    except ValidationError:
        return "contrato_invalido"

    avisos["centro_custo_normalizado"] += centro_custo_reescrito
    avisos["documento_invalido"] += documento_invalido
    avisos["documento_inferido_fornecedor"] += documento_inferido
    avisos["forma_nao_reconhecida"] += forma is None
    avisos["emitido_nao_reconhecido"] += emitido is None and registro.emitido not in (None, "")
    return comprovante


def tratar(
    leitura: ResultadoLeitura,
    fornecedores: IndiceFornecedores,
    centros_custo: Mapping[str, str],
) -> ResultadoTratamento:
    """Válidos + quarentena = registros + rejeitadas da leitura."""
    resultado = ResultadoTratamento(quarentena=list(leitura.rejeitadas))
    for registro in leitura.registros:
        convertido = converter(registro, fornecedores, centros_custo, resultado.avisos)
        if isinstance(convertido, Comprovante):
            resultado.comprovantes.append(convertido)
        else:
            resultado.quarentena.append(
                LinhaRejeitada(
                    arquivo=registro.arquivo,
                    linha_origem=registro.linha_origem,
                    conteudo=registro.model_dump_json(),
                    motivo=convertido,
                    aba=registro.aba,
                )
            )
    return resultado
