"""Regressões da auditoria de balanço (nov/2026).

Cada teste reproduz um cenário que gerava número impreciso no estoque, no
faturamento ou no saldo por cliente, e afirma o comportamento correto.

Rode com:
    python manage.py test main.test_regressao_balanco
"""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from main.models import (AjusteSaldoCliente, Categoria, Deposito, Movimentacao,
                         Parceiro, Pedido, Produto, SKU, UnidadeMedida)
from main.views.services import (CalcularSaldoService, EstoqueError,
                                 RegistrarEntradaService, RegistrarProducaoService,
                                 RegistrarSaidaService)
from main.views.services.calcular_saldos_clientes_service import CalcularSaldosClientesService


class BaseBalanco(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user("u", password="x")
        self.client.force_login(self.usuario)
        cat = Categoria.objects.create(nome="C")
        un = UnidadeMedida.objects.create(sigla="UN", nome="Un")
        pa = Produto.objects.create(nome="Caixa", categoria=cat)
        mp = Produto.objects.create(nome="Chapa", categoria=cat, tipo_produto="MATERIA_PRIMA")
        self.sku = SKU.objects.create(produto=pa, codigo="CX1", unidade_medida=un,
                                      preco_custo=D("1"), preco_venda=D("2"))
        self.sku2 = SKU.objects.create(produto=pa, codigo="CX2", unidade_medida=un,
                                       preco_custo=D("1"), preco_venda=D("2"))
        self.mp = SKU.objects.create(produto=mp, codigo="MP1", unidade_medida=un)
        self.dep = Deposito.objects.create(nome="D")
        self.a = Parceiro.objects.create(tipo="CLIENTE", razao_social="A", cnpj_cpf="1")
        self.b = Parceiro.objects.create(tipo="CLIENTE", razao_social="B", cnpj_cpf="2")
        for sku in (self.sku, self.sku2, self.mp):
            RegistrarEntradaService.executar(sku=sku, deposito=self.dep,
                                             quantidade=D("100"), origem="COMPRA")

    def saldo(self, sku):
        return CalcularSaldoService.executar(sku=sku, deposito=self.dep)

    def fin(self, **params):
        return self.client.get(reverse("dashboard"), params).context["financeiro"]

    def venda(self, itens, **kw):
        return RegistrarSaidaService.executar_varios(
            itens=itens, deposito=self.dep, origem="VENDA", parceiro=self.a, **kw)


class EdicaoDePedidoTestCase(BaseBalanco):
    def test_edicao_preserva_itens_de_clientes_adicionais(self):
        itens = self.venda([
            {"sku": self.sku, "quantidade": D("10"), "preco_unitario": D("3")},
            {"sku": self.sku2, "quantidade": D("20"), "preco_unitario": D("3"), "parceiro": self.b},
        ])
        pedido = itens[0].pedido
        self.client.post(reverse("pedido_editar", args=[pedido.pk]), {
            "deposito": self.dep.pk, "parceiro": self.a.pk, "status_pedido": "PENDENTE",
            "sku_1": self.sku.pk, "quantidade_1": "10", "preco_unitario_1": "3",
            "tem_clientes_adicionais": "on", "cliente_ad_1": self.b.pk,
            "sku_1_1": self.sku2.pk, "quantidade_1_1": "20", "preco_unitario_1_1": "3",
        })
        self.assertEqual(pedido.itens.count(), 2)
        self.assertEqual(pedido.itens.get(sku=self.sku2).parceiro, self.b)
        self.assertEqual(self.fin()["faturamento"], D("90"))
        self.assertEqual(self.saldo(self.sku2), D("80"))

    def test_edicao_nao_muda_competencia_nem_custo(self):
        itens = self.venda([{"sku": self.sku, "quantidade": D("10"), "preco_unitario": D("3")}])
        pedido = itens[0].pedido
        velho = timezone.now() - timedelta(days=60)
        Movimentacao.objects.filter(pedido=pedido).update(data_movimentacao=velho)
        SKU.objects.filter(pk=self.sku.pk).update(preco_custo=D("2.5"))
        self.client.post(reverse("pedido_editar", args=[pedido.pk]), {
            "deposito": self.dep.pk, "parceiro": self.a.pk, "status_pedido": "ENTREGUE",
            "sku_1": self.sku.pk, "quantidade_1": "10", "preco_unitario_1": "3",
        })
        self.assertEqual(self.fin(periodo="7")["faturamento"], D("0"))
        item = pedido.itens.get()
        self.assertEqual(item.data_movimentacao, velho)
        self.assertEqual(item.custo_unitario, D("1"))  # custo da venda original

    def test_item_invalido_na_edicao_nao_gera_erro_500(self):
        itens = self.venda([{"sku": self.sku, "quantidade": D("1")}])
        resp = self.client.post(reverse("pedido_editar", args=[itens[0].pedido_id]), {
            "deposito": self.dep.pk, "sku_1": "999999", "quantidade_1": "1",
        })
        self.assertEqual(resp.status_code, 200)


class CanceladoTestCase(BaseBalanco):
    def test_cancelado_sai_do_faturamento_e_da_contagem(self):
        itens = self.venda([{"sku": self.sku, "quantidade": D("10"), "preco_unitario": D("3")}])
        self.client.post(reverse("pedidos_status_em_lote"),
                         {"pedido_ids": [itens[0].pedido_id], "status_pedido": "CANCELADO"})
        fin = self.fin()
        self.assertEqual(fin["faturamento"], D("0"))
        self.assertEqual(fin["num_pedidos"], 0)


class OrigemTestCase(BaseBalanco):
    def test_saida_nao_aceita_origem_orcamento(self):
        self.client.post(reverse("movimentacao_saida"), {
            "sku": self.sku.pk, "deposito": self.dep.pk, "quantidade": "30", "origem": "ORCAMENTO"})
        self.assertEqual(self.saldo(self.sku), D("100"))
        self.assertFalse(Pedido.objects.exists())

    def test_entrada_nao_aceita_origem_producao(self):
        self.client.post(reverse("movimentacao_entrada"), {
            "sku": self.sku.pk, "deposito": self.dep.pk, "quantidade": "40",
            "origem": "PRODUCAO", "parceiro": self.a.pk})
        self.assertEqual(self.saldo(self.sku), D("100"))
        with self.assertRaises(EstoqueError):
            RegistrarEntradaService.executar(sku=self.sku, deposito=self.dep,
                                             quantidade=D("1"), origem="VENDA")


class ExclusaoTestCase(BaseBalanco):
    def test_exclusao_que_deixaria_saldo_negativo_e_bloqueada(self):
        RegistrarSaidaService.executar(sku=self.mp, deposito=self.dep, quantidade=D("90"), origem="PERDA")
        entrada = Movimentacao.objects.get(sku=self.mp, tipo="ENTRADA")
        self.client.post(reverse("movimentacao_delete", args=[entrada.pk]))
        self.assertTrue(Movimentacao.objects.filter(pk=entrada.pk).exists())
        self.assertEqual(self.saldo(self.mp), D("10"))

    def test_producao_ja_vendida_nao_pode_ser_excluida(self):
        par = RegistrarProducaoService.executar(
            materia_prima=self.mp, quantidade_materia_prima=D("10"),
            produto_acabado=self.sku, quantidade_produzida=D("50"), deposito=self.dep)
        self.venda([{"sku": self.sku, "quantidade": D("140")}])
        self.client.post(reverse("movimentacao_delete", args=[par["entrada"].pk]))
        self.assertTrue(Movimentacao.objects.filter(pk=par["entrada"].pk).exists())

    def test_excluir_linha_remove_so_o_item(self):
        itens = self.venda([
            {"sku": self.sku, "quantidade": D("10"), "preco_unitario": D("3")},
            {"sku": self.sku2, "quantidade": D("10"), "preco_unitario": D("3")},
        ])
        self.client.post(reverse("movimentacao_delete", args=[itens[0].pk]))
        self.assertEqual(Movimentacao.objects.filter(tipo="SAIDA").count(), 1)
        self.assertTrue(Pedido.objects.filter(pk=itens[0].pedido_id).exists())
        self.assertEqual(self.fin()["faturamento"], D("30"))
        self.client.post(reverse("movimentacao_delete", args=[itens[1].pk]))
        self.assertFalse(Pedido.objects.exists())


class PrecoTestCase(BaseBalanco):
    def test_reajuste_do_sku_nao_reescreve_o_passado(self):
        RegistrarSaidaService.executar(sku=self.sku, deposito=self.dep,
                                       quantidade=D("10"), origem="VENDA")
        SKU.objects.filter(pk=self.sku.pk).update(preco_venda=D("5"), preco_custo=D("4"))
        fin = self.fin()
        self.assertEqual(fin["faturamento"], D("20"))
        self.assertEqual(fin["lucro"], D("10"))

    def test_preco_zero_e_bonificacao(self):
        self.client.post(reverse("movimentacao_saida"), {
            "sku": self.sku.pk, "deposito": self.dep.pk, "quantidade": "5",
            "origem": "VENDA", "preco_unitario": "0"})
        self.assertEqual(Movimentacao.objects.get(tipo="SAIDA").preco_unitario, D("0"))
        self.assertEqual(self.fin()["faturamento"], D("0"))

    def test_lucro_faturado_respeita_filtro_de_sku(self):
        itens = self.venda([
            {"sku": self.sku, "quantidade": D("10"), "preco_unitario": D("3")},
            {"sku": self.sku2, "quantidade": D("10"), "preco_unitario": D("3")},
        ])
        self.client.post(reverse("pedidos_status_em_lote"),
                         {"pedido_ids": [itens[0].pedido_id], "status_pedido": "FATURADO"})
        fin = self.fin(sku=self.sku.pk)
        self.assertEqual(fin["lucro"], D("20"))
        self.assertEqual(fin["lucro_faturado"], D("20"))


class SaldoClienteTestCase(BaseBalanco):
    def setUp(self):
        super().setUp()
        RegistrarProducaoService.executar(
            materia_prima=self.mp, quantidade_materia_prima=D("10"),
            produto_acabado=self.sku, quantidade_produzida=D("50"),
            deposito=self.dep, parceiro=self.a)

    def destinado(self, **kw):
        return CalcularSaldosClientesService.saldo_atual(
            parceiro_id=self.a.pk, sku_id=self.sku.pk, **kw)

    def test_ajuste_global_vale_com_e_sem_filtro_de_deposito(self):
        AjusteSaldoCliente.objects.create(parceiro=self.a, sku=self.sku, delta=D("-20"))
        self.assertEqual(self.destinado(), D("30"))
        self.assertEqual(self.destinado(deposito_id=self.dep.pk), D("30"))

    def test_venda_comum_nao_abate_reservada_abate_e_cancelada_devolve(self):
        self.venda([{"sku": self.sku, "quantidade": D("10")}])
        self.assertEqual(self.destinado(), D("50"))
        itens = self.venda([{"sku": self.sku, "quantidade": D("30")}], reservado=True)
        self.assertEqual(self.destinado(), D("20"))
        self.client.post(reverse("pedidos_status_em_lote"),
                         {"pedido_ids": [itens[0].pedido_id], "status_pedido": "CANCELADO"})
        self.assertEqual(self.destinado(), D("50"))


class ApiTestCase(BaseBalanco):
    def test_listagem_da_api_nao_traz_itens_de_orcamento(self):
        from rest_framework.test import APIClient
        api = APIClient()
        api.force_authenticate(self.usuario)
        api.post("/api/movimentacoes/orcamento/", {
            "sku": self.sku.pk, "deposito": self.dep.pk, "quantidade": "4"}, format="json")
        tipos = {m["tipo"] for m in api.get("/api/movimentacoes/").json()}
        self.assertNotIn("ORCAMENTO", tipos)

    def test_api_saida_rejeita_origem_de_entrada(self):
        from rest_framework.test import APIClient
        api = APIClient()
        api.force_authenticate(self.usuario)
        resp = api.post("/api/movimentacoes/saida/", {
            "sku": self.sku.pk, "deposito": self.dep.pk, "quantidade": "1",
            "origem": "ORCAMENTO"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.saldo(self.sku), D("100"))
