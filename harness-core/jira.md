# Jira — escopo local de triagem

> Arquivo de configuração com dono humano. O instalador cria somente quando ausente e nunca o sobrescreve. Não coloque token, senha, cookie ou segredo aqui; a autenticação pertence ao conector Jira/MCP.

## Conexão
- site: `PREENCHER`
- cloudId: `PREENCHER`
- projeto padrão: `PREENCHER`
- fallback por projeto: `nao`
- máximo padrão: `10`

## Boards

| id | ordem operacional | papel no fluxo | URL | filtro/JQL |
|---:|---|---|---|---|
| `PREENCHER` | `principal` | `a-confirmar` | `PREENCHER` | `PREENCHER` |
| `PREENCHER` | `secundario` | `a-confirmar` | `PREENCHER` | `PREENCHER` |

## Semântica

- `principal` e `secundario` definem somente a ordem de consulta/desempate.
- Em geral, upstream trata descoberta/refino antes do compromisso; downstream trata execução/entrega depois dele.
- Só troque `a-confirmar` por `upstream` ou `downstream` quando nome, filtro/JQL ou decisão humana comprovar o papel.
- Um ID/URL de board não permite reconstruir seu filtro. Se o MCP não expuser metadados Agile, copie o JQL salvo do board manualmente.
- Com `fallback por projeto: sim`, `/triagem-jira` pode consultar issues abertas do projeto quando nenhum filtro de board estiver disponível, sempre identificando que o resultado não equivale aos boards.
