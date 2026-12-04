"""Auditoria SOMENTE LEITURA da consistência do estoque e do faturamento.

Uso:
    python manage.py auditar_dados

Não altera nada no banco. Lista os registros que indicam número impreciso,
para corrigir manualmente (ou com ajustes) depois de validar com o cliente.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Count, Min

from main.models import Movimentacao, Pedido
from main.models.movimentacao import ORIGENS_ENTRADA, ORIGENS_SAIDA

ENTRADAS = ("ENTRADA", "AJUSTE_POSITIVO")
SAIDAS = ("SAIDA", "AJUSTE_NEGATIVO")


class Command(BaseCommand):
    help = "Auditoria somente leitura de inconsistências de estoque/faturamento."

    def secao(self, titulo, linhas):
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n== {titulo} ({len(linhas)})"))
        for linha in linhas[:50]:
            self.stdout.write(f"  {linha}")
        if len(linhas) > 50:
            self.stdout.write(f"  ... e mais {len(linhas) - 50}")

    def handle(self, *args, **opts):
        movs = Movimentacao.objects.exclude(tipo="ORCAMENTO").select_related("sku", "deposito")

        saldos = defaultdict(Decimal)
        for m in movs:
            sinal = 1 if m.tipo in ENTRADAS else -1 if m.tipo in SAIDAS else 0
            saldos[(str(m.sku), str(m.deposito))] += sinal * m.quantidade
        self.secao("Saldos negativos (SKU / depósito)",
                   [f"{s} / {d}: {v}" for (s, d), v in saldos.items() if v < 0])

        self.secao("Pedidos editados (itens com data posterior à criação do pedido)", [
            f"Pedido #{p.pk}: criado {p.criado_em:%d/%m/%Y %H:%M}, itens a partir de {p.primeira:%d/%m/%Y %H:%M}"
            for p in Pedido.objects.exclude(origem="ORCAMENTO").annotate(primeira=Min("itens__data_movimentacao"))
            if p.primeira and p.primeira - p.criado_em > timedelta(minutes=5)
        ])

        divergentes = []
        for p in Pedido.objects.exclude(origem="ORCAMENTO"):
            status_itens = set(p.itens.values_list("status_pedido", flat=True))
            if status_itens and status_itens != {p.status_pedido}:
                divergentes.append(f"Pedido #{p.pk}: pedido={p.status_pedido} itens={sorted(map(str, status_itens))}")
        self.secao("Status do pedido diferente do status dos itens", divergentes)

        self.secao("Pedidos marcados como orçamento com itens que movimentam estoque", [
            f"Pedido #{p.pk}" for p in Pedido.objects.filter(origem="ORCAMENTO", itens__tipo__in=SAIDAS + ENTRADAS).distinct()
        ])

        self.secao("Entradas com origem não permitida (fora de produção)", [
            f"Mov #{m.pk} {m.sku} origem={m.origem} qtd={m.quantidade}"
            for m in Movimentacao.objects.filter(tipo="ENTRADA").exclude(origem__in=ORIGENS_ENTRADA)
            .exclude(origem="PRODUCAO", movimentacao_origem__isnull=False).select_related("sku")
        ])
        self.secao("Saídas com origem não permitida (fora de produção)", [
            f"Mov #{m.pk} {m.sku} origem={m.origem} qtd={m.quantidade}"
            for m in Movimentacao.objects.filter(tipo="SAIDA").exclude(origem__in=ORIGENS_SAIDA)
            .exclude(origem="PRODUCAO").select_related("sku")
        ])

        self.secao("Produções sem par (entrada sem saída de MP ou vice-versa)", [
            f"Mov #{m.pk} {m.tipo} {m.sku}" for m in Movimentacao.objects.filter(origem="PRODUCAO")
            .select_related("sku")
            if (m.tipo == "ENTRADA" and not m.movimentacao_origem_id)
            or (m.tipo == "SAIDA" and not m.estornos.exists())
        ])

        self.secao("Vendas sem preço ou sem custo congelado (lucro depende do cadastro atual)", [
            f"Mov #{m.pk} {m.sku} preço={m.preco_unitario} custo={m.custo_unitario}"
            for m in Movimentacao.objects.filter(tipo="SAIDA", origem="VENDA").select_related("sku")
            if m.preco_unitario is None or m.custo_unitario is None
        ])

        self.secao("Pedidos multi-cliente (conferir se foram editados antes da correção)", [
            f"Pedido #{p.pk}: {p.n} clientes" for p in Pedido.objects.exclude(origem="ORCAMENTO")
            .annotate(n=Count("itens__parceiro", distinct=True)).filter(n__gt=1)
        ])
        self.stdout.write("\nAuditoria concluída (nenhum dado foi alterado).")
