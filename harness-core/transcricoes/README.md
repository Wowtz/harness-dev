# Transcrições de reunião

Deixe aqui a transcrição bruta de cada reunião técnica: `<slug>.md`. Depois rode `/transcricao-contexto <arquivo>`.

Esta pasta é **fonte humana**, como `anotacoes.md`. O instalador a preserva; nenhum comando a reescreve, resume ou "limpa". Corrigir a fonte apaga a evidência que sustenta a citação.

## Por que a transcrição entra separada do mapa

O parser vê estrutura e chamada. Reunião registra intenção, história e vocabulário — justamente o que falta. Mas fala não é código:

- o código é o oráculo do que **existe**;
- a transcrição é evidência do que se **pretendia**, e pode estar errada, desatualizada ou fora de contexto.

Por isso o que sai de uma transcrição entra marcado `[transcricao]`, com citação âncora e símbolo do catálogo. Nunca vira `[humano]` sem ratificação explícita, nunca vira `[lido]` e nunca produz evento em `mapa-semantico.jsonl`: `revisado=true` significa corpo lido.

## Formato

Texto corrido serve. Ajuda muito, e não é obrigatório:

- marcar quem falou (`Ana:`, `João:`);
- manter marca de tempo (`[00:12:30]`);
- manter a ordem original.

A âncora citada nas anotações é `<arquivo>#<bloco>`, onde o bloco é a posição na ordem de leitura. Reordenar ou reescrever o arquivo depois quebra as citações já gravadas.

## Divergência é resultado útil

Quando a fala contradiz o código, o comando não corrige nada: publica os dois lados com arquivo:linha e encaminha para `/reuso`. Divergência entre o que o time acredita e o que roda em produção é o achado mais valioso desta pasta.
