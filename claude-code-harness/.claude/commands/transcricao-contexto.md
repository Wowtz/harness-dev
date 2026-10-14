---
description: Transcricao de reuniao vira candidato rastreavel
---

# /transcricao-contexto — transcrição de reunião vira candidato rastreável, não verdade

Entrada: uma transcrição de reunião técnica. Saída: candidatos de anotação, regra, fluxo e vocabulário marcados `[transcricao]` com citação âncora, mais a lista de divergências entre o que foi dito e o que o código faz. Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`.

```text
/transcricao-contexto <arquivo>
/transcricao-contexto --slug <slug> <arquivo>
```

Sem `--slug`, a análise é avulsa. Com `--slug`, ela é confrontada com o dossiê e o resultado é oferecido como complemento, nunca aplicado sozinho.

## O que este comando é e o que não é

Reunião registra **intenção, história e vocabulário** — coisas que o parser não vê. Isso é valioso e é exatamente o que falta no mapa. Mas fala não é código:

- o código é o oráculo do que **existe**;
- a transcrição é evidência do que se **pretendia**, e pode estar errada, desatualizada ou fora de contexto;
- quando os dois divergem, nada é sobrescrito.

Este comando não lê corpo de símbolo para classificar, não emite evento de overlay e **nunca** escreve em `mapa-semantico.jsonl`. `revisado=true` significa corpo lido; transcrição não é leitura de corpo. Se a fala indicar que um símbolo precisa ser lido, a saída é uma indicação para `/mapear`, não um evento.

## As quatro guardas

Nenhum candidato existe sem passar pelas quatro.

1. **Procedência própria.** Todo item proposto entra marcado `[transcricao]`. Nunca `[humano]`, nunca `[lido]`. `[humano]` só depois de ratificação explícita nos termos do portão abaixo, e a ratificação troca a marca, não some com a citação.
2. **Ancoragem dupla.** Cada candidato cita, na mesma linha, a âncora na transcrição (`<arquivo>#<bloco>`, quem falou quando houver, e trecho verbatim de até 120 caracteres) **e** o símbolo qualificado do catálogo. Sem os dois lados, o item não é candidato: vira termo em `vocabulario-pendente.md` ou `fora-do-mapa` declarado.
3. **Teto de leitura.** A transcrição é casada contra o mapa pela MCP do harness — `harness_buscar` para achar o nó, `harness_vocabulario` para os sinônimos, `harness_no` para o que já se sabe dele, `harness_regras` para confrontar a fala com regra catalogada; sem a MCP na sessão, declare isso em uma linha e case por busca de texto em `catalogo.md` e `vocabulario.md`. Só os nós casados são abertos, no máximo **8 arquivos**, e só quando a fala acrescenta ou contradiz. Transcrição é lida em blocos de até 30.000 caracteres, no máximo 120.000 por invocação. Estourando o teto, processe os blocos que couberem e diga exatamente onde parou, oferecendo continuar em outra invocação. Nunca truncar em silêncio, nunca varrer o repositório.
4. **Divergência não vira verdade.** Fala que contradiz o código não corrige nem anotação nem plano: é publicada como divergência, com os dois lados e arquivo:linha, e encaminhada a `/reuso`. Se houver `--slug`, encaminhe `/reuso --continuar <slug>`.

## Preparação

1. Execute o preflight comum. Envelope pendente ou `eventos-orfaos.md` presente é prioridade zero: resolva antes, conforme `mapear.md`.
2. A transcrição precisa morar em `.harness/transcricoes/`. Se o caminho informado estiver fora, copie para lá preservando o nome, informe o destino e siga: é escrita dentro da área permitida e a citação só é reproduzível depois se o arquivo estiver versionado com o harness local.
3. Numere os blocos da transcrição de forma estável (`#1`, `#2`, ...) por ordem de leitura. A âncora precisa continuar válida na próxima sessão.
4. Não reescreva, não resuma e não "limpe" a transcrição. Ela é fonte; corrigir a fonte apaga a evidência.

## Classificação de cada afirmação

Para cada afirmação técnica da transcrição, produza exatamente uma classe:

| classe | quando | o que fazer |
|---|---|---|
| `confirma` | o mapa já afirma o mesmo | não proponha escrita; cite como reforço |
| `acrescenta` | o símbolo existe no mapa e não tem anotação/regra que cubra a fala | candidato `[transcricao]` com ancoragem dupla |
| `divergente` | mapa ou código dizem outra coisa | divergência; nunca escrita direta |
| `fora-do-mapa` | nenhum símbolo casado | termo para `vocabulario-pendente.md`; nunca invente símbolo, rota, tópico ou fila |

Nome de rota, verbo, tópico, fila e forma de objeto vêm do catálogo ou do código aberto, nunca da fala. Fala é evidência de intenção, não de contrato.

## Modelos

Sonnet faz o trabalho: casa termos, classifica afirmações, monta candidatos e detecta divergência. Opus entra **somente** por escalonamento explícito do Sonnet, com `escalonado_por_modelo=claude-sonnet-5` e `motivo_escalonamento`, e só para contradição irredutível entre duas leituras legítimas da mesma fala. Tamanho, erro, tempo ou indisponibilidade nunca acionam Opus.

## Formato da devolução

```text
## transcrição: <arquivo> · blocos <lidos>/<total> · arquivos abertos <n>/8
Confirma (N): símbolo — âncora
Acrescenta (N): símbolo — candidato — âncora
Divergente (N): símbolo — fala × código (arquivo:linha) — âncora
Fora do mapa (N): termo — âncora — onde investigar
Vocabulário (N): termo de negócio → termo de código candidato
Limite: onde parou e por quê
```

Números primeiro, prosa depois. Se `blocos lidos < total`, isso aparece na primeira linha, não em nota de pé.

## Portões de gravação — um por turno

Nada é gravado antes de resposta explícita. Cada bloco abaixo é **uma** pergunta, e o turno encerra depois dela.

1. **Anotações e regras.** "Gravo estes N candidatos em `anotacoes.md` e `regras.md` com a marca `[transcricao]` e a citação?" Cada linha gravada mantém marca e âncora.
2. **Vocabulário.** Em outro turno: "Gravo estes N termos em `vocabulario-pendente.md`?"
3. **Fluxo.** Em outro turno, se a fala descreveu processo ponta a ponta que o mapa não tem: "Gravo este esqueleto em `fluxos-e2e.md` com `confianca: gerado` e a citação?" Transcrição nunca produz `confianca: lido`.
4. **Ratificação.** Somente quando o humano afirmar que a fala é a regra vigente, e em pergunta própria: "Troco `[transcricao]` por `[humano]` nestes N itens?" A citação permanece.
5. **Divergências.** Em outro turno: ofereça `/reuso <tarefa>` ou `/reuso --continuar <slug>`. Este comando não abre dossiê, não promove veredito e não amplia arquivos autorizados.

`Pular` mantém o candidato aberto e não autoriza o agente a escolher. Silêncio, aprovação anterior genérica e modo Autopilot não substituem resposta explícita.

## Proibições

- não escrever fora de `<repo>/.harness/`;
- não editar gerado: `catalogo.*`, `deriva.*`, `pendentes.*`, `plano-mapeamento.*`, `campanha-atual.jsonl`, `reclassificacoes.md`, `transversais.md`, `arquitetura.md`;
- não tocar `mapa-semantico.jsonl` nem emitir evento de overlay;
- não marcar símbolo como revisado, herdado ou estrutural: esses estados são do planner;
- não afirmar que algo não existe; diga "não está no mapa" e aponte onde investigar;
- não transformar recomendação própria em resposta do humano.

Telemetria: `data | transcricao-contexto: <arquivo> | blocos: lidos/total | arquivos abertos: N | candidatos: N | divergências: N | perguntas a pessoas: N`.
