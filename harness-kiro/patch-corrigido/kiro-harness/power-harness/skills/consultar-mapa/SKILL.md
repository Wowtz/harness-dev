---
name: consultar-mapa
description: Como usar as ferramentas do harness (MCP @harness) antes de abrir qualquer arquivo — preflight, busca de símbolo, detalhe de nó, pendências. Use sempre que a tarefa envolver entender, localizar ou alterar código num repositório com .harness/.
---

# Consultar o mapa antes do código

O repositório tem um mapa local em `.harness/` e um servidor MCP (`@harness`) que responde perguntas sobre ele. Cada chamada custa uma linha; abrir um arquivo custa o arquivo inteiro. Ordem:

1. `harness_preflight` — uma vez por tarefa. Se voltar `obsoleto`, diga o motivo e peça ao humano para rodar o pipeline (`python .harness/extrair.py` → `planejar_mapeamento.py` → `arquitetura.py`); não conclua nada em cima de gerado obsoleto. Se houver envelope pendente, ele vem antes de tudo.
2. `harness_buscar` com 2–6 termos de negócio — o vocabulário expande sinônimos sozinho. Filtre por `kinds` quando souber o papel.
3. `harness_no` para o que a busca apontou — anotação, regras, transversal, saúde, quem chega e para onde sai. Na maioria das dúvidas isto substitui abrir o arquivo.
4. Só então abra código, e só os arquivos:linhas devolvidos.

Regras que não mudam:
- Resultado vazio = "não está no mapa", nunca "não existe". Proponha onde investigar.
- Nó `TRANSVERSAL` não se abre ao trabalhar em quem o atravessa — a anotação é a resposta.
- Símbolo sem anotação: não afirme o que ele faz sem ler.
- `harness_pendentes` diz cobertura e o que falta; regra suspeita ali é prioridade zero.
