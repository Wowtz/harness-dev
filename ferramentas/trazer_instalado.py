#!/usr/bin/env python3
"""Traz para este repositório o que foi alterado direto num pacote descompactado do harness.

O pacote (`C:\\meusAgents`, gerado por `empacotar.py`) tem as mesmas pastas deste repositório. Quando o
harness é alterado lá, a próxima instalação a partir do git apaga o trabalho; este script o traz de volta.

Cada arquivo é comparado em três pontas: o pacote, este repositório e a base — o arquivo no commit de
onde o pacote saiu (lido do `LEIA-ME.md`).
  - igual aqui e no pacote ............... nada a fazer
  - pacote igual à base .................. só este repositório mudou; fica o daqui
  - este repositório igual à base ........ só o pacote mudou; copia (`novo` ou `alterado`)
  - os dois mudaram ...................... `conflito`; a versão do pacote vai para `pacote-conflitos/`,
                                           para juntar com calma
  - base desconhecida .................... `sem base`; arquivo que não existe aqui é `novo`, o resto só
                                           copia com --forcar
Diferença só de fim de linha (CRLF × LF) não conta. Nada é apagado.

Uso:
  python ferramentas/trazer_instalado.py --pacote C:\\meusAgents            # só mostra
  python ferramentas/trazer_instalado.py --pacote C:\\meusAgents --aplicar  # copia
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CONFLITOS = RAIZ / "pacote-conflitos"
COMMIT_DO_LEIA_ME = re.compile(r"a partir do commit `([0-9a-f]{4,40})`")


def carregar_empacotador():
    especificacao = importlib.util.spec_from_file_location("empacotar", RAIZ / "empacotar.py")
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def arquivos_do_pacote(pacote: Path, empacotador) -> list[str]:
    relativos = []
    for item in empacotador.INCLUIR:
        origem = pacote / item
        candidatos = [origem] if origem.is_file() else sorted(p for p in origem.rglob("*") if p.is_file())
        relativos += [p.relative_to(pacote).as_posix() for p in candidatos
                      if not empacotador.excluido(p.relative_to(pacote))]
    return relativos


def commit_de_origem(pacote: Path) -> str | None:
    leia_me = pacote / "LEIA-ME.md"
    if not leia_me.is_file():
        return None
    achado = COMMIT_DO_LEIA_ME.search(leia_me.read_text(encoding="utf-8-sig", errors="replace"))
    if not achado:
        return None
    existe = subprocess.run(["git", "cat-file", "-e", f"{achado.group(1)}^{{commit}}"], cwd=RAIZ,
                            capture_output=True)
    return achado.group(1) if existe.returncode == 0 else None


def normalizado(conteudo: bytes | None) -> bytes | None:
    return None if conteudo is None else conteudo.replace(b"\r\n", b"\n")


def ler(caminho: Path) -> bytes | None:
    return caminho.read_bytes() if caminho.is_file() else None


def na_base(commit: str, relativo: str) -> bytes | None:
    r = subprocess.run(["git", "show", f"{commit}:{relativo}"], cwd=RAIZ, capture_output=True)
    return r.stdout if r.returncode == 0 else None


def classificar(pacote: bytes, aqui: bytes | None, base: bytes | None, tem_base: bool) -> str:
    if pacote == aqui:
        return "igual"
    if not tem_base:
        return "novo" if aqui is None else "sem base"
    if pacote == base:
        return "mais novo aqui"
    if aqui == base:
        return "novo" if aqui is None else "alterado"
    return "conflito"


def main() -> int:
    argumentos = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    argumentos.add_argument("--pacote", required=True, help="pasta do pacote descompactado (ex.: C:\\meusAgents)")
    argumentos.add_argument("--aplicar", action="store_true", help="copia; sem ele, só mostra")
    argumentos.add_argument("--forcar", action="store_true", help="copia também o que está `sem base`")
    opcoes = argumentos.parse_args()

    pacote = Path(opcoes.pacote).resolve()
    if not (pacote / "harness-core" / "nucleo.json").is_file():
        print(f"{pacote} não tem harness-core/nucleo.json: não é um pacote do harness", file=sys.stderr)
        return 1

    empacotador = carregar_empacotador()
    commit = commit_de_origem(pacote)
    print(f"base: commit {commit}" if commit else
          "base: desconhecida (sem LEIA-ME.md, ou o commit dele não está neste clone); diferenças saem `sem base`")

    copiar_se = {"novo", "alterado"} | ({"sem base"} if opcoes.forcar else set())
    por_estado: dict[str, list[str]] = {}
    for relativo in arquivos_do_pacote(pacote, empacotador):
        estado = classificar(normalizado(ler(pacote / relativo)), normalizado(ler(RAIZ / relativo)),
                             normalizado(na_base(commit, relativo)) if commit else None, commit is not None)
        por_estado.setdefault(estado, []).append(relativo)
        destino = RAIZ / relativo if estado in copiar_se else CONFLITOS / relativo if estado == "conflito" else None
        if opcoes.aplicar and destino:
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pacote / relativo, destino)

    for estado in ("novo", "alterado", "sem base", "conflito", "mais novo aqui"):
        for relativo in por_estado.get(estado, []):
            print(f"  {estado:<15} {relativo}")
    copiaveis = sum(len(por_estado.get(e, [])) for e in copiar_se)
    if opcoes.aplicar:
        print(f"\n{copiaveis} arquivo(s) copiado(s). Confira com `git status` e `git diff` antes do commit.")
    else:
        print(f"\n{copiaveis} arquivo(s) a copiar. Rode de novo com --aplicar.")
    if por_estado.get("conflito"):
        print(f"{len(por_estado['conflito'])} conflito(s): a versão do pacote "
              f"{'foi' if opcoes.aplicar else 'vai'} para {CONFLITOS.name}/, para juntar à mão.")
    if por_estado.get("sem base") and not opcoes.forcar:
        print(f"{len(por_estado['sem base'])} `sem base` não copiado(s); --forcar copia por cima.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
