#!/usr/bin/env python3
"""Registra uma linha de telemetria da tarefa em `.harness/telemetria-tarefas.jsonl`.

O arquivo é do repositório, não do pacote: o instalador nunca o sobrescreve, e o instalador do Kiro o preserva.
Telemetria nunca para um trabalho: qualquer falha vira aviso e a saída é sempre 0.

Uso (campos em `chave=valor`; os de `telemetria.md` primeiro, e qualquer outro que ajude a calibrar):
  python .harness/telemetria.py task="CL-617 (parte, implementação, modelo haiku)" reuso=sim arquivos=12 nos=8 \
      fora_do_mapa=1 perguntas=2
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

DESTINO = Path(__file__).resolve().parent / "telemetria-tarefas.jsonl"


def valor(texto: str):
    try:
        return int(texto)
    except ValueError:
        return texto


def linha(argumentos: list[str]) -> dict:
    registro = {"data": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    soltos = []
    for argumento in argumentos:
        chave, separador, conteudo = argumento.partition("=")
        if separador and chave.strip():
            registro[chave.strip()] = valor(conteudo.strip())
        else:
            soltos.append(argumento)
    if soltos:
        registro["nota"] = " ".join(soltos)
    return registro


def main() -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    if not sys.argv[1:] or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        registro = linha(sys.argv[1:])
        with DESTINO.open("a", encoding="utf-8") as arquivo:
            arquivo.write(json.dumps(registro, ensure_ascii=False) + "\n")
        print(f"telemetria registrada em .harness/{DESTINO.name}")
    except Exception as erro:
        print(f"telemetria não registrada ({erro.__class__.__name__}: {erro}); siga — telemetria nunca para um "
              "trabalho. Guarde a linha no bastão do trabalho.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
