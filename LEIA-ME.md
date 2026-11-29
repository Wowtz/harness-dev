# Harness 2.11.0

Gerado em 2026-11-12 18:52 a partir do commit `9fc2e32`.
Este pacote não precisa do repositório git: tudo o que os instaladores usam está aqui.

## Requisitos da máquina

- Python 3.11+ no PATH, com `pip` alcançando o PyPI ou o espelho da empresa (os instaladores
  instalam as dependências pinadas de `harness-core/requirements.txt`).
- Windows PowerShell para o Kiro e para instalar em vários repositórios de uma vez.

## Instalar

1. Descompacte numa pasta fixa, por exemplo `C:\meusAgents`. As pastas `harness-core`,
   `claude-code-harness` e `harness-kiro` precisam ficar juntas, ao lado de `instalar-harness.ps1`.
2. Todos os repositórios git dentro de uma pasta (Kiro primeiro, Claude por último):

       powershell -NoProfile -ExecutionPolicy Bypass -File C:\meusAgents\instalar-harness.ps1 -Raiz C:\Repo

   Sem Kiro: acrescente `-SemKiro`.
3. Um repositório só, só Claude Code:

       python C:\meusAgents\claude-code-harness\instalar.py --repo C:\Repo\meu-repo --extrair

## Atualizar

Descompacte a versão nova por cima (ou em outra pasta) e rode a instalação de novo. O núcleo
só sobe de versão, nunca rebaixa, e o conhecimento humano de `.harness/` é preservado.

## Conferir a cópia

`MANIFESTO.sha256` tem o hash de cada arquivo. No PowerShell:

    Get-FileHash -Algorithm SHA256 .\harness-core\validar_entrega.py
