---
inclusion: manual
---

# /ajuda — o que existe e em que ordem usar

Só leitura. Não abre código, não roda pipeline, não pergunta nada.

## O que fazer

1. Liste os arquivos `.md` de `steering/`, exceto este.
2. Separe em dois grupos pelo `inclusion:` do frontmatter:
   - `inclusion: manual` → **comando**, invocado por quem trabalha;
   - `inclusion: always` → **regra sempre ativa**, que vale sem ninguém chamar.
3. Para cada arquivo, mostre o nome (sem extensão) e a primeira linha de título `#`, **sem reescrever**. O steering do Kiro não tem `description:` no frontmatter; o título é a fonte.
4. Depois da lista, reproduza as duas seções abaixo.

Nunca escreva aqui uma lista fixa: ela envelhece no primeiro arquivo novo que alguém acrescentar, e aí este arquivo passa a mentir sem ninguém ver.

## Ordem recomendada

O fluxo normal de uma tarefa:

1. `/explicar` — entender antes de mexer. Só leitura.
2. `/impacto` — quem quebra se isto mudar.
3. `/reuso` — monta o dossiê e conduz o portão de aprovação.
4. `/implementar` — executa o que foi aprovado, uma unidade por vez.
5. `/topo` — sincroniza o mapa com o que acabou de mudar.

Os passos 3 e 4 são o caminho obrigatório para escrever código: o portão de escrita recusa alteração sem `trabalhos/<slug>.md` em `veredito: aprovado` que liste o arquivo.

Depois de `git pull` ou merge, regenere o mapa antes de confiar nele, nesta ordem: `python .harness/extrair.py` → `python .harness/planejar_mapeamento.py` → `python .harness/arquitetura.py`.

Feature grande, emergencial ou que exige paralelismo (às vezes em mais de um repositório): `/reuso-granular <tarefa>`. Um raiz planeja e divide o trabalho em partes por arquivo; as partes rodam em sequência dentro de cada repositório, e a validação completa roda no fim, na integração. `/reuso-granular --status <raiz>` mostra onde cada parte está.

## Quando precisar

- `/mapear` — aprofunda o mapa semântico quando o que você precisa ainda não foi lido. Pare no marco de suficiência; varredura completa é opcional.
- `/arquitetura` — como se faz aqui, com decisão humana registrada.
- `/saude` — onde dói, e se a dor é regra ou encanamento.
- `/seguranca` — por onde um invasor entra: varre este repositório, ou uma pasta inteira de repositórios, avisa o crucial na hora e entrega o relatório. `python .harness/seguranca.py --atualizar`, uma vez por mês, mantém a lista de CVEs e fragilidades; do dia 1 em diante o harness pede. Falha já usada em ataque não espera o mês: a lista baixa sozinha e o aviso sai na abertura; `--exploradas` confere na hora.
- `/avaliar-mapeamento` — quanto cada modelo acerta no `/mapear`, contra um gabarito seu.
- `/triagem-jira` — qual ticket vale pegar agora.
- `/transcricao-contexto` — transcrição de reunião vira candidato rastreável.

## Três regras que nenhum comando dispensa

- **O mapa afirma presença, nunca ausência.** Resultado vazio significa "não está no mapa", não "não existe".
- **Uma pergunta por turno.** Diante de decisão humana legítima, o comando apresenta a evidência, pergunta e encerra o turno.
- **Tocou, reformou.** Arquivo criado ou tocado sai no padrão: Clean Architecture da Microsoft, SOLID, Clean Code, YAGNI e DRY. O `/reuso` desenha a reforma e o `/implementar` a mede; adiar a reforma de um arquivo é decisão sua, registrada no trabalho.
