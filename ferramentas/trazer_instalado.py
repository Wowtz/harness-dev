#!/usr/bin/env python3
"""Traz de volta para este repositório o harness instalado num repositório alvo.

Caminho inverso do instalador, para quando o harness foi alterado direto onde estava instalado
(ex.: `/reuso-granular` e o portão de 27/11, feitos no cadastro.svc). Copia só o que o instalador
publica e sempre sobrescreve: o contrato do Claude Code (CLAUDE.md, agents, commands, skills, hooks)
para `claude-code-harness/` e o código do núcleo (`.harness/*.py`, adaptadores e contratos) para
`harness-core/`. Nunca traz `.claude/settings.json` (mesclado com o do operador), `.mcp.json`,
conhecimento humano, mapa nem trabalhos.

Diferença só de fim de linha (CRLF × LF) não conta. Nada é apagado: arquivo que existe aqui e falta no
instalado só é listado.

Uso:
  python ferramentas/trazer_instalado.py --repo C:\\Repo\\cadastro.svc            # só mostra
  python ferramentas/trazer_instalado.py --repo C:\\Repo\\cadastro.svc --aplicar  # copia
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CAMADA = RAIZ / "claude-code-harness"
NUCLEO = RAIZ / "harness-core"


def carregar_instalador():
    especificacao = importlib.util.spec_from_file_location("instalar", CAMADA / "instalar.py")
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def arquivos_do_contrato(instalado: Path, contrato: list[str]) -> dict[str, Path]:
    encontrados = {}
    for alvo in contrato:
        caminho = instalado / alvo
        candidatos = [caminho] if caminho.is_file() else sorted(caminho.rglob("*")) if caminho.is_dir() else []
        for arquivo in candidatos:
            if arquivo.is_file() and "__pycache__" not in arquivo.parts:
                encontrados[arquivo.relative_to(instalado).as_posix()] = arquivo
    return encontrados


def arquivos_do_nucleo(pasta: Path, padroes: list[str]) -> dict[str, Path]:
    encontrados = {}
    for padrao in padroes:
        for arquivo in sorted(pasta.glob(padrao)):
            if arquivo.is_file():
                encontrados[arquivo.relative_to(pasta).as_posix()] = arquivo
    return encontrados


def conteudo_normalizado(arquivo: Path) -> bytes:
    return arquivo.read_bytes().replace(b"\r\n", b"\n")


def comparar(origem: dict[str, Path], destino_raiz: Path) -> tuple[list[str], list[str]]:
    novos, alterados = [], []
    for relativo, arquivo in origem.items():
        destino = destino_raiz / relativo
        if not destino.exists():
            novos.append(relativo)
        elif conteudo_normalizado(destino) != conteudo_normalizado(arquivo):
            alterados.append(relativo)
    return novos, alterados


def versao(arquivo: Path) -> str:
    try:
        return json.loads(arquivo.read_text(encoding="utf-8-sig")).get("versao", "?")
    except (OSError, json.JSONDecodeError):
        return "ausente"


def relatar(titulo: str, origem: dict[str, Path], local: dict[str, Path], destino_raiz: Path,
            aplicar: bool) -> int:
    novos, alterados = comparar(origem, destino_raiz)
    print(f"\n{titulo} -> {destino_raiz.relative_to(RAIZ).as_posix()}/")
    for relativo in novos:
        print(f"  novo      {relativo}")
    for relativo in alterados:
        print(f"  alterado  {relativo}")
    for relativo in sorted(set(local) - set(origem)):
        print(f"  só aqui   {relativo}  (não apagado)")
    if not novos and not alterados:
        print("  nada a trazer")
    if aplicar:
        for relativo in novos + alterados:
            destino = destino_raiz / relativo
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origem[relativo], destino)
    return len(novos) + len(alterados)


def main() -> int:
    argumentos = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    argumentos.add_argument("--repo", required=True, help="repositório onde o harness está instalado")
    argumentos.add_argument("--aplicar", action="store_true", help="copia; sem ele, só mostra")
    opcoes = argumentos.parse_args()

    instalado = Path(opcoes.repo).resolve()
    if not (instalado / ".harness").is_dir() or not (instalado / ".claude").is_dir():
        print(f"{instalado} não tem .harness/ e .claude/: não é um repositório com o harness instalado",
              file=sys.stderr)
        return 1

    instalador = carregar_instalador()
    contrato = arquivos_do_contrato(instalado, instalador.CONTRATO)
    nucleo = arquivos_do_nucleo(instalado / ".harness", instalador.PIPELINE_CODIGO)

    print(f"núcleo instalado {versao(instalado / '.harness/nucleo.json')}; "
          f"neste repositório {versao(NUCLEO / 'nucleo.json')}")
    total = relatar("contrato Claude Code", contrato,
                    arquivos_do_contrato(CAMADA, instalador.CONTRATO), CAMADA, opcoes.aplicar)
    total += relatar("núcleo", nucleo,
                     arquivos_do_nucleo(NUCLEO, instalador.PIPELINE_CODIGO), NUCLEO, opcoes.aplicar)

    if total == 0:
        print("\nnada a trazer: este repositório já tem a versão instalada")
    elif opcoes.aplicar:
        print(f"\n{total} arquivo(s) copiado(s). Confira com `git status` e `git diff` antes do commit.")
    else:
        print(f"\n{total} arquivo(s) a trazer. Rode de novo com --aplicar para copiar.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
