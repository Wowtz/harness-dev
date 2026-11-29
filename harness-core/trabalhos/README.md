# Trabalhos, decisões e aprovação guiada

Um arquivo por tarefa: `<slug>.md`. O `/reuso` cria, entrevista, revisa e conduz a aprovação; o `/implementar` executa somente depois da decisão humana.

## Estados

`elaboracao → pendente → aprovado → concluido`

`cancelado` é terminal alternativo.

No `/reuso-granular`, o trabalho tem `papel:`. Raiz: `elaboracao → pendente → particionado → concluido`, e não autoriza escrita. Parte: `elaboracao → pendente → na-fila → aprovado → concluido`; `na-fila` é a parte aprovada que espera a onda dela; as partes da mesma onda ficam `aprovado` juntas, cada sessão nos seus arquivos.

- `elaboracao`: levantamento ou lacuna aberta.
- `pendente`: zero decisões abertas, cobertura `critério → evidência/alteração → validação` completa e arquivos fechados.
- `aprovado`: o humano escolheu Aprovar; o agente registrou mecanicamente autor/data.
- `concluido`: implementação e validação terminaram.
- `cancelado`: o humano decidiu não prosseguir.

## Aprovação sem editar Markdown

Ao concluir ou ao receber `/reuso --continuar <slug>` para um trabalho pendente, o agente revisa cobertura e pergunta uma vez:

- **A. Aprovar** — promove para `aprovado` após a resposta;
- **B. Solicitar ajustes** — volta para `elaboracao`;
- **C. Manter pendente**;
- **D. Cancelar**.

Depois da pergunta, o agente encerra o turno. Somente a resposta explícita permite aplicar a transição. Silêncio, recomendação do agente ou Autopilot não aprovam nada. Edição manual continua possível, mas não é necessária.

## Regras de integridade

Um trabalho não pode estar `pendente`/`aprovado` contendo decisão aberta, alternativa sem resposta, "confirmar depois", arquivo a escolher ou critério obrigatório tratado como opcional/sem validação. Mudança de escopo após aprovação volta a `elaboracao`, preserva a aprovação anterior como histórico e exige novo portão.

Seções mínimas: tarefa; cobertura dos critérios; decisões; Reusar/Estender/Criar/Não está no mapa/Impacto; arquivos autorizados; validação; aprovação; bastão.

`/impacto --slug <slug> <símbolo>` nunca altera plano sozinho: oferece `/reuso --continuar <slug> "<complemento>"` e espera o humano.
