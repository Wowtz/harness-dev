#!/usr/bin/env python3
"""Gera o zip do harness para instalar em máquinas sem acesso a este repositório git.

O zip leva só o que os instaladores usam — harness-core/, claude-code-harness/,
harness-kiro/kiro-harness/ e instalar-harness.ps1, na mesma estrutura de pastas —,
mais um LEIA-ME.md com a versão e os passos e um MANIFESTO.sha256 para conferir a
cópia. Fica de fora: .git, caches do Python, backups, logs, zips antigos e as cópias
paralelas do pacote Kiro (kiro-harness-power/, patch-corrigido/), que nenhum
instalador lê.

Uso:
  python empacotar.py                 # dist/harness-<versão>-<commit>-<data>.zip
  python empacotar.py --saida D:\\pen  # outra pasta de destino
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
INCLUIR = [
    "instalar-harness.ps1",
    "harness-core",
    "claude-code-harness",
    "harness-kiro/kiro-harness",
    "harness-kiro/testar_portao.py",
    "harness-kiro/PASSO-A-PASSO.md",
    "harness-kiro/POWER-E-AGENTS.md",
]
# Casados contra cada parte do caminho: um nome que casa exclui a pasta ou o arquivo inteiro.
EXCLUIR = ["__pycache__", "*.pyc", ".git", ".vscode", "_backups", ".backup-*", "Microsoft",
           "*.log", "*.zip", "dist", ".harness-staging-*"]

LEIA_ME = """# Harness {versao}

Gerado em {quando} a partir do commit `{commit}`{sujo}.
Este pacote não precisa do repositório git: tudo o que os instaladores usam está aqui.

## Requisitos da máquina

- Python 3.11+ no PATH, com `pip` alcançando o PyPI ou o espelho da empresa (os instaladores
  instalam as dependências pinadas de `harness-core/requirements.txt`).
- Windows PowerShell para o Kiro e para instalar em vários repositórios de uma vez.

## Instalar

1. Descompacte numa pasta fixa, por exemplo `C:\\meusAgents`. As pastas `harness-core`,
   `claude-code-harness` e `harness-kiro` precisam ficar juntas, ao lado de `instalar-harness.ps1`.
2. Todos os repositórios git dentro de uma pasta (Kiro primeiro, Claude por último):

       powershell -NoProfile -ExecutionPolicy Bypass -File C:\\meusAgents\\instalar-harness.ps1 -Raiz C:\\Repo -Quem "Seu Nome"

   Sem Kiro: acrescente `-SemKiro`. `-Quem` registra as regras recomendadas em seu nome (abaixo);
   sem ele, instala tudo e só não registra.
3. Um repositório só, só Claude Code:

       python C:\\meusAgents\\claude-code-harness\\instalar.py --repo C:\\Repo\\meu-repo --extrair --quem "Seu Nome"

## Regras recomendadas

Com `-Quem` (ou `--quem`), o instalador registra em seu nome as 8 regras de arquitetura de
`harness-core/regras-recomendadas.json`: o token de cancelamento chega até o I/O, SQL nunca é
montado com valor, transação manual fica dentro da estratégia de retry, e nada de `.Result`/`.Wait()`,
de `catch` silencioso, de `Task.Run` solto, de `new HttpClient()` nem de commit + publicação sem
outbox. Todas no regime **não piora**: arquivo novo cumpre inteiro; arquivo existente que a tarefa
tocar não pode aumentar as ocorrências (o legado não trava ninguém). Regra já registrada, ativa ou
desativada, nunca é sobrescrita; `-SemRegras` (ou `--sem-regras`) pula.

- ver as regras: `python .harness/arquitetura.py --regras`
- desligar uma: `python .harness/arquitetura.py --desativar-regra <id> --quem "Seu Nome"`
- registrar depois, ou num repositório só com Kiro: `python .harness/arquitetura.py --regras-recomendadas --quem "Seu Nome"`

O instalador também mostra o trecho de `.editorconfig` com os analisadores do .NET que cobrem o
mesmo terreno no build (CA2016, CA1068, CA1849, CA2100, CA2254, xUnit1051); aplicar é decisão do time.

## Atualizar

Descompacte a versão nova por cima (ou em outra pasta) e rode a instalação de novo. O núcleo
só sobe de versão, nunca rebaixa, e o conhecimento humano de `.harness/` é preservado.

## Conferir a cópia

`MANIFESTO.sha256` tem o hash de cada arquivo. No PowerShell:

    Get-FileHash -Algorithm SHA256 .\\harness-core\\validar_entrega.py
"""


def excluido(relativo: Path) -> bool:
    return any(fnmatch.fnmatch(parte, padrao) for parte in relativo.parts for padrao in EXCLUIR)


def arquivos_do_pacote() -> list[Path]:
    arquivos = []
    for item in INCLUIR:
        origem = RAIZ / item
        if not origem.exists():
            raise SystemExit(f"falta {item} no repositório; o pacote ficaria incompleto")
        candidatos = [origem] if origem.is_file() else sorted(p for p in origem.rglob("*") if p.is_file())
        arquivos += [p for p in candidatos if not excluido(p.relative_to(RAIZ))]
    return arquivos


def git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip() if r.returncode == 0 else ""


def sha256(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def empacotar(saida: Path) -> Path:
    versao = json.loads((RAIZ / "harness-core" / "nucleo.json").read_text(encoding="utf-8-sig"))["versao"]
    commit = git("rev-parse", "--short", "HEAD") or "sem-git"
    sujo = bool(git("status", "--porcelain"))
    agora = datetime.now()
    nome = f"harness-{versao}-{commit}{'-local' if sujo else ''}-{agora:%Y%m%d-%H%M}.zip"
    arquivos = arquivos_do_pacote()
    saida.mkdir(parents=True, exist_ok=True)
    destino = saida / nome
    manifesto = "".join(f"{sha256(p)}  {p.relative_to(RAIZ).as_posix()}\n" for p in arquivos)
    leia_me = LEIA_ME.format(versao=versao, quando=f"{agora:%Y-%m-%d %H:%M}", commit=commit,
                             sujo=" com alterações locais ainda não commitadas" if sujo else "")
    with zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr("LEIA-ME.md", leia_me)
        zf.writestr("MANIFESTO.sha256", manifesto)
        for p in arquivos:
            zf.write(p, p.relative_to(RAIZ).as_posix())
    print(f"{destino}  ({len(arquivos)} arquivos, {destino.stat().st_size / 1024:.0f} KB, núcleo {versao})")
    if sujo:
        print("aviso: há alterações não commitadas; o zip leva o que está no disco agora")
    return destino


def main() -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser(description="Gera o zip do harness para máquinas sem acesso ao git.")
    ap.add_argument("--saida", default=str(RAIZ / "dist"), help="pasta de destino (padrão: dist/)")
    empacotar(Path(ap.parse_args().saida))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
