"""Backfill do snapshot de preço/custo e sincronização de status.

1. `custo_unitario` das saídas existentes recebe o `preco_custo` ATUAL do SKU.
   Não existe histórico de custo no banco, então este é o melhor valor
   disponível; a partir daqui o custo fica congelado e reajustes do SKU não
   reescrevem mais o lucro passado.
2. Vendas sem `preco_unitario` recebem o `preco_venda` ATUAL do SKU (é o
   mesmo valor que o Dashboard já exibia por fallback; nada muda hoje, mas
   deixa de mudar quando o SKU for reajustado).
3. `Pedido.status_pedido` passa a refletir o status dos itens quando todos os
   itens concordam (o status exibido na tela sempre foi o dos itens).
"""

from django.db import migrations


def forward(apps, schema_editor):
    Movimentacao = apps.get_model("main", "Movimentacao")
    Pedido = apps.get_model("main", "Pedido")

    for mov in Movimentacao.objects.filter(
        tipo="SAIDA", custo_unitario__isnull=True
    ).select_related("sku"):
        if mov.sku.preco_custo is not None:
            mov.custo_unitario = mov.sku.preco_custo
            mov.save(update_fields=["custo_unitario"])

    for mov in Movimentacao.objects.filter(
        tipo="SAIDA", origem="VENDA", preco_unitario__isnull=True
    ).select_related("sku"):
        if mov.sku.preco_venda is not None:
            mov.preco_unitario = mov.sku.preco_venda
            mov.save(update_fields=["preco_unitario"])

    for pedido in Pedido.objects.exclude(origem="ORCAMENTO"):
        status = set(
            Movimentacao.objects.filter(pedido_id=pedido.pk)
            .values_list("status_pedido", flat=True)
        )
        if len(status) == 1:
            unico = status.pop()
            if unico != pedido.status_pedido:
                pedido.status_pedido = unico
                pedido.save(update_fields=["status_pedido"])


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0012_movimentacao_custo_unitario"),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop),
    ]
