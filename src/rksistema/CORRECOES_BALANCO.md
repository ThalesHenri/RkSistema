# Correções de balanço (auditoria nov/2026)

## Deploy

```bash
cp db.sqlite3 db.sqlite3.bkp-$(date +%F)      # 1. backup
python manage.py migrate                       # 2. 0012 (custo_unitario) + 0013 (backfill) + 0014 (reparo de datas)
python manage.py auditar_dados                 # 3. relatório somente leitura
python manage.py test main                     # 4. suíte
```

A migração `0013` grava em cada saída o custo **atual** do SKU (não existe histórico de
custo no banco) e, nas vendas sem preço negociado, o preço de tabela **atual**: os
números de hoje não mudam, mas deixam de mudar quando o SKU for reajustado. Ela também
copia para `Pedido.status_pedido` o status dos itens quando todos concordam.

A migração `0014` devolve a data original (`Pedido.criado_em`) aos itens dos pedidos
editados antes da correção (em produção: 17 pedidos, R$ 26.495; o #42, R$ 740, volta de
novembro para setembro). É idempotente e imprime cada pedido alterado.

Vendas sem custo congelado (ex.: Chapa 600X600 sem `preco_custo`) usam o custo do SKU
como fallback: basta o cliente cadastrar o custo no SKU para o lucro dessas vendas ser
corrigido. Preços de itens (ex.: pedido #118 com R$ 0,00) podem ser corrigidos pela
edição do pedido, que agora preserva a data e o custo originais.

## O que mudou

| # | Problema | Correção |
|---|---|---|
| 1 | Editar pedido multi-cliente apagava os itens dos clientes adicionais | `_itens_pedido_post` lê os blocos `cliente_ad_B`/`sku_B_N` e o cliente de cada item |
| 2 | Edição mudava a data de competência (receita migrava de período) | Itens recriados herdam `data_movimentacao` e `custo_unitario` originais |
| 3 | Pedido CANCELADO continuava no faturamento | Excluído do faturamento, do nº de pedidos e do saldo destinado; o **estoque não volta sozinho** (devolução = entrada explícita) |
| 4 | Origem livre (saída como ORCAMENTO, entrada como PRODUCAO…) | Origens restritas em forms, serializers **e services** (`ORIGENS_ENTRADA`/`ORIGENS_SAIDA`) |
| 5 | Exclusão deixava saldo negativo | Exclusão validada; bloqueada com mensagem se algum SKU/depósito ficaria < 0 |
| 6 | Excluir uma linha apagava o pedido inteiro | Remove só o item (produção continua em par); pedido vazio é removido |
| 7 | Lucro/receita usavam preço e custo **atuais** do SKU | `Movimentacao.custo_unitario` + `preco_unitario` congelados na venda |
| 8 | Preço R$ 0,00 virava preço de tabela | `is not None` em vez de `or None` |
| 9 | `lucro_faturado` ignorava filtros; nº de pedidos usava outra data | Tudo sai da mesma base de itens (filtros + período + sem cancelados) |
| 10 | Saldo por cliente mudava com o filtro de depósito | Ajuste sem depósito é global e vale em qualquer visão |
| 11 | Saldo destinado ao cliente | Mantida a regra do "reservar" (só pedidos reservados abatem); cancelados deixam de abater |
| 12 | Orçamento gravava só o 1º item; API de orçamento inexistente; API listava itens de orçamento | Orçamento usa a tela de saída (multi-item/multi-cliente); `POST /api/movimentacoes/orcamento/` e `/{id}/efetivar/`; listagem exclui ORCAMENTO |
| 13 | `TIME_ZONE='UTC'`: vendas após 21h caíam no dia seguinte | `America/Recife`; PDFs usam `timezone.localtime` |

## Testes

- `main/test_regressao_balanco.py` — 16 regressões, uma por cenário acima.
- Testes existentes ajustados onde a regra de negócio mudou de propósito
  (preço congelado, competência pela data do item).
- Pendente, fora do escopo de balanço: `test_pdf_unico_traz_os_dois_clientes`
  (cabeçalho "Dados dos clientes" no PDF multi-cliente — layout, os totais estão certos).

## Não feito (decisão consciente)

- `select_for_update` na validação de saldo: no SQLite o lock de escrita já serializa;
  obrigatório se migrar para Postgres.
- Frete continua como SKU (decisão do cliente). Ele exige uma entrada de estoque
  fictícia e entra no faturamento com custo 0, o que infla a margem.
