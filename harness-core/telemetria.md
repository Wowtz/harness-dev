# Telemetria (uma linha por tarefa)

Registre pelo script, nunca editando arquivo à mão:

    python .harness/telemetria.py task="<slug e contexto>" reuso=sim|nao arquivos=<abertos> nos=<casados> fora_do_mapa=<n> perguntas=<a humanos> [credito=<se visível>] [dias_ate_pr=<n>]

A linha vai para `.harness/telemetria-tarefas.jsonl`, que é do repositório: a reinstalação não a apaga. Campo a mais
em `chave=valor` é aceito (o `/reuso-granular` acrescenta papel, modelo e rodadas). Falha ao registrar nunca para o
trabalho: guarde a linha no bastão e siga.

Este arquivo é contrato do pacote e o instalador o sobrescreve; não escreva nele.
