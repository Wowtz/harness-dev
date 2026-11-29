#!/usr/bin/env python3
"""Remove arquivo CRIADO na unidade (não rastreado pelo git) e autorizado por trabalho aprovado ou concluído sem commit.

O agente não apaga: `rm` está negado e o Write não remove. Criar arquivo errado numa unidade e não poder desfazê-lo
travava a entrega. Este script é o caminho: só tira o que o próprio trabalho criou e o git nunca viu.

Recusa (saída 2): arquivo rastreado (reverter o que já existe é decisão do humano), fora do repositório, dentro de
.harness/, diretório, ou que nenhum trabalho aprovado/concluído lista. Arquivo marcado `[confirmar]` também recusa:
o humano decide.

Uso:  python .harness/remover_criado.py <arquivo> [<arquivo> ...] [--trabalho <slug>] [--simular]
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import arvore_trabalhos  # noqa: E402

RE_VIVO = re.compile(r"^\s*veredito:\s*(aprovado|concluido)\s*$", re.MULTILINE)
RE_CAMINHO = re.compile(r"[`\"']([^`\"'\n]+\.[A-Za-z0-9]{1,8})[`\"']")


def secao_arquivos(texto: str) -> str:
    try:
        import validar_entrega
        return validar_entrega.secao_arquivos(texto) or ""
    except Exception:
        return texto


def trabalhos(pasta: Path, slug: str | None, raiz: Path) -> list[Path]:
    """Trabalhos vivos que valem neste checkout: o raiz do /reuso-granular nunca, a parte só no checkout dela."""
    alvos = [pasta / "trabalhos" / f"{slug}.md"] if slug else sorted((pasta / "trabalhos").glob("*.md"))
    vivos = [t for t in alvos if t.is_file() and RE_VIVO.search(t.read_text(encoding="utf-8", errors="replace"))]
    todos = arvore_trabalhos.trabalhos(pasta)
    return [t for t in vivos if t.stem not in todos
            or arvore_trabalhos.motivo_sem_autoridade(todos[t.stem], pasta, raiz, todos,
                                                      arvore_trabalhos.ESTADOS_DO_PAI_PARA_VALIDAR) is None]


def listado(rel: str, pasta: Path, slug: str | None, raiz: Path) -> tuple[bool, bool]:
    """(algum trabalho vivo lista o arquivo, a linha dele pede [confirmar])."""
    achou = confirmar = False
    for trabalho in trabalhos(pasta, slug, raiz):
        texto = trabalho.read_text(encoding="utf-8", errors="replace").replace("\\", "/")
        corpo = secao_arquivos(texto).strip() or texto
        for linha in corpo.splitlines():
            if rel in [c.strip() for c in RE_CAMINHO.findall(linha)]:
                achou = True
                confirmar = confirmar or "[confirmar]" in linha.lower()
    return achou, confirmar


def rastreado(raiz: Path, rel: str) -> bool:
    return subprocess.run(["git", "ls-files", "--error-unmatch", "--", rel], cwd=raiz, capture_output=True).returncode == 0


def remover(raiz: Path, arquivo: str, slug: str | None, simular: bool) -> tuple[bool, str]:
    pasta = raiz / ".harness"
    alvo = (Path(arquivo) if Path(arquivo).is_absolute() else Path.cwd() / arquivo)
    try:
        rel = alvo.resolve().relative_to(raiz.resolve()).as_posix()
    except (ValueError, OSError):
        return False, f"{arquivo}: fora do repositório"
    if rel.startswith(".harness/"):
        return False, f"{rel}: .harness/ não se apaga por aqui"
    if alvo.is_symlink() or not alvo.is_file():
        return False, f"{rel}: não é um arquivo regular que exista"
    if rastreado(raiz, rel):
        return False, (f"{rel}: já é rastreado pelo git — não foi criado nesta unidade. Desfazer o que já existe é decisão "
                       "do humano (git checkout/restore), não do agente")
    achou, confirmar = listado(rel, pasta, slug, raiz)
    if not achou:
        return False, f"{rel}: nenhum trabalho aprovado ou concluído sem commit lista este arquivo"
    if confirmar:
        return False, f"{rel}: marcado [confirmar] no trabalho — o humano decide a remoção"
    if not simular:
        alvo.unlink()
        pai = alvo.parent
        while pai != raiz.resolve() and pai.is_dir() and not any(pai.iterdir()):
            pai.rmdir()
            pai = pai.parent
    return True, f"{rel}: {'removeria' if simular else 'removido'} (criado nesta unidade, nunca rastreado)"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("arquivos", nargs="+")
    ap.add_argument("--trabalho", default=None, help="slug do trabalho que criou o arquivo (padrão: qualquer vivo)")
    ap.add_argument("--simular", action="store_true")
    a = ap.parse_args()
    raiz = arvore_trabalhos.raiz_do_script(__file__)
    codigo = 0
    for arquivo in a.arquivos:
        ok, msg = remover(raiz, arquivo, a.trabalho, a.simular)
        print(("ok: " if ok else "recusado: ") + msg)
        codigo = codigo or (0 if ok else 2)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
