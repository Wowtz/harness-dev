---
description: Medir quanto cada modelo acerta no /mapear, contra um gabarito humano
---

# /avaliar-mapeamento — o modelo de cada tier é escolha medida, não palpite

Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`.

O script é `python .harness/avaliar_mapeamento.py`. Ele só lê e compara: para cada símbolo do gabarito, a classificação que um modelo gravou contra a que o humano decidiu, campo a campo (`classe`, `tier`, `risco`, `ambiguidade`, `impacto`). Destaca **tier abaixo do gabarito**, que é o erro caro: o símbolo cai num modelo mais fraco ou vira determinístico sem leitura. Tier acima só custa dinheiro.

## 1. Gabarito

`.harness/gabarito-mapeamento.jsonl`, dono humano, uma linha por símbolo:

```text
{"simbolo":"<id do catálogo>","hash":"<hash>","classe":"regra","tier":"forte","risco":"alto","ambiguidade":"medio","impacto":"alto","nota":"por que"}
```

- Sem gabarito, rode `python .harness/avaliar_mapeamento.py --sugerir 30` e mostre a saída: é um **rascunho** estratificado por tier, preferindo símbolos que algum modelo já leu, com os valores atuais do plano.
- O rascunho não é gabarito. Quem confirma cada campo é o humano, lendo o código. Você pode ajudar abrindo o `arquivo:linha` de um símbolo e propondo valores, mas cada linha só entra com resposta explícita — é decisão humana, uma pergunta por turno.
- `hash` no gabarito faz a avaliação ignorar classificação de outra versão do corpo.

## 2. Avaliação sem custo: o que os modelos já gravaram

```text
python .harness/avaliar_mapeamento.py
```

Compara o gabarito com o último evento `revisado=true` de cada símbolo no overlay, agrupado por modelo e agente. Não gasta leitura nova. Símbolo que ninguém leu ainda não aparece.

## 3. Avaliação lado a lado (opcional, custa leitura)

Para comparar modelos **nos mesmos símbolos**, despache os analistas do gabarito (por exemplo `mapear-medio` e `mapear-forte`) sobre os símbolos do gabarito, montando o recorte de cada símbolo com `harness_no` (`arquivo:linha`, `hash`). Cada analista grava em `.harness/avaliacao-<modelo>.jsonl` — prefixo `avaliacao-`, **nunca** `eventos-`: envelope `eventos-*` pendente trava o replanejamento, e avaliação nunca é aplicada ao mapa. Depois:

```text
python .harness/avaliar_mapeamento.py --sem-overlay --eventos .harness/avaliacao-haiku.jsonl .harness/avaliacao-sonnet.jsonl
```

Antes de despachar, mostre quantos símbolos e quais analistas, e pergunte se pode gastar a leitura.

## 4. Relatório

Mostre a tabela, a confusão de tier e as divergências. Conclusão sobre trocar o modelo de um tier (em `modelos-mapeamento.json`) é **decisão humana**: apresente o número, o custo e o risco de cada opção e pergunte. Com menos de ~20 símbolos por tier, diga que a amostra é pequena para concluir.
