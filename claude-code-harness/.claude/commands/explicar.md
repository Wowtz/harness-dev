---
description: Como funciona X, so leitura
---

# /explicar — "como funciona X?" (só leitura; não escreve código)

Entrada: pergunta de negócio. Saída: sequência de nós, regras, contrato, saída e limites. Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`.

## Antes de tudo
Execute o preflight comum antes de confiar em catálogo, deriva ou arquitetura. Se existir `arquitetura.md` da geração local completa atual, leia somente identidade, idioma e patterns. Cite o contexto em uma linha; não redescubra. Decisão arquitetural já respondida vale. `STALE`/`REMOVIDO` ou decisão local relevante da qual a explicação dependa não pode ser escondida em nota: aplique o portão humano.

Topologia e saúde são opcionais. Topologia só pode ser usada como o par indivisível `topologia-repos.json` + `topologia-repos.md`, com JSON `schema_version=2` e geração local completa `{id, origem, head, dirty, catalogo_hash}` atual; o Markdown é resumo derivado. Saúde só vale quando seu JSON corresponde à geração completa atual e o Markdown é resumo. Saúde obsoleta vira `sem dados` e nunca prova causa. Par topológico ausente, parcial ou obsoleto não sustenta ownership, fronteira ou direção.

## Via de consulta: MCP primeiro
As ferramentas MCP do harness (`harness_preflight`, `harness_buscar`, `harness_no`, `harness_fluxo`, `harness_regras`, `harness_vocabulario`, `harness_transversais`, `harness_impacto`) são a **primeira via**: recortam o mapa no servidor e devolvem só o trecho, com `arquivo:linha` e `hash` para você conferir sem abrir arquivo. `catalogo.md` tem 3,0 MB e `plano-mapeamento.md` 5,9 MB — grepar Markdown paga esse tamanho em token para produzir um recorte que o Python já faz de graça.

Alternativa declarada: quando a MCP do harness não estiver na sessão, diga isso em uma linha e caia para o grep nos Markdown gerados. É o mesmo mapa; muda só o preço.

## Procedimento
1. Extraia termos e expanda com `harness_vocabulario` (alternativa: `vocabulario.md`).
2. Ache a porta com `harness_buscar` (`kinds=endpoint,mensageria`) e abra o nó com `harness_no`; o fluxo vem de `harness_fluxo`, que já prefere o curado de `fluxos-e2e.md` ao esqueleto gerado. Regras e anotações vêm de `harness_regras` e `harness_no` antes do código. Alternativa: grep no catálogo e leitura direta de `fluxos-e2e.md`.
3. Quando precisar de mais profundidade do que `harness_fluxo` devolve, rode `python .harness/extrair.py --fluxo "<VERBO /rota>" --profundidade 4` ou símbolo.
4. Abra arquivos na ordem e linhas indicadas, máximo 8. Para ultrapassar, mostre os próximos arquivos e pergunte se amplia, restringe ou recebe resposta parcial; encerre o turno.
5. `chama?`, `(otimista)`, `[inferido]`, `suspeito`, hipótese ou fora-do-mapa: tente confirmação técnica limitada. Se a explicação depender de intenção irredutível, apresente hipóteses com evidência, faça uma pergunta e pare antes de afirmar conclusão.
6. Fronteira de repo: consulte o par topológico schema 2 atual. HTTP recebe direção somente quando uma chamada e um endpoint estão ligados por evidência estruturada, com rota e verbo comprovados nos dois lados. Mensageria recebe direção somente quando `publica-em` e `consome-de` comprovam os dois lados do mesmo canal. Literal isolado prova no máximo participação/candidato e permanece `direcao=nao-comprovada`. Se achar outro lado, aponte repo/símbolo e a evidência; relação sem direção deve ser declarada assim.
7. Um lado só, federação ausente/parcial/obsoleta ou direção não comprovada é limite. Se isso for necessário para responder, pergunte se deve federar, continuar no outro repo ou limitar a resposta, e pare.

## Formato
```text
## <pergunta>
Entrada: VERBO /rota ou tópico — objeto
Sequência: nós com arquivo:linha
Regras: [lido] / [igual a X] / [estrutural] / [transcricao] / [inferido] / [humano]
Saída: objeto ou efeito
Fronteira: ownership e direção comprovada | relação sem direção | não avaliada
Fora do mapa: limite e próximo passo
Confiança: alta | media | baixa — motivo
```

Não descreva passo não lido sem marcá-lo. Nunca diga que algo não existe; diga "não está no mapa". Não invente direção.

### Marcadores de procedência

Cada marcador diz quanto pode ser afirmado. O plano publica a procedência de cada símbolo em `estado`; use-a, não presuma leitura. Consulte-a por `harness_simbolo_plano <simbolo>`, que devolve `estado`, `tier`, `piso_tier` e evidências, ou `harness_cobertura` para os buckets do repositório inteiro.

Atenção ao vocabulário, que tem dois níveis: o **bucket de cobertura** chama-se `lido`, e o **campo do item** que o produz chama-se `estado=revisado`. São o mesmo fato com dois nomes. Não existe `estado=lido` em item nenhum: quem procurar por ele não casa nada e pode concluir que não houve leitura.

| marcador | vem de | autoriza afirmar | não autoriza |
|---|---|---|---|
| `[lido]` | `estado=revisado` (corpo lido por modelo; bucket `lido` da cobertura) | comportamento e regra | — |
| `[humano]` | anotação/regra curada | comportamento, regra e intenção | — |
| `[igual a X]` | `estado=herdado`, campo `herdado_de` | comportamento, porque o hash do corpo é idêntico ao do exemplar `X` | contexto próprio: dono, chamador e finalidade podem ser outros |
| `[estrutural]` | `estado=estrutural` | forma e contrato: tipo, opcionalidade, default, decorators | qualquer comportamento, validação ou regra |
| `[transcricao]` | fala de reunião via `/transcricao-contexto`, com citação âncora | que aquilo **foi dito**, por quem e quando | que seja a regra vigente, enquanto não houver ratificação |
| `[inferido]` | dedução do agente | nada por si; é hipótese | conclusão |

`[transcricao]` é diferente dos dois anteriores: prova que a afirmação foi feita em reunião, não que ela vale hoje. Se a explicação depender dela como regra vigente, apresente a fala com a âncora e aplique o portão humano; se o código contradisser, mostre os dois lados e não escolha por conta própria.

`[igual a X]` e `[estrutural]` **não** são decisões abertas e não acionam o portão humano: são fatos determinísticos do parser. Mas eles limitam a resposta. Se a pergunta depende de regra de negócio e o símbolo no caminho só tem `[estrutural]`, isso é lacuna de leitura, não ausência de regra: aponte o símbolo, diga que o corpo não foi lido e ofereça `/mapear` ou leitura pontual dentro do limite de 8 arquivos.

Ao usar `[igual a X]`, cite `X` pelo nome. É o que permite ao leitor conferir a fonte, e é também o que expõe duplicação: N cópias do mesmo corpo são N lugares para corrigir o mesmo bug.

## Gravações opcionais — separadas
Depois da explicação, se encontrou regra nova, faça uma única pergunta: "gravo estas N regras em regras.md?" e encerre. Após resposta e eventual gravação, se o fluxo também for novo, faça em outro turno a pergunta de gravação do fluxo. Nunca agrupe aprovações e nunca grave com silêncio ou aprovação genérica.

Resposta humana a hipótese pode ser oferecida para gravação no fluxo como `[humano]`; essa oferta é uma nova pergunta, em novo turno.

Telemetria: `data | explicar: <pergunta> | arquivos abertos: N | perguntas a pessoas: N`.
