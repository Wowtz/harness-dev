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
import sys
from pathlib import Path


for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


# Uma fonte só para "o que está sujo" (a fotografia é gravada pelo estado_sessao) e para "o que é a
# lista fechada" (o portão autoriza por ela). Leituras diferentes nas duas metades faziam arquivo
# liberado na entrada virar alarme na saída, e o contrário.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from estado_sessao import GitIndisponivel, arquivo_baseline, sujos as _sujos  # noqa: E402
from portao_escrita import carregar_arvore, secao_arquivos  # noqa: E402


def sujos(raiz: Path) -> set[str]:
    return set(_sujos(raiz))


RE_VEREDITO_VIVO = re.compile(r"^\s*veredito:\s*(aprovado|concluido)\s*$", flags=re.MULTILINE)


def autorizados(raiz: Path) -> tuple[set[str], list[str]]:
    """União dos arquivos citados pelos trabalhos aprovados e pelos concluídos, e quais trabalhos são.

    Só o que está sujo é comparado, então o concluído cujo commit ainda não saiu continua autorizando
    os arquivos dele (concluir antes do commit não pode virar alarme), e o que já foi commitado nem
    chega aqui. O portão de escrita continua lendo só os aprovados: concluído não autoriza escrita nova.
    No worktree de uma parte do /reuso-granular, só a parte ligada a ele conta."""
    pasta = raiz / ".harness" / "trabalhos"
    arquivos: set[str] = set()
    slugs: list[str] = []
    if not pasta.is_dir():
        return arquivos, slugs
    arvore = carregar_arvore(raiz)
    so_desta_parte = arvore.slug_do_worktree(raiz / ".harness", raiz) if arvore and arvore.em_worktree(raiz) else None
    for arquivo in pasta.glob("*.md"):
        texto = arquivo.read_text(encoding="utf-8", errors="replace")
        if not RE_VEREDITO_VIVO.search(texto):
            continue
        if arvore is not None and arvore.em_worktree(raiz) and arquivo.stem != so_desta_parte:
            continue
        slugs.append(arquivo.stem)
        escopo = (secao_arquivos(texto) or "").strip() or texto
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

    baseline_arquivo = arquivo_baseline(raiz)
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

    novos = {c for c in agora - base if c != ".harness" and not c.startswith(".harness/")}
    if not novos:
        return 0

    permitidos, slugs = autorizados(raiz)
    fora = sorted(
        c for c in novos
        if c not in permitidos and not any(c.endswith(p) or p.endswith(c) for p in permitidos)
    )
    if not fora:
        return 0

    alvo = f"trabalho(s) aprovado(s) ou concluído(s) sem commit: {', '.join(slugs)}" if slugs else "nenhum trabalho aprovado nesta sessão"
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
