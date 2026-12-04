"""Reparo: devolve a data de competência dos pedidos editados antes da correção.

O EditarPedidoService antigo apagava e recriava os itens, e o
`data_movimentacao` (auto_now_add) virava a data da edição. A data original
continua em `Pedido.criado_em`, então os itens desses pedidos voltam para ela.

- Só toca pedidos reais (não orçamentos) cujos itens estão mais de 5 minutos
  depois da criação do pedido (tolerância para o tempo de gravação).
- Idempotente: depois de aplicada, nenhum pedido satisfaz mais a condição.
- Imprime cada pedido alterado (data antiga -> nova) no log do migrate.
- Não altera quantidade, preço, cliente nem estoque.
"""
from datetime import timedelta

from django.db import migrations
from django.db.models import Min

TOLERANCIA = timedelta(minutes=5)


def reparar(apps, schema_editor):
    Pedido = apps.get_model("main", "Pedido")
    Movimentacao = apps.get_model("main", "Movimentacao")

    pedidos = (
        Pedido.objects.exclude(origem="ORCAMENTO")
        .annotate(primeira=Min("itens__data_movimentacao"))
    )
    for pedido in pedidos:
        if pedido.primeira and pedido.primeira - pedido.criado_em > TOLERANCIA:
            n = Movimentacao.objects.filter(pedido_id=pedido.pk).update(
                data_movimentacao=pedido.criado_em
            )
            print(
                f"\n    Pedido #{pedido.pk}: {n} item(ns) "
                f"{pedido.primeira:%Y-%m-%d %H:%M} -> {pedido.criado_em:%Y-%m-%d %H:%M} (UTC)",
                end="",
            )


class Migration(migrations.Migration):

    dependencies = [
        ("main", "0013_congelar_precos_e_sincronizar_status"),
    ]

    operations = [
        migrations.RunPython(reparar, migrations.RunPython.noop),
    ]
