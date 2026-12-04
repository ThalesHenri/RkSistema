from django.db import transaction

from main.models.movimentacao import ORIGENS_SAIDA, Movimentacao
from main.models.pedido import Pedido
from main.views.services.calcular_saldo_service import CalcularSaldoService
from main.views.services.estoque_error import EstoqueError


def validar_origem_saida(origem):
    if origem not in ORIGENS_SAIDA:
        raise EstoqueError(
            f'Origem "{origem}" não é válida para uma saída de estoque.'
        )


def precos_congelados(*, sku, origem, preco_unitario):
    """Preço e custo gravados na movimentação no momento da saída.

    Vendas sem preço negociado gravam o preço de tabela vigente; o custo é
    sempre o do SKU no momento da saída. Assim, reajustes futuros do SKU não
    reescrevem faturamento/lucro de vendas passadas.
    """
    if origem == "VENDA" and preco_unitario is None:
        preco_unitario = sku.preco_venda
    return {"preco_unitario": preco_unitario, "custo_unitario": sku.preco_custo}


class RegistrarSaidaService:
    """Regra de negócio para registrar uma saída de estoque, validando saldo."""

    @staticmethod
    @transaction.atomic
    def executar(*, sku, deposito, quantidade, origem, usuario=None,
                 parceiro=None, documento="", observacao="",
                 preco_unitario=None, forma_pagamento=None, prazo_pagamento=""):
        validar_origem_saida(origem)
        if quantidade <= 0:
            raise EstoqueError("A quantidade deve ser maior que zero.")

        saldo_atual = CalcularSaldoService.executar(sku=sku, deposito=deposito)
        if saldo_atual < quantidade:
            raise EstoqueError(
                f"Saldo insuficiente: disponível {saldo_atual}, solicitado {quantidade}."
            )

        # Vendas viram "pedido" com status inicial Pendente, editável depois.
        status_inicial = "PENDENTE" if origem == "VENDA" else None

        return Movimentacao.objects.create(
            sku=sku,
            deposito=deposito,
            tipo="SAIDA",
            origem=origem,
            quantidade=quantidade,
            usuario=usuario,
            parceiro=parceiro,
            documento=documento,
            observacao=observacao,
            status_pedido=status_inicial,
            forma_pagamento=forma_pagamento or None,
            prazo_pagamento=prazo_pagamento or "",
            **precos_congelados(sku=sku, origem=origem, preco_unitario=preco_unitario),
        )

    @staticmethod
    @transaction.atomic
    def executar_varios(*, itens, deposito, origem, usuario=None,
                        parceiro=None, documento="", observacao="",
                        forma_pagamento=None, prazo_pagamento="", reservado=False):
        """Registra uma saída contendo vários SKUs como um único pedido."""
        validar_origem_saida(origem)
        if not itens:
            raise EstoqueError("Informe pelo menos um item para a saída.")

        skus = {}
        quantidades = {}
        for item in itens:
            sku = item["sku"]
            quantidade = item["quantidade"]
            if quantidade is None or quantidade <= 0:
                raise EstoqueError("A quantidade deve ser maior que zero.")
            skus[sku.pk] = sku
            quantidades[sku.pk] = quantidades.get(sku.pk, 0) + quantidade

        for sku_id, quantidade in quantidades.items():
            sku = skus[sku_id]
            saldo_atual = CalcularSaldoService.executar(sku=sku, deposito=deposito)
            if saldo_atual < quantidade:
                raise EstoqueError(
                    f"Saldo insuficiente para {sku}: disponível {saldo_atual}, "
                    f"solicitado {quantidade}."
                )

        status_inicial = "PENDENTE" if origem == "VENDA" else None
        pedido = Pedido.objects.create(
            deposito=deposito, origem=origem, usuario=usuario, parceiro=parceiro,
            documento=documento, observacao=observacao,
            status_pedido=status_inicial, forma_pagamento=forma_pagamento or None,
            prazo_pagamento=prazo_pagamento or "",
            reservado=bool(reservado and origem == "VENDA"),
        )
        return [
            Movimentacao.objects.create(
                sku=item["sku"], deposito=deposito, pedido=pedido, tipo="SAIDA",
                origem=origem, quantidade=item["quantidade"], usuario=usuario,
                parceiro=item.get("parceiro") or parceiro,
                documento=documento, observacao=observacao,
                status_pedido=status_inicial,
                forma_pagamento=forma_pagamento or None,
                prazo_pagamento=prazo_pagamento or "",
                **precos_congelados(
                    sku=item["sku"], origem=origem,
                    preco_unitario=item.get("preco_unitario"),
                ),
            )
            for item in itens
        ]
