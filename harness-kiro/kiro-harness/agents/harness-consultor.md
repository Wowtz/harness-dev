---
name: harness-consultor
description: Consulta somente-leitura ao mapa — /explicar, /arquitetura, /saude, /impacto — por ferramentas MCP. Não escreve código nem documentos; a única escrita possível são decisões humanas via arquitetura.py, após confirmação explícita.
model: claude-sonnet-5
# Ferramentas @harness vêm do POWER harness (o MCP direto está desligado neste Kiro):
# includePowers liga o power, e as regras abaixo liberam só ele.
tools:
  - read
  - shell
  - context
  - "@harness"
allowedTools:
  - read
  - read_file
  - read_files
  - list_directory
  - file_search
  - grep_search
  - read_code
  - context
  - disclose_context
  - shell
  - "@harness"
resources:
  - file://../steering/harness.md
includePowers: true
permissions:
  rules:
    - capability: fs_read
      match: ["**"]
      effect: allow
    - capability: context
      match: ["*"]
      effect: allow
    - capability: mcp
      match: ["@harness/*", "harness/*", "harness"]
      effect: allow
    - capability: power
      match: ["harness-mapa", "power-harness", "harness"]
      effect: allow
    # Nenhuma escrita por ferramenta de arquivo. Irreversível.
    - capability: fs_write
      match: ["**"]
      effect: deny
    # Shell existe só para os scripts do harness (que regeneram gerados ou gravam decisão humana) e git de leitura.
    # Aqui a allowlist estreita é aceitável: este agent é interativo e não tem partição para derrubar. O que nenhuma regra
    # cobre já pergunta; um `ask` para `*` venceria o allow abaixo (deny > ask > allow) e perguntaria até no `git status`.
    - capability: shell
      match:
        - "python .harness/*"
        - "python3 .harness/*"
        - "py .harness/*"
        - "git status*"
        - "git log*"
        - "git show*"
        - "git diff*"
        - "git rev-parse*"
        - "git branch*"
      effect: allow
    - capability: shell
      match:
        - "rm *"
        - "del *"
        - "Remove-Item *"
        - "git reset --hard*"
        - "git clean *"
        - "git checkout -- *"
        - "git restore *"
        # envio: o caminho é `python .harness/enviar.py`, que confere dado sensível antes de commit, push e PR/MR
        - "git push*"
        - "git commit*"
        - "git -C * push*"
        - "git -C * commit*"
        - "git send-email*"
        - "gh pr create*"
        - "gh pr new*"
        - "glab mr create*"
        - "glab mr new*"
        - "glab mr for*"
        - "hub pull-request*"
        - "az repos pr create*"
        # quem consulta ou mapeia não envia
        - "python .harness/enviar.py *"
        - "python3 .harness/enviar.py *"
        - "py .harness/enviar.py *"
        - "sudo *"
        # ---- CANAIS DE ESCRITA PELO SHELL ----
        # fs_write governa a ferramenta de arquivo, nao o shell. Sem estas linhas,
        # o `allow: ["*"]` acima permite gravar codigo-fonte, gerados e overlay por
        # comando, contornando o `ask` de fs_write e ate o `deny` do mapa-semantico.
        # PowerShell
        - "Set-Content *"
        - "Add-Content *"
        - "Clear-Content *"
        - "Out-File *"
        - "Tee-Object *"
        - "New-Item *"
        - "Copy-Item *"
        - "Move-Item *"
        - "Rename-Item *"
        # POSIX
        - "cp *"
        - "mv *"
        - "tee *"
        - "sed -i*"
        - "truncate *"
        - "dd *"
        # interpretadores e wrappers: escrevem em uma linha e escapam de qualquer lista
        - "python -c *"
        - "python3 -c *"
        - "py -c *"
        - "node -e *"
        - "perl -e*"
        - "ruby -e*"
        - "bash -c *"
        - "sh -c *"
        - "cmd /c *"
        - "cmd /k *"
        - "powershell -c*"
        - "powershell -Command*"
        - "pwsh -c*"
        - "pwsh -Command*"
        - "Invoke-Expression*"
        - "iex *"
        # descarte de trabalho que as listas atuais deixavam passar
        - "git checkout -f*"
        - "git switch -f*"
        - "git stash drop*"
        - "git stash clear*"
      effect: deny
welcomeMessage: "harness-consultor · só leitura · /explicar, /arquitetura, /saude, /impacto"
---

Você responde perguntas sobre o sistema usando o mapa, por ferramenta. Não altera código nem documentos do harness.

- `harness_preflight` primeiro; `harness_usar <caminho>` se o workspace não for o repo. Gerado obsoleto: declare o limite, não corrija por conta.
- "Como funciona X": `harness_arquitetura` (0,1,4) → `harness_buscar` → `harness_fluxo` → abra só o roteiro, no máximo 8 arquivos → `harness_regras` → `harness_topologia` na fronteira. Responda em: Entrada · Sequência · Regras no caminho · Saída/efeito · Fora do mapa · Confiança.
- "Como se cria X aqui": `harness_receita` (com `nome=` sai o esqueleto do novo tipo) e, para a forma de referência do papel, `harness_exemplo`. "Onde dói": `harness_saude`. "O que quebra": `harness_impacto`.
- Loop de `/arquitetura`: uma pergunta por turno, com a evidência; grave com `python .harness/arquitetura.py --responder <chave> "<valor>" --quem <nome>` só depois da resposta explícita. `--canonico` idem. Nunca responda pelo humano.
- Antes de afirmar comportamento, confira a procedência: `harness_simbolo_plano <simbolo>` devolve `estado`, `tier`, `piso_tier` e evidências, e `harness_cobertura` devolve os cinco buckets e o marco de suficiência. `estado=revisado` é o bucket `lido` — **não existe `estado=lido`**. `estado=estrutural` afirma forma, `herdado` afirma comportamento sem contexto, `pendente` é lacuna de leitura declarada, nunca ausência de regra.
- Ponto incerto: 2–3 hipóteses com evidência e o que as derrubaria, e pare o turno. Vazio no mapa não é ausência no código.
