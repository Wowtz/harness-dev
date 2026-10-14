# Checklist de sessão (para o humano)

## Abrir
- [ ] Extrator, planner e arquitetura recentes, nesta ordem
- [ ] `catalogo.md`, `plano-mapeamento.md`, `pendentes.md` e `deriva.md` consultados
- [ ] Nenhuma classificação com hash divergente foi usada
- [ ] Tarefa em uma frase e `/reuso` antes de criar
- [ ] Retomada usa `/reuso --continuar <slug>`
- [ ] Estado coerente: elaboracao, pendente, aprovado, concluido ou cancelado

## Campanha de mapeamento
- [ ] Primeiro tier não vazio respeitado: forte antes de médio/econômico
- [ ] Modelo e capacidade correspondem ao plano: modelo, alvo e máximo de cada tier e do excepcional iguais aos de `modelos-mapeamento.json` (republicados por `harness_onda`); excepcional sequencial, fora das partições
- [ ] Custos usam `ceil(caracteres / 3)` como estimativa local, sem prometer contagem ou payload real do runtime
- [ ] Nenhum limite fixo de símbolos foi aplicado; cada onda usa no máximo o `paralelismo` do tier ativo
- [ ] Classes/unidades permanecem inteiras; a próxima que não cabe no máximo é adiada
- [ ] Só unidade oversized é fragmentada; símbolo oversized fica isolado e sinalizado
- [ ] Subagente apenas leu e devolveu propostas; agente principal validou e escreveu
- [ ] `revisado=true` só para corpo lido; roteamento indireto usa `revisado=false`
- [ ] Checkpoint e replanejamento ocorreram após cada onda, obrigatoriamente após forte
- [ ] Nós e arquivos sem parser/ruído continuam no inventário

## Decisões
- [ ] Dúvida técnica foi investigada; decisão humana veio com evidência/impacto/opções
- [ ] Uma pergunta por turno; nenhuma ferramenta depois dela
- [ ] Resposta registrada com autor/data antes da retomada
- [ ] Pular permaneceu aberto e não concluiu classificação

## Antes da aprovação
- [ ] Cada critério pedido aponta para evidência/alteração e validação
- [ ] Nenhum requisito obrigatório aparece como opcional
- [ ] Nenhum "confirmar depois", contrato contraditório ou arquivo indefinido
- [ ] O agente apresentou resumo, arquivos e validações
- [ ] O agente perguntou A Aprovar / B Ajustar / C Manter / D Cancelar e parou
- [ ] Após minha resposta A, o agente registrou `aprovado` com autor/data

## Fechar
- [ ] Arquivos tocados pertencem ao aprovado
- [ ] Build/testes comprovam os critérios
- [ ] Trabalho tem veredito e bastão
- [ ] Coberturas de inventário, triagem, revisão, regras, integrações, fluxos e ruído foram informadas
- [ ] Telemetria conta campanhas, ondas, partições e perguntas reais
- [ ] `/topo` executado quando aplicável
