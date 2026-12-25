#!/usr/bin/env python3
"""Liga a sessão do Claude Code à parte (ou ao raiz) do /reuso-granular, como hook UserPromptSubmit.

As partes de uma árvore rodam em paralelo no mesmo checkout, cada uma dona dos arquivos dela. O portão só sabe qual
sessão é qual parte por este vínculo: a sessão em que o humano (ou o raiz, ao abrir a sessão) digita
`/reuso-granular --parte <slug>` vira a sessão daquela parte, e qualquer outra forma do comando liga a sessão ao raiz.
Abrir a mesma parte em outra sessão transfere o vínculo: uma parte tem um escritor só.

Nunca bloqueia: sem `.harness/`, sem o módulo da árvore ou com erro, sai com 0 e o portão segue fechado para partes.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

for _fluxo in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portao_escrita import carregar_arvore, resolver_raiz  # noqa: E402

RE_COMANDO = re.compile(r"^\s*/reuso-granular\b(?P<resto>.*)$", re.DOTALL)
RE_SLUG = re.compile(r"^[\w.-]+$")


def ler_vinculo(prompt: str) -> tuple[str, str | None] | None:
    """(papel, slug) que o prompt declara, ou None quando não é /reuso-granular."""
    achado = RE_COMANDO.match(prompt or "")
    if not achado:
        return None
    palavras = achado.group("resto").split()
    if len(palavras) >= 2 and palavras[0] == "--parte" and RE_SLUG.match(palavras[1]):
        return "parte", palavras[1]
    if palavras and palavras[0].startswith("--") and palavras[0] != "--responder" and len(palavras) >= 2 \
            and RE_SLUG.match(palavras[1]):
        return "raiz", palavras[1]
    return "raiz", None


def main() -> int:
    try:
        entrada = json.load(sys.stdin)
        declarado = ler_vinculo(entrada.get("prompt", ""))
        sessao = entrada.get("session_id")
        if declarado is None or not sessao:
            return 0
        raiz = resolver_raiz(Path(entrada.get("cwd") or "."), None)
        arvore = carregar_arvore(raiz)
        if arvore is None:
            return 0
        papel, slug = declarado
        arvore.vincular(raiz / ".harness", sessao, slug, papel)
        if papel == "parte":
            print(f"harness: esta sessão é a da parte {slug}. O portão libera para ela só os arquivos da lista dessa "
                  "parte; arquivo de outra parte é recusado.")
        else:
            print("harness: esta sessão é do raiz do /reuso-granular. Ela não escreve código; grava trabalhos neste "
                  "repositório e nos listados em `repositorios:` do raiz.")
    except Exception as erro:  # nunca bloqueia o prompt
        print(f"harness: vínculo de sessão não gravado ({erro.__class__.__name__}: {erro})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
