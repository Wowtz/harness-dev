---
name: consultar-mapa
description: Como usar as ferramentas do harness (power @harness) antes de abrir qualquer arquivo — preflight, fluxo de uma porta, busca, detalhe de nó, lacunas. Use sempre que a tarefa envolver entender, localizar ou alterar código num repositório com .harness/.
---

# Consultar o mapa antes do código

O repositório tem um mapa local em `.harness/` e as ferramentas `harness_*` deste power respondem sobre ele. Cada chamada custa algumas dezenas de linhas; abrir um arquivo custa o arquivo inteiro. Ordem:

1. `harness_preflight` sem argumentos — uma vez por tarefa. Ele descobre o repositório pela pasta aberta. Se responder "não sei qual repositório usar", chame `harness_usar(raiz=<pasta raiz do workspace>)` uma vez e repita. Nunca troque a ferramenta por ler `catalogo.md` à mão. Se voltar `obsoleto`, diga o motivo e peça o pipeline (`python .harness/extrair.py` → `planejar_mapeamento.py` → `arquitetura.py`). Envelope pendente vem antes de tudo.
2. **Tem porta?** (endpoint, consumer, job, evento) → `harness_fluxo` com a rota ou o símbolo: o roteiro de `arquivo:linha` em ordem de execução, atravessando o MediatR até o método que trata. Siga-o e pule para o passo 5.
3. Sem porta → `harness_buscar` com 2–6 termos de negócio (o vocabulário expande sinônimos). Filtre por `kinds` quando souber o papel.
4. `harness_no` no que casou — anotação, regras, transversal, saúde, quem chega e para onde sai. Na maioria das dúvidas isto substitui abrir o arquivo.
5. Só então código, e **só as linhas devolvidas**, numa faixa em volta do `arquivo:linha`.

Lacuna no roteiro (`fora do mapa`, `handler fora do mapa`): achou o destino lendo o código, com prova `arquivo:linha` → `harness_curar_aresta` (`autor=agente:<quem>`), e a próxima consulta já sai ponta a ponta. Dois destinos possíveis ou intenção em jogo → pergunte ao humano antes. A mesma lacuna se repetindo → `harness_sugerir_padroes` e aprovação humana.

Regras que não mudam:
- Resultado vazio = "não está no mapa", nunca "não existe". Proponha onde investigar.
- Nó `TRANSVERSAL` não se abre ao trabalhar em quem o atravessa — a anotação é a resposta.
- Símbolo sem anotação: não afirme o que ele faz sem ler.
- `harness_pendentes` diz cobertura e o que falta; regra suspeita ali é prioridade zero.
