---
description: Lista os comandos do harness e a ordem recomendada de uso
---

# /ajuda — o que existe e em que ordem usar

Só leitura. Não abre código, não roda pipeline, não pergunta nada.

## O que fazer

1. Liste os arquivos `.md` de `.claude/commands/`, exceto este.
2. Para cada um, mostre o nome do comando (nome do arquivo sem extensão, com `/` na frente) e o `description:` do frontmatter, **sem reescrever**. A descrição é do próprio comando; copiá-la com outras palavras cria duas versões que divergem.
3. Se algum arquivo não tiver `description:`, mostre o nome e `(sem descrição no frontmatter)`.
4. Depois da lista, reproduza as duas seções abaixo.

Nunca escreva aqui uma lista fixa de comandos: ela envelhece no primeiro comando novo que alguém acrescentar, e aí este arquivo passa a mentir sem ninguém ver. As duas seções abaixo são a exceção deliberada — descrevem **ordem e propósito**, que o frontmatter não carrega. Se elas deixarem de casar com a listagem do passo 2, corrija-as; a listagem é que manda.

## Ordem recomendada

O fluxo normal de uma tarefa:

1. `/fetch-git` — depois de pull ou merge. Atualiza o repositório e regenera o mapa.
2. `/explicar` — entender antes de mexer. Só leitura.
3. `/impacto` — quem quebra se isto mudar.
4. `/reuso` — monta o dossiê e conduz o portão de aprovação.
5. `/implementar` — executa o que foi aprovado, uma unidade por vez.
6. `/topo` — sincroniza o mapa com o que acabou de mudar.

Os passos 4 e 5 são o caminho obrigatório para escrever código: o portão de escrita recusa alteração sem `trabalhos/<slug>.md` em `veredito: aprovado` que liste o arquivo.

Feature grande, emergencial ou que exige paralelismo (às vezes em mais de um repositório): `/reuso-granular <tarefa>`. Um raiz planeja e divide o trabalho em partes por arquivo; as sessões das partes rodam em paralelo, cada uma só nos arquivos dela, e a validação completa roda no fim, na integração. `/reuso-granular --status <raiz>` mostra onde cada parte está.

## Quando precisar

- `/mapear` — aprofunda o mapa semântico quando o que você precisa ainda não foi lido. Pare no marco de suficiência; varredura completa é opcional.
- `/arquitetura` — como se faz aqui, com decisão humana registrada.
- `/saude` — onde dói, e se a dor é regra ou encanamento.
- `/seguranca` — por onde um invasor entra: varre este repositório, ou uma pasta inteira de repositórios, avisa o crucial na hora e entrega o relatório. `python .harness/seguranca.py --atualizar`, uma vez por mês, mantém a lista de CVEs e fragilidades; do dia 1 em diante o harness pede. Falha já usada em ataque não espera o mês: a lista baixa sozinha e o aviso sai na abertura; `--exploradas` confere na hora.
- `/avaliar-mapeamento` — quanto cada modelo acerta no `/mapear`, contra um gabarito seu.
- `/triagem-jira` — qual ticket vale pegar agora.
- `/transcricao-contexto` — transcrição de reunião vira candidato rastreável.

## Skills: valem sem comando nenhum

Comando exige você lembrar de digitá-lo. Skill dispara sozinha quando a conversa casa com a descrição, então a disciplina do mapa vale mesmo numa pergunta solta como "como funciona o pagamento?".

- `consultar-mapa` — preflight, busca e procedência antes de abrir arquivo.
- `explicar-fluxo` — porta, roteiro por `arquivo:linha`, regras no caminho, prova de direção.
- `receitas-locais` — como se cria um X aqui, pelo exemplar real.
- `risco-e-impacto` — quem quebra e onde dói, antes de mudar contrato ou transversal.
- `convencoes-csharp` e `convencoes-angular` — ao editar código dessas stacks.

## Agents da sessão

Comando é um roteiro; agent é um contexto isolado com as ferramentas certas. O app desktop não tem seletor de agent: para rodar a sessão inteira como um deles, abra pelo terminal com `claude --agent <nome>`. Nenhum é obrigatório.

- `mapear` — orquestra a campanha de `/mapear`. Opcional: `/mapear` numa sessão nova comum lê as regras dele e orquestra do mesmo jeito.
- `harness-consultor` — para uma sessão inteira de perguntas sobre o mapa: não escreve no repositório; pelo MCP só consulta e, com prova `arquivo:linha`, cura uma ligação de fluxo.
- `harness-dev` — implementação sob o portão, quando a tarefa vai consumir muitas unidades autorizadas.

## Três regras que nenhum comando dispensa

- **O mapa afirma presença, nunca ausência.** Resultado vazio significa "não está no mapa", não "não existe".
- **Uma pergunta por turno.** Diante de decisão humana legítima, o comando apresenta a evidência, pergunta e encerra o turno.
- **Tocou, reformou.** Arquivo criado ou tocado sai no padrão: Clean Architecture da Microsoft, SOLID, Clean Code, YAGNI e DRY. O `/reuso` desenha a reforma e o `/implementar` a mede; adiar a reforma de um arquivo é decisão sua, registrada no trabalho.
