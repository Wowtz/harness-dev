#!/usr/bin/env python3
"""Detecção depois da escrita (hook PostToolUse).

O portão previne o que passa pela fronteira de ferramenta. O que escapa dela — um script
que o agente mandou rodar e que grava arquivo por dentro — nenhum lista de comandos alcança.
Este hook não previne: ele compara o que ficou sujo com a fotografia do início da sessão e
com a lista fechada do trabalho aprovado, e devolve a diferença como aviso ao agente.

Prevenção onde dá, detecção onde não dá.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path


for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


class GitIndisponivel(Exception):
    pass


def sujos(raiz: Path) -> set[str]:
    try:
        processo = subprocess.run(
            ["git", "status", "--porcelain"], cwd=raiz, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=15,
        )
    except Exception as erro:
        raise GitIndisponivel(erro.__class__.__name__) from erro
    if processo.returncode != 0:
        raise GitIndisponivel((processo.stderr or "").strip()[:80] or "codigo != 0")
    return {l[3:].strip().strip('"') for l in (processo.stdout or "").splitlines() if l[3:].strip()}


# Mesma secao que portao_escrita.lista_fechada usa. As duas metades do controle
# precisam concordar sobre o que e a lista fechada: o portao casava nome solto
# no documento inteiro e o detector so nome entre aspas, entao arquivo liberado
# na entrada virava alarme na saida.
SECAO_ARQUIVOS = re.compile(
    r"^[#\s>*-]*\**\s*Arquivos\s+autorizados\b.*?$(.*?)(?=^\s*#|^\s*-\s*\*\*|\Z)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)


def autorizados(raiz: Path) -> tuple[set[str], list[str]]:
    """União dos arquivos citados pelos trabalhos aprovados, e quais trabalhos são."""
    pasta = raiz / ".harness" / "trabalhos"
    arquivos: set[str] = set()
    slugs: list[str] = []
    if not pasta.is_dir():
        return arquivos, slugs
    for arquivo in pasta.glob("*.md"):
        texto = arquivo.read_text(encoding="utf-8", errors="replace")
        if not re.search(r"^\s*veredito:\s*aprovado\s*$", texto, flags=re.MULTILINE):
            continue
        slugs.append(arquivo.stem)
        achado = SECAO_ARQUIVOS.search(texto)
        escopo = (achado.group(1).strip() if achado else "") or texto
        arquivos.update(c.replace("\\", "/") for c in re.findall(r"[`\"']([^`\"'\n]+\.[A-Za-z0-9]{1,6})[`\"']", escopo))
    return arquivos, slugs


def main() -> int:
    try:
        entrada = json.load(sys.stdin)
    except Exception:
        return 0
    raiz = Path(entrada.get("cwd") or ".").resolve()
    h = raiz / ".harness"
    if not (h / "catalogo.json").exists():
        return 0

    baseline_arquivo = h / ".sessao-baseline.json"
    if not baseline_arquivo.exists():
        return 0  # sem fotografia inicial não há o que comparar; não invente alarme
    try:
        base = set(json.loads(baseline_arquivo.read_text(encoding="utf-8")).get("sujos", []))
    except Exception:
        return 0

    try:
        agora = sujos(raiz)
    except GitIndisponivel as erro:
        # Falhar em silencio aqui desligava a deteccao sem ninguem notar. O
        # portao declara "falha fechado"; esta metade nao pode falhar aberta e
        # muda.
        print(
            f"detecção do harness: git não respondeu ({erro}); nenhuma escrita foi "
            "verificada nesta chamada. Confira `git status` antes de concluir.",
            file=sys.stderr,
        )
        return 2

    novos = {c for c in agora - base if not c.startswith(".harness/")}
    if not novos:
        return 0

    permitidos, slugs = autorizados(raiz)
    fora = sorted(
        c for c in novos
        if c not in permitidos and not any(c.endswith(p) or p.endswith(c) for p in permitidos)
    )
    if not fora:
        return 0

    alvo = f"trabalho(s) aprovado(s): {', '.join(slugs)}" if slugs else "nenhum trabalho aprovado nesta sessão"
    print(
        "detecção do harness: arquivos mudaram nesta sessão fora da lista fechada — "
        + ", ".join(fora[:10])
        + f". {alvo}. Se a mudança é legítima, acrescente o arquivo ao trabalho e registre o porquê; "
        "se não é, reverta antes de continuar.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as erro:  # detecção não pode derrubar a sessão
        print(f"detecção do harness falhou ({erro.__class__.__name__}: {erro})", file=sys.stderr)
        raise SystemExit(0)
