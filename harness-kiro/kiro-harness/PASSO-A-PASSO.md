# Passo a passo — instalação, mapeamento e execução

Convenção: `PS>` é PowerShell; `Kiro>` é o chat do Kiro IDE.

## 0. Preparar a máquina

```powershell
PS> python --version
PS> git --version
PS> Unblock-File C:\Ferramentas\kiro-harness\instalar.ps1
```

Use Python 3.10+ e não execute o instalador como administrador. O repositório alvo precisa conter `.git`.

## 1. Instalar ou migrar

```powershell
PS> Set-Location C:\Ferramentas\kiro-harness
PS> .\instalar.ps1 -Repo C:\Repos\NOME-DO-REPO -AtualizarModelo
```

Linux/macOS/Git Bash:

```bash
./instalar.sh /caminho/do/repo --atualizar-modelo
```

O instalador prepara staging, preserva conhecimento, semeia `catalogo.json` e `estado-docs.json` ativos como insumos transitórios separados, normaliza textos, compila, executa `extrair → planejar_mapeamento → arquitetura`, valida schema 2 AST-first/IDs assinados/geração completa e só então troca `.harness` por rename. O extrator substitui os dois baselines no staging; nenhuma cópia antiga é publicada como legado. Falha mantém/restaura a pasta anterior. Sucesso remove imediatamente a versão substituída; não há backup persistente.

São preservados como conhecimento anotações, regras, fluxos, vocabulário, Jira, decisões arquiteturais, overlay semântico e `trabalhos/*.md`. `topologia-repos.json` + `topologia-repos.md` só atravessam juntos, como par indivisível schema 2 válido; uma metade isolada nunca é publicada. Relatórios/estados antigos são reconstruídos. `trabalhos/README.md` vem da versão nova.

Se uma classificação histórica declarar `modelo=claude-opus-5` sem agente excepcional e escalonamento Sonnet comprovado, a migração preserva a classificação e os demais campos, remove somente o claim de modelo e acrescenta a nota correspondente em `evidencias`. Opus comprovado não muda, e uma segunda execução não duplica a transformação.

## 2. Verificar a instalação

```powershell
PS> $Repo = "C:\Repos\NOME-DO-REPO"
PS> Get-ChildItem $HOME\.kiro\steering
PS> Get-ChildItem $HOME\.kiro\agents
PS> Get-ChildItem "$Repo\.harness"
PS> git -C $Repo status --short
PS> git -C $Repo check-ignore -v .harness
```

Devem existir:

```text
mapear-forte        model: claude-sonnet-5
mapear-medio        model: claude-sonnet-5
mapear-economico    model: claude-haiku-4.5
mapear-excepcional  model: claude-opus-5
```

Os quatro frontmatters mantêm `read`, `shell` e `subagent` autorizados. `.harness` não deve aparecer no status. Também não devem permanecer `.harness-staging-*`, `.harness-retiring-*`, `.harness/backups` ou `.old`.

Abra uma conversa nova no Kiro para recarregar comandos e agents.

## 3. Gerar o mapa completo

A instalação já executa o pipeline. Para regenerar manualmente:

```powershell
PS> Set-Location C:\Repos\NOME-DO-REPO
PS> python .harness\extrair.py
PS> python .harness\planejar_mapeamento.py
PS> python .harness\arquitetura.py
```

Confira:

```powershell
PS> Get-Content .harness\plano-mapeamento.md -TotalCount 100
```

O esperado:

1. catálogo e plano em schema 2 estrito;
2. cada fonte suportada parseada uma vez pelo tree-sitter, com a mesma árvore reutilizada para inventário, símbolos, relações, sinais e métricas;
3. `inventario_arquivos[*].parse_health`/`metricas_ast`, métricas AST locais nos nós, agregadas dos filhos nos containers e agregadas na raiz;
4. um item no plano para cada nó do catálogo, com o mesmo hash e projeções `saude_parse`, `metricas_ast_local` e `metricas_ast_filhos`;
5. o mesmo objeto de geração completo `{id, origem, head, dirty, catalogo_hash}` em catálogo, plano e deriva; com Git, HEAD/dirty observados iguais aos registrados;
6. IDs globalmente únicos;
7. todo C# `metodo`/`endpoint` com `nome`, `dono`, `id_base`, `assinatura` e ID exato `<id_base>__sig_<sha256(assinatura UTF-8)[:12]>`; implementação explícita pode qualificar o trecho entre dono e nome;
8. TS/TSX com assinatura pela mesma regra, por também terem overload, e nenhum nó JavaScript ou Python com `__sig_`; membro de tipo literal anônimo sob `__tipo_<membros>_<hash>`;
9. inventário integral, inclusive arquivos sem parser;
10. filas forte, média, econômica e determinística conforme a matriz AST-first;
11. campanha com primeiro tier não vazio, unidades, ondas, até quatro partições, custos estimados, alvos e máximos;
12. arquitetura compatível com hashes, geração, parse health, métricas e inventário atuais;
13. `topologia-repos.json` + `topologia-repos.md` ambos válidos schema 2 ou ambos ausentes;
14. ausência de `.harness/falha-pipeline.md`; se existir, leia o erro e repita as três etapas manualmente.

Para regenerar a fixture versionada, não pare no catálogo/plano:

```powershell
PS> Set-Location C:\Repos\kiro-harness\exemplo
PS> python ..\harness-template\extrair.py --raiz . --harness-dir .harness
PS> python ..\harness-template\planejar_mapeamento.py --raiz . --harness-dir .harness
PS> python .harness\arquitetura.py
```

`--harness-dir` existe em extrator e planner para staging e regeneração controlada da fixture; não use no fluxo normal.

## 4. Entender a arquitetura

```text
Kiro> /arquitetura
```

A arquitetura é determinística: consome catálogo e plano, valida os contratos schema 2 e mostra cobertura/próximos lotes, mas não chama LLM para classificar. Se faltar decisão humana, apresenta evidência e alternativas, faz exatamente uma pergunta e encerra o turno.

## 5. Mapear strong-first

```text
Kiro> /mapear
```

A campanha usa o primeiro tier não vazio em `forte → medio → economico`; determinístico não chama modelo. Cada onda admite até quatro partições paralelas:

```text
forte       Sonnet 5   alvo 120k / máximo 150k tokens estimados por partição
medio       Sonnet 5   alvo 120k / máximo 150k tokens estimados por partição
economico   Haiku 4.5  alvo 120k / máximo 150k tokens estimados por partição
excepcional Opus 5     alvo 120k / máximo 150k tokens estimados, sequencial após escalonamento Sonnet
deterministico         sem modelo
```

O custo local usa `ceil(caracteres / 3)`: é estimativa de planejamento, não contagem exata do runtime nem promessa de payload real. Não há limite fixo de símbolos. Classes/unidades permanecem inteiras; se a próxima não couber no máximo, ela é adiada. Somente unidade oversized pode ser fragmentada, e símbolo individual oversized fica isolado e sinalizado.

A matriz AST-first mantém estrutura declarativa pura/construtor `somente_di` no determinístico; metadados/default/nullability no econômico; comportamento executável no Sonnet. Parse suspeito tem piso médio, ou forte com risco/impacto alto. Opus só recebe escalonamento Sonnet explícito com `escalonado_por_modelo=claude-sonnet-5` e `motivo_escalonamento`; não é fallback para tamanho, erro ou timeout.

Durante cada onda:

1. o agente principal usa a campanha, as unidades e as partições publicadas pelo plano;
2. cada custom agent valida símbolo+hash, geração completa e lê integralmente as unidades atribuídas;
3. o custom agent retorna um envelope schema 2 em memória, sem editar;
4. cada evento traz no mínimo `unidade_id`, `simbolo` e `hash`; `campanha_id` e `geracao_catalogo` ficam no cabeçalho e não se repetem por evento;
5. `contexto_relacionado` usa `tipo_aresta`, nunca `tipo`;
6. cada partição grava o próprio envelope JSONL e o principal valida e executa `python .harness/planejar_mapeamento.py --aplicar-eventos <envelope da partição>`;
7. o planner aplica por unidade sob `mapa-semantico.jsonl.lock` — as íntegras entram, as com defeito voltam ao analista com a lista de erros; append manual é proibido;
8. escalonamentos excepcionais válidos são processados sequencialmente, fora das quatro partições;
9. o agente principal faz checkpoint e reexecuta planner e arquitetura antes da próxima onda.

Envelope canônico:

```text
{"schema_version":2,"geracao_catalogo":"<id>","campanha_id":"<id>"}
{"unidade_id":"<id>","simbolo":"<id assinado>","hash":"<sha256>","tipo":"classificacao", ...}
{"unidade_id":"<id>","simbolo":"<id assinado>","hash":"<sha256>","tipo":"classificacao", ...}
```

### Conferir a semântica de revisão

- corpo lido: `revisado=true`, item sai da fila;
- relacionado reclassificado sem leitura: `revisado=false`, item continua pendente;
- hash mudou: classificação antiga não vale para o corpo atual;
- estrutura pura pode ser determinística e não gastar modelo;
- contrato declarativo materializado pelo parser: `estado=estrutural`, afirma forma e não comportamento;
- corpo com hash idêntico a exemplar já lido: `estado=herdado` com `herdado_de`, afirma comportamento e não contexto;
- ruído continua inventariado e rastreável.

Onde olhar o progresso: `plano-mapeamento.md`, seção *Cobertura semântica*, traz os buckets `lido · herdado · estrutural · deterministico · pendente` (a soma fecha com o total de itens) e o **marco de suficiência** do tier forte. Cite o marco antes do percentual global: o percentual global sobe rápido por materialização estrutural e dá falsa sensação de mapa lido.

Uma invocação tenta concluir a campanha publicada. Quando ela terminar ou for interrompida legitimamente, execute `/mapear` novamente para a próxima campanha.

## 6. Triar o Jira, opcionalmente

Preencha `.harness/jira.md` sem credenciais:

```text
Kiro> /triagem-jira
Kiro> /triagem-jira --board <id>
Kiro> /triagem-jira --projeto <KEY> --max 5
```

A triagem é read-only. Outro repositório só é sugerido com o par topológico schema 2 atual e prova concreta. HTTP dirigido exige chamada+endpoint ligados com rota/verbo; mensageria dirigida exige `publica-em` + `consome-de` para o mesmo canal. Literal isolado permanece `direcao=nao-comprovada`.

## 7. Criar o dossiê

```text
Kiro> /reuso Adicionar <tarefa em linguagem de negócio>
```

O trabalho nasce com `veredito: elaboracao`. O agente usa mapa semântico, arquitetura e exemplares existentes para evitar recriação. Cada obrigação deve apontar para `evidência/alteração → validação`.

Para retomar:

```text
Kiro> /reuso --continuar <slug> "<complemento>"
```

## 8. Resolver decisões humanas

Quando código, build ou teste não conseguem escolher entre regras/contratos legítimos, o agente:

1. registra a decisão aberta no trabalho;
2. apresenta evidência;
3. explica impacto de cada opção;
4. oferece A/B/C, Outro e Pular;
5. faz uma pergunta;
6. encerra imediatamente a resposta.

Responda na mensagem seguinte. `Pular` mantém a decisão aberta e não permite transformar o trabalho em `pendente` quando ela bloqueia o plano.

## 9. Revisar e aprovar

Quando critérios, decisões, arquivos e validações estiverem fechados, o trabalho vira `pendente` e o agente pergunta:

```text
A. Aprovar
B. Solicitar ajustes
C. Manter pendente
D. Cancelar
```

Responda `A`. Na mensagem seguinte, o agente registra:

```text
veredito: aprovado
aprovação: <seu nome> | <data> | portão guiado
```

Para reabrir o portão de um dossiê já pendente:

```text
Kiro> /reuso --continuar <slug>
```

## 10. Implementar

```text
Kiro> /implementar
```

Somente `aprovado` pode ser implementado. O agente toca apenas arquivos autorizados e executa as validações previstas. Para C#:

```powershell
dotnet build
```

Para Angular/TypeScript:

```powershell
ng build
npx tsc --noEmit
```

Descoberta que altera comportamento, contrato, tecnologia, risco, arquivos ou escopo retorna o trabalho a `elaboracao` e exige nova aprovação.

## 11. Impacto, explicação e saúde

```text
Kiro> /impacto --slug <slug> Namespace.Classe.Metodo
Kiro> /explicar como funciona <processo>?
Kiro> /saude
Kiro> /transcricao-contexto .harness/transcricoes/<slug>.md
```

`/impacto` não amplia escopo sozinho. `/explicar` reutiliza o mapa e abre somente o necessário. `/saude` traduz risco; mudança proposta segue para `/reuso`.

`/transcricao-contexto` é o caminho de entrada do que só existe na fala: intenção, história e vocabulário. Deixe a transcrição bruta em `.harness/transcricoes/<slug>.md` e rode o comando. Ele casa os termos com o catálogo, propõe candidatos marcados `[transcricao]` com citação âncora e símbolo, e separa as divergências entre o que o time acredita e o que o código faz — que é o achado mais útil. Nada é gravado sem resposta explícita, uma pergunta por turno, e nada vira `revisado`: transcrição não é leitura de corpo.

## 12. Ressincronizar

```text
Kiro> /topo
```

`/topo` executa o pipeline quando necessário e conduz uma decisão por turno sobre a deriva atual.

## 13. Validar uma atualização sem perder trabalho

Antes da atualização, anote um marcador em `anotacoes.md`, mantenha uma classificação no overlay, um trabalho em `trabalhos/` e, se houver federação, confirme as duas metades da topologia. Execute novamente:

```powershell
PS> .\instalar.ps1 -Repo C:\Repos\NOME-DO-REPO -AtualizarModelo
```

Depois confirme:

1. os conteúdos humanos continuam presentes;
2. `trabalhos/README.md` corresponde ao template atual;
3. catálogo/plano são schema 2 AST-first;
4. `parse_health`, métricas locais/agregadas e geração completa estão coerentes;
5. relatórios antigos foram reconstruídos, não copiados;
6. o overlay válido reaparece no plano e o lock transacional existe durante a aplicação;
7. evento com hash antigo não classifica corpo novo;
8. os quatro model IDs canônicos reaparecem nos agents, com Opus reservado ao excepcional e metadados Sonnet obrigatórios;
9. `topologia-repos.json` + `topologia-repos.md` sobreviveram juntos e o JSON é schema 2, ou ambos permaneceram ausentes;
10. hooks contêm extrator, planner e arquitetura;
11. nenhuma pasta de backup/staging/retiring permaneceu.

## Quando der errado

| Sintoma | Correção |
|---|---|
| comandos/agents não aparecem | confira `~/.kiro/steering` e `~/.kiro/agents`; abra nova conversa |
| mapa mostra classificação com hash antigo | rode extrator e planner; o evento deve ficar apenas como aviso/histórico |
| `revisado=false` saiu da fila | atualize planner/steering; roteamento indireto deve permanecer pendente |
| campanha média/econômica começou enquanto forte estava pendente | interrompa e siga o primeiro tier não vazio do `plano-mapeamento.md` |
| arquitetura tenta classificar/chamar modelo | atualize `arquitetura.py`; ela deve apenas consumir o plano |
| envelope inválido falha | corrija o envelope inteiro; não contorne validação nem aplique subconjunto |
| topologia ficou com uma metade | trate a instalação como inválida; o par deve ser preservado/publicado junto |
| atualização deixa pasta temporária | trate como falha e preserve a pasta ativa; não use duas versões |
| `.harness` aparece no Git | adicione `.harness/` a `.git/info/exclude` |
| hook existente não executa o planner | acrescente manualmente `extrair → planejar_mapeamento → arquitetura` |
| implementar aceita elaboração/pendente | interrompa; atualize `implementar.md` e use o portão guiado |
