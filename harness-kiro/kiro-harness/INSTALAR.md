# Instalação do harness invisível para Kiro

> Ordem recomendada: `PASSO-A-PASSO.md` → este arquivo → `COMO-USAR.md`.

Nada entra no Git do time. O pacote usa a home do usuário, `<repo>/.harness/` ignorada localmente e hooks do próprio clone.

## Pré-requisitos

- Python 3.10+;
- Git;
- repositório alvo já inicializado, com `<repo>/.git`;
- PowerShell no Windows ou Bash em Linux/macOS/Git Bash.

Não execute como administrador.

## Instalar ou atualizar

### Windows

```powershell
Set-Location C:\Repos\kiro-harness
.\instalar.ps1 -Repo "C:\Repos\NOME-DO-REPO" -AtualizarModelo
```

### Linux, macOS ou Git Bash

```bash
./instalar.sh /caminho/do/repo --atualizar-modelo
```

A opção de atualização autoriza substituir steerings e agents globais gerenciados que já existam e estejam divergentes. Sem a opção, globais divergentes são preservados; arquivos ausentes ainda são instalados. O núcleo local sempre é reconstruído pelo contrato atual e validado antes da troca.

`instalar.sh` também aceita `--atualizar-modelo` antes do caminho. Uso inválido termina com código 2; não há `-h`/`--help` público.

## O que é instalado

- `steering/*.md` → `${KIRO_HOME:-~/.kiro}/steering/`;
- `agents/*.md` → `${KIRO_HOME:-~/.kiro}/agents/`;
- `harness-template/` → `<repo>/.harness/` após validação;
- `.harness/` → `<repo>/.git/info/exclude`;
- hooks gerenciados `post-merge` e `post-checkout`, quando não há hook alheio.

Agents esperados:

```text
mapear-forte        claude-sonnet-5   forte
mapear-medio        claude-sonnet-5   médio
mapear-economico    claude-haiku-4.5  econômico
mapear-excepcional  claude-opus-5     excepcional sequencial
```

Forte/médio usam alvo 120.000 tokens estimados por partição, máximo 150.000; econômico usa alvo 120.000, máximo 150.000; excepcional usa alvo 120.000, máximo 150.000, após escalonamento Sonnet e fora das quatro partições paralelas. O custo local `ceil(caracteres / 3)` é estimativa de planejamento, não contagem exata do runtime nem promessa de payload real. Não há limite fixo de símbolos.

Opus exige e preserva `escalonado_por_modelo=claude-sonnet-5` e `motivo_escalonamento`; tamanho, erro, timeout ou indisponibilidade nunca autorizam fallback. Todos os custom agents são read-only quanto aos arquivos e preservam as permissões `read`, `shell` e `subagent`; o agente principal mantém a escrita centralizada por envelope transacional.

## Como a troca atômica funciona

O instalador não altera a pasta ativa enquanto prepara a nova versão:

1. cria `.harness-staging-<timestamp>-<pid>` no repositório;
2. copia o template atual;
3. copia somente conhecimento preservável da instalação ativa;
4. trata `topologia-repos.json` + `topologia-repos.md` como par indivisível: ambos válidos schema 2 ou nenhum é copiado/publicado;
5. copia `catalogo.json` e `estado-docs.json` ativos como insumos transitórios de migração, fora da lista de conhecimento preservado;
6. normaliza UTF-8/UTF-16/Windows-1252 para UTF-8;
7. instala as dependências pinadas;
8. compila extrator, planner, arquitetura e adaptadores;
9. executa `extrair.py → planejar_mapeamento.py → arquitetura.py` no staging, substituindo os insumos transitórios;
10. executa a validação integrada do staging: schema 2 AST-first, `parse_health`, métricas AST locais/agregadas, geração completa/HEAD/dirty, todos os nós/hashes/inventário, IDs globais únicos, identidade assinada C#, contexto `tipo_aresta`, envelope/lock e par topológico;
11. troca a pasta por rename no mesmo volume;
12. remove imediatamente a pasta substituída;
13. somente então publica steerings e agents globais.

Se qualquer etapa anterior à troca falhar, `.harness` continua intacta. Se a troca ou remoção falhar, o instalador restaura a pasta anterior e retorna erro. Os `catalogo.json` e `estado-docs.json` copiados da instalação ativa são somente baseline para deriva/estado; as cópias antigas nunca são publicadas como legado.

### Sem backup persistente

A atualização não cria `~/.kiro/steering-backups`, `.harness/backups`, `.old` ou cópia paralela. Staging e retiring são temporários; nenhum deles permanece depois de sucesso. Isso evita duas versões concorrentes do contrato. O rollback existe somente durante a operação.

## Preservação e reconstrução

### Preservados

```text
anotacoes.md
regras.md
fluxos-e2e.md
vocabulario.md
vocabulario-pendente.md
jira.md
topologia-repos.json + topologia-repos.md (par indivisível schema 2)
decisoes-arquitetura.json
mapa-semantico.jsonl
erros-extrator.md
trabalhos/*.md
transcricoes/*.md
```

`transcricoes/*.md` é fonte humana e precisa sobreviver à atualização: a citação âncora (`arquivo#bloco`) gravada em `anotacoes.md` e `regras.md` por `/transcricao-contexto` só continua verificável enquanto o arquivo original existir. `trabalhos/README.md` e `transcricoes/README.md` vêm sempre da versão nova do pacote.

`mapa-semantico.jsonl` preserva o trabalho semântico por `simbolo + hash`; o planner reaplica apenas eventos compatíveis com o código e a geração atuais. Novos eventos nunca são acrescentados manualmente: cada subagente grava o envelope da própria partição em `.harness/eventos-<campanha_id>-onda-<indice>-p<particao>.jsonl`, e o agente principal chama `python .harness/planejar_mapeamento.py --aplicar-eventos <esse arquivo>`, e o planner aplica zero ou todos sob `mapa-semantico.jsonl.lock`. A onda vem de `campanha-atual.jsonl`, handoff indexado publicado pelo planner; escrever fora de `<repo>/.harness/` ou criar arquivo por unidade é violação de contrato.

Na atualização, classificação histórica com `modelo=claude-opus-5` só mantém esse claim quando também traz `agente=mapear-excepcional`, `escalonado_por_modelo=claude-sonnet-5` e `motivo_escalonamento` não vazio. Sem essa prova, o instalador preserva a classificação e a provenance, remove apenas `modelo` e acrescenta uma evidência de migração; a operação é idempotente e não fabrica metadados.

Todos os dossiês em `trabalhos/` são copiados, mas `trabalhos/README.md` é substituído pelo template vigente. A topologia preservada não é reconstruída como duas saídas independentes: JSON e Markdown pertencem à mesma publicação federada. Par parcial ou JSON que não seja schema 2 invalida a preservação.

### Reconstruídos

Catálogo, estado documental, plano, arquitetura, panorama, telemetria, saúde, pendências, deriva e demais relatórios gerados não são copiados como saídas da instalação antiga. `catalogo.json` e `estado-docs.json` ativos são semeados separadamente no staging apenas como insumos transitórios; `extrair.py` os consome como baseline e os substitui antes da publicação. O pipeline rejeita schema legado e publica somente schema 2 estrito.

O extrator parseia cada fonte suportada exatamente uma vez pelo tree-sitter e reutiliza a árvore. A validação integrada exige `inventario_arquivos[*].parse_health`, métricas AST por arquivo, locais nos nós, agregadas dos filhos nos containers e agregadas na raiz. Catálogo, plano e deriva devem compartilhar o objeto de geração completo `{id, origem, head, dirty, catalogo_hash}`; com Git, HEAD e dirty observados devem coincidir.

Para cada nó C# `metodo`/`endpoint`, a validação exige `nome`, `dono`, `id_base` e `assinatura` não vazios, aceita qualificador explícito coerente entre dono e nome e recalcula o ID exato `<id_base>__sig_<sha256(assinatura UTF-8)[:12]>`. TypeScript e TSX usam a mesma assinatura, por também terem overload; JavaScript e Python não podem conter `__sig_`. Todos os IDs do catálogo devem ser globalmente únicos.

Literal de tipo anônimo recebe escopo próprio derivado do conteúdo (`__tipo_<membros>_<hash>`), e ocorrências idênticas no mesmo escopo — inclusive interface declarada duas vezes — viram um nó com várias `declaracoes`.

## Pipeline instalado

Execução manual:

```powershell
python .harness\extrair.py
python .harness\planejar_mapeamento.py
python .harness\arquitetura.py
```

Os hooks executam a mesma sequência. Uma falha não bloqueia merge/checkout: ela publica `.harness/falha-pipeline.md`, que torna visível que os três artefatos podem ser de gerações diferentes; uma execução manual completa remove o marcador. Se `post-merge` ou `post-checkout` já existir e não for gerenciado pelo harness, o instalador o preserva e informa que os três comandos devem ser integrados manualmente.

A fixture `exemplo/` também é atualizada somente pelo pipeline completo:

```powershell
Set-Location exemplo
python ..\harness-template\extrair.py --raiz . --harness-dir .harness
python ..\harness-template\planejar_mapeamento.py --raiz . --harness-dir .harness
python .harness\arquitetura.py
```

`--harness-dir` em `extrair.py` e `planejar_mapeamento.py` é opção interna usada pelo staging e pela regeneração controlada da fixture; não é necessária no uso cotidiano.

## Topologia federada

`topologia-repos.json` e `topologia-repos.md` formam um par indivisível schema 2. O JSON é a fonte estruturada; o Markdown é resumo derivado da mesma publicação. HTTP dirigido exige uma chamada e um endpoint ligados por evidência estruturada, com rota e verbo comprovados nos dois lados. Mensageria dirigida exige `publica-em` + `consome-de` para o mesmo canal. Literal isolado identifica participação/candidato e permanece `direcao=nao-comprovada`.

## Verificar

```powershell
$Repo = "C:\Repos\NOME-DO-REPO"
Get-ChildItem $HOME\.kiro\steering
Get-ChildItem $HOME\.kiro\agents
Get-ChildItem "$Repo\.harness"
git -C $Repo status --short
git -C $Repo check-ignore -v .harness
python "$Repo\.harness\extrair.py" --help
python "$Repo\.harness\planejar_mapeamento.py" --help
python "$Repo\.harness\arquitetura.py" --help
```

Confirme:

- os quatro agents existem, têm os modelos corretos e preservam `read`, `shell`, `subagent`;
- `catalogo.json` e `plano-mapeamento.json` têm `schema_version: 2` estrito;
- `parse_health` e métricas AST locais/agregadas estão presentes e coerentes;
- geração completa, HEAD e dirty coincidem entre gerados e repositório;
- C# e TS/TSX têm identidade assinada coerente, todos os IDs são únicos e JS/Python não usam `__sig_`;
- `plano-mapeamento.md` mostra tiers, campanha, unidades, ondas, partições, custos estimados, alvos e máximos, sem limite fixo de símbolos;
- `contexto_relacionado` usa `tipo_aresta` e eventos usam o envelope schema 2 exato;
- Opus preserva os dois metadados de escalonamento Sonnet;
- `topologia-repos.json` e `.md` existem juntos com JSON schema 2, ou ambos estão ausentes;
- `.harness` não aparece em `git status`;
- não existem `.harness-staging-*`, `.harness-retiring-*`, `.harness/backups` ou `.old`;
- os `catalogo.json`/`estado-docs.json` anteriores não sobreviveram como legado: os publicados foram regravados pelo pipeline.

Para isolar a instalação global durante uma validação:

```powershell
$env:KIRO_HOME = Join-Path $env:TEMP "kiro-home-validacao"
.\instalar.ps1 -Repo $Repo -AtualizarModelo
```

## Primeira conversa

Abra uma nova conversa no Kiro e execute:

```text
/arquitetura
/mapear
/reuso <tarefa>
```

`/mapear` usa Sonnet quando forte ou médio é o primeiro tier não vazio, Haiku no econômico e recalcula o plano após cada onda. Opus entra somente após escalonamento excepcional Sonnet válido, de forma sequencial e fora das quatro partições concorrentes. A campanha não tem limite fixo de símbolos e preserva unidades inteiras dentro dos máximos estimados.

Ao fixar exemplar com `arquitetura.py --canonico`, o valor é resolvido primeiro como ID exato. `id_base` ou `nome` são abreviações aceitas somente quando o conjunto de candidatos é único; ambiguidade lista os IDs assinados e não grava decisão.

## Portão humano instalado

`harness.md` impõe:

- classificação de lacunas mecânica/técnica/humana;
- exatamente uma pergunta por turno;
- nenhuma ferramenta depois da pergunta;
- cobertura `critério → evidência/alteração → validação`;
- estados `elaboracao → pendente → aprovado → concluido`, mais `cancelado`;
- aprovação explícita no chat;
- retorno a `elaboracao` quando comportamento, contrato, risco, arquivos ou escopo mudam.

## Limites conhecidos

- chamadas por nome podem gerar falsos positivos;
- reflexão, configuração dinâmica e tópicos indiretos podem exigir leitura;
- arquivo sem parser permanece inventariado, mas pode não produzir símbolos;
- literal, ownership, nome e adjacência não provam direção federada;
- os agents dependem de uma nova sessão para serem recarregados;
- steering é instrução ao agente, não um widget visual de múltipla escolha.
