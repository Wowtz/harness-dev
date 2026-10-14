---
name: convencoes-csharp
description: Convencoes ao tocar C#. Leia antes de editar .cs ou .csproj.
---

# Convenções ao tocar C#

Obedeça ao **Protocolo obrigatório de decisão humana** de `CLAUDE.md`, inclusive uma pergunta por turno e nenhuma ferramenta depois dela.

- Antes de criar controller, endpoint, consumer/handler/producer, serviço, repositório ou contrato, cite receita e exemplar canônico do catálogo.
- Rota = `[Route]` da controller + `[HttpX]` do método. Verifique duplicidade por verbo+rota normalizada. Direção federada HTTP requer ainda a `chamada-http` correspondente e o endpoint ligados por evidência estruturada.
- Dependência entra por construtor. Interface ausente no catálogo exige checar composition root/varredura antes de concluir que falta registro.
- Tópicos/filas vêm de `lit:`. O literal identifica canal ou candidato, mas não prova publicador, consumidor ou direção; mensageria dirigida exige `publica-em` e `consome-de` para o mesmo canal. Não digite literal novo sem decisão explícita.
- Novo framework, pacote, transporte, rota pública, tópico/fila, forma de contrato ou desvio de canônico é decisão humana quando não estiver fechado no trabalho aprovado: mostre a alternativa existente, impactos, pergunte e pare.
- Dúvida de sintaxe, tipo, registro ou compilação é técnica: use código/build, não pergunte preferência.
- Ao terminar a unidade, `python .harness/validar_entrega.py` (build, testes e cobertura numa rodada só); não compile a cada trecho.
