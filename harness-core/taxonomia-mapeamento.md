# Taxonomia de mapeamento semântico v2

Esta taxonomia complementa o catálogo técnico sem substituí-lo. `kind` descreve a forma encontrada pelo parser; `classe` descreve o papel semântico proposto para planejar a leitura.

## Classes

- `regra`: decisão, cálculo, validação, invariante de negócio ou teste que a especifica de forma executável.
- `orquestracao`: coordena etapas, dependências ou fluxo sem concentrar a regra principal.
- `integracao`: atravessa contrato externo ou fronteira HTTP, banco, fila, tópico ou processo.
- `transformacao`: converte, projeta, serializa, normaliza ou mapeia dados.
- `estado`: representa ou altera estado de domínio com comportamento relevante.
- `estrutura`: contrato de dados, DTO, enum, interface, record, model/entity declarativa ou forma predominantemente estrutural.
- `auxiliar`: suporte local reutilizável ou scaffolding sem regra própria demonstrada.
- `ruido`: artefato de baixa relevância semântica que preserva identidade, hash, motivo e relações entre sessões.
- `desconhecido`: os sinais técnicos não permitem escolher outra classe com segurança.

## Eixos de decisão

- `risco`: consequência provável de interpretar ou alterar o símbolo incorretamente.
- `ambiguidade`: quanto falta para distinguir papéis semânticos plausíveis.
- `impacto`: alcance técnico observado por portas, arestas, grau de entrada e transversais.
- `confianca`: `deterministico` para sinais reproduzíveis, `lido` para corpo conferido por agent, `humano` para confirmação de pessoa.
- `tier`: capacidade mínima planejada: `forte`, `medio`, `economico` ou `deterministico`.

Cada decisão persistida cita evidências observáveis. Nome isolado é pista, não prova. O overlay nunca muda `kind`, não apaga inventário e só se aplica ao mesmo símbolo e hash.

## Política de modelos

- `forte`: Sonnet; âncoras de regra, risco, impacto ou ambiguidade altos.
- `medio`: Sonnet; integrações, orquestrações, transformações e contratos executáveis.
- `economico`: Haiku; estruturas simples delegadas, auxiliares, scaffolding e ruído que ainda exigem leitura.
- `deterministico`: sem modelo; apenas fatos integralmente demonstrados pelo catálogo, sem anotação semântica pendente.
- `mapear-excepcional`: Opus fora dos tiers, somente após Sonnet registrar ambiguidade irredutível, contrato contraditório ou regra transversal densa. Não é fallback de erro, timeout, tamanho ou impacto isolado e não participa das quatro partições.

## Capacidade e empacotamento

- Forte e médio usam alvo de 800.000 tokens estimados por partição Sonnet, com reserva/tolerância até o máximo de 880.000.
- Econômico usa alvo de 160.000 tokens estimados por partição Haiku, com reserva/tolerância até o máximo de 176.000.
- Excepcional usa alvo de 800.000 tokens estimados Opus, com reserva/tolerância até o máximo de 880.000, sequencialmente e fora das até quatro partições concorrentes.
- O custo local usa `ceil(caracteres / 3)`. É estimativa determinística de planejamento, não contagem exata de tokens do runtime nem promessa de payload real.
- Não existe limite fixo de símbolos por campanha, onda ou partição.
- Classes/unidades permanecem inteiras. Se a próxima unidade não couber no máximo, ela é adiada.
- Somente unidade que sozinha excede o máximo pode ser fragmentada. Símbolo individual oversized permanece isolado e sinalizado.

## Delegação Sonnet → Haiku

Sonnet pode concluir que DTO, model, entity, record, enum ou auxiliar não contém regra própria. Nesse caso não encerra o símbolo: emite evento `tier=economico` e `revisado=false`.

O bastão usa campos já existentes:

- `resumo`: síntese da responsabilidade estrutural;
- `evidencias`: entradas prefixadas por `responsabilidade-local:`, `dono-regra:`, `consumidor-produtor:` e `limite:`.

O planner preserva esses dados no item reclassificado. O agente principal os entrega ao Haiku junto com o corpo. Haiku confere a estrutura e somente então emite `revisado=true`. Se corpo e bastão divergirem, o item retorna ao Sonnet. Reclassificação é por símbolo; arquivo misto não é rebaixado integralmente.

Estrutura sem bastão pode ser descrita apenas localmente, com `uso não está no mapa`; ausência de aresta não prova ausência de consumidor.

## Estruturas e sinais contratuais

Tamanho baixo não prova simplicidade. Método comportamental, controle, cálculo, efeito, exceção, conversão customizada, getter/setter com lógica, invariante, transversalidade e fronteira externa impedem rebaixamento automático. Atributos de validação/serialização, defaults, nullability, enum values persistidos, reflexão/source generation, eventos/mensagens públicas e configuração de persistência exigem decisão Sonnet antes da delegação.

## Testes

Teste com assert, exceção esperada, snapshot, verificação, ordenação ou caso parametrizado é contrato executável e usa Sonnet. Opus só entra quando teste e implementação expressam contratos conflitantes ou ambiguidade irredutível. Fixture, builder, mock/fake, massa, classe vazia ou gerada sem assert/invariante pode usar Haiku. Pasta/nome de teste ou corpo curto não bastam para rebaixar.

## Escalonamento strong-first

A campanha usa o primeiro tier não vazio em `forte → medio → economico`; quando forte existir, suas âncoras são processadas antes dos itens baratos e maximizam diversidade de domínio e arquivo. Cada onda admite até quatro partições do mesmo tier.

Após cada onda, persistência, checkpoint e replanejamento são obrigatórios, inclusive após onda forte. Uma leitura pode promover, rebaixar ou delegar símbolos antes das ondas seguintes.

O escalonamento excepcional acontece depois do retorno Sonnet apenas sobre símbolos explicitamente escalados. Ele é sequencial e não cria partição concorrente adicional. Erro ou indisponibilidade interrompe o fluxo e preserva checkpoint.

## Persistência e revisão

`mapa-semantico.jsonl` é append-only. A primeira linha identifica schema e taxonomia; para o mesmo `simbolo + hash`, o evento mais recente prevalece. Hash antigo permanece histórico.

`revisado` é obrigatório:

- `true`: o corpo atribuído foi lido e sua responsabilidade foi concluída pelo agent indicado;
- `false`: promoção, rebaixamento, delegação ou reclassificação ainda pendente, inclusive quando Sonnet prepara o bastão para Haiku.

Ruído nunca é descartado. Arquivos sem nós continuam no inventário; símbolos classificados como ruído permanecem em filas, coberturas e comparações.
