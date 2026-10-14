# Vocabulário (léxico hierárquico eixo:valor)

Regra de canonização: um termo entra só se alguma task algum dia vai DISCRIMINAR por ele.
Sinônimo colapsa no valor canônico; o agente busca pelo canônico e por todos os sinônimos.
Este é o único arquivo do harness que quebra sem barulho. Tem dono: quem instalou.

## dominio  (o quê)
- ordem — sinônimos: order, pedido, boleta
- posicao — sinônimos: position, custodia, saldo
- ativo — sinônimos: asset, papel, titulo, ticker
- investidor — sinônimos: investor, cliente, conta, participante
- liquidacao — sinônimos: settlement, baixa, quitacao

## acao  (o que faz com)
- criar — sinônimos: create, insert, registrar, cadastrar
- consultar — sinônimos: get, find, buscar, listar, obter
- atualizar — sinônimos: update, alterar, editar
- cancelar — sinônimos: cancel, estornar, remover, delete

## integracao  (por onde fala)
- http — sinônimos: rest, endpoint, api, controller
- mensageria — sinônimos: topic, queue, fila, evento, kafka, sqs, sns, rabbit
- banco — sinônimos: repository, dbcontext, sql, tabela

## camada
- borda — controller, component, page
- aplicacao — service, usecase, handler
- infra — repository, client, adapter, bus

## resiliencia  (só se existir política nomeada)
- retry
- circuit-breaker
- idempotencia

(adicione eixos à medida que uma task discriminar por eles — não antes)
