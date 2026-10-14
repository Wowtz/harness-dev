---
name: consultar-mapa
description: Consultar o mapa do harness antes de abrir arquivo — preflight, busca de símbolo, detalhe de nó, procedência e pendências. Use sempre que a tarefa envolver entender, localizar ou alterar código num repositório que tenha .harness/, mesmo sem slash command.
---

# Consultar o mapa antes do código

Este repositório tem um mapa local em `.harness/` e um servidor MCP (`harness`) que responde sobre ele. Cada chamada custa uma linha; abrir um arquivo custa o arquivo inteiro. Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`.

Se não houver `.harness/` na raiz, esta skill não se aplica — trabalhe normalmente.

## Ordem

1. `harness_preflight` — uma vez por tarefa. Se voltar obsoleto, declare o limite e peça o pipeline (`extrair.py` → `planejar_mapeamento.py` → `arquitetura.py`); não conclua nada sobre gerado obsoleto. Envelope pendente vem antes de tudo.
2. **Tem porta?** (endpoint, consumer, job, evento) → `harness_fluxo` com a rota ou o símbolo. O roteiro é a lista de `arquivo:linha` em ordem de execução, atravessando o MediatR até o método que trata: é o maior redutor de leitura que existe aqui. Siga-o e pule para o passo 5.
3. Sem porta → `harness_buscar` com 2–6 termos de negócio (o vocabulário expande sinônimos sozinho; `harness_vocabulario` mostra o léxico quando a busca vier vazia). Filtre por `kinds` quando souber o papel.
4. `harness_no` no que casou — anotação, contrato, transversal, saúde, quem chega e para onde sai. Na maioria das dúvidas isto substitui abrir o arquivo.
5. Só então código, e **só as linhas devolvidas**: leitura com início e limite em volta do `arquivo:linha`, nunca o arquivo inteiro sem motivo.
6. `harness_simbolo_plano` antes de afirmar comportamento. Ele devolve a procedência, e ela limita o que você pode dizer.

## Lacuna no roteiro: feche no uso

Passo `fora do mapa` ou `despacha … (handler fora do mapa)` é lacuna. Achou o destino lendo o código e tem prova inequívoca (`arquivo:linha`)? Grave com `harness_curar_aresta` (`autor=agente:<quem>`): a próxima consulta, sua ou de outro agente, já sai ponta a ponta. Dois destinos possíveis ou intenção em jogo: é decisão humana, pergunte antes. A mesma lacuna se repetindo em vários fluxos: `harness_sugerir_padroes` e aprovação humana — uma regra corrige todas.

## Procedência limita a afirmação

- `estado=revisado` é o bucket `lido`: um modelo ou humano leu o corpo. **Não existe `estado=lido`**; procurar por ele não casa nada.
- `herdado` afirma comportamento por hash idêntico, nunca contexto — o mesmo corpo pode ter donos diferentes.
- `estrutural` afirma forma, não comportamento. Exemplar cuja única procedência é estrutural descreve assinatura, e não vira receita sem leitura.
- `pendente` é lacuna de leitura declarada, nunca ausência de regra.

## Duas regras que não se dispensam

**O mapa afirma presença, nunca ausência.** Resultado vazio significa "não está no mapa" — proponha onde investigar; nunca conclua que não existe.

**Não abra o repositório inteiro.** Se a resposta exigir mais de seis arquivos, mostre a lista e o custo, pergunte se amplia ou restringe, e encerre o turno.

Quando a pergunta for de fluxo, receita ou impacto, existem skills próprias: `explicar-fluxo`, `receitas-locais` e `risco-e-impacto`.
