"""Templates de resposta: português, cordial, objetivo e até 5 linhas.

Texto montado só a partir do `Pagamento` já autorizado pela política (ou sem dado
nenhum, no `escalar`). Toda saída passa por `sanitizar_texto_log` como rede de proteção.
"""

from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from agente_comprovantes.dominio.modelos import MAX_LINHAS_RESPOSTA, Pagamento
from agente_comprovantes.resposta.mascaramento import (
    mascarar_conta,
    omitir_boleto,
    sanitizar_texto_log,
)

_MAX_OPCOES = MAX_LINHAS_RESPOSTA - 2  # cabeçalho + opções + fecho


def formatar_valor_brl(valor: Decimal) -> str:
    """`Decimal('12500.5')` → `R$ 12.500,50`."""
    centavos = valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    inteiro = f"{centavos:,.2f}"  # 12,500.50
    return "R$ " + inteiro.replace(",", "_").replace(".", ",").replace("_", ".")


def formatar_data_br(data: date) -> str:
    return data.strftime("%d/%m/%Y")


def _uma_linha(texto: str) -> str:
    return " ".join(texto.split())


def _finalizar(linhas: Sequence[str]) -> str:
    resposta = sanitizar_texto_log("\n".join(linhas))
    if len([x for x in resposta.splitlines() if x.strip()]) > MAX_LINHAS_RESPOSTA:
        raise ValueError(f"resposta excede {MAX_LINHAS_RESPOSTA} linhas")
    return resposta


def gerar_resposta_enviar(pagamento: Pagamento) -> str:
    """Cita fornecedor, data, valor e conta mascarada; em boleto, omite o código de barras."""
    fornecedor = omitir_boleto(_uma_linha(pagamento.fornecedor), pagamento.codigo_barras)
    linhas = [
        "Olá! Encontrei o comprovante que você pediu:",
        f"Fornecedor: {fornecedor}",
        f"Data: {formatar_data_br(pagamento.data)} | Valor: {formatar_valor_brl(pagamento.valor)}",
    ]
    if pagamento.conta_destino:
        linhas.append(f"Conta de destino: {mascarar_conta(pagamento.conta_destino)}")
    if pagamento.forma == "BOLETO" or pagamento.codigo_barras:
        linhas.append("Pagamento por boleto: o código de barras não é informado por segurança.")
    return _finalizar(linhas)


def gerar_resposta_pedir_informacao(faltando: str, opcoes: Sequence[Pagamento] = ()) -> str:
    """Diz o que falta; com `opcoes`, lista só data e valor (sem conta nem protocolo)."""
    faltando = _uma_linha(faltando)
    if not opcoes:
        return _finalizar(
            [
                "Olá! Para localizar o comprovante, preciso de mais uma informação.",
                f"Por favor, me informe {faltando}.",
            ]
        )
    ordenadas = sorted(opcoes, key=lambda p: (p.data, p.valor))
    mostradas = ordenadas[:_MAX_OPCOES]
    cabecalho = f"Olá! Encontrei {len(ordenadas)} pagamentos possíveis"
    cabecalho += ":" if len(mostradas) == len(ordenadas) else f" (os {len(mostradas)} primeiros):"
    linhas = [cabecalho]
    linhas += [f"- {formatar_data_br(p.data)} - {formatar_valor_brl(p.valor)}" for p in mostradas]
    linhas.append(f"Por favor, me informe {faltando} do que você precisa.")
    return _finalizar(linhas)


def gerar_resposta_escalar(motivo_amigavel: str | None = None) -> str:
    """Avisa que o financeiro vai analisar e retornar. Nunca cita dados do pagamento.

    `motivo_amigavel` é texto genérico escolhido pelo chamador (nunca protocolo,
    arquivo, valor ou conta de um pagamento ao qual o solicitante não tem acesso).
    """
    linhas = [
        "Olá! Não consegui concluir o seu pedido automaticamente.",
        "Encaminhei para o time financeiro, que vai analisar e retornar para você.",
    ]
    if motivo_amigavel and motivo_amigavel.strip():
        linhas.insert(1, _uma_linha(motivo_amigavel))
    return _finalizar(linhas)
