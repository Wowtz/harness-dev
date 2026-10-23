#!/usr/bin/env python3
"""Mede o extrator em repositórios .NET reais (precisão de despacho, evento de domínio, armadilhas).

Disciplina: toda ligação nova do extrator se prova em ≥2 repositórios reais que têm o padrão e dá
zero num controle que não tem. Este script clona (raso) o corpus, instala o núcleo em `.harness/`
de cada um, extrai e imprime as contagens; com `--antigo <pasta do núcleo>` compara com outra versão.

Uso:
  python ferramentas/medir_corpus.py --pasta /tmp/corpus
  python ferramentas/medir_corpus.py --pasta /tmp/corpus --antigo /tmp/nucleo-2.9.1/harness-core
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

CORPUS = {
    "dotnet/eShop": "MediatR com comando por variável, eventos de domínio e de integração, Aspire",
    "jasontaylordev/CleanArchitecture": "MediatR, DependencyInjection por camada, template dotnet new",
    "ardalis/CleanArchitecture": "Mediator com ICommand/IQuery, eventos de domínio, SaveChanges sobrescrito",
    "JamesNK/Newtonsoft.Json": "controle: sem MediatR, sem EF — despacho e armadilhas devem dar zero",
}
NUCLEO = Path(__file__).resolve().parent.parent / "harness-core"


def medir(repo: Path, nucleo: Path) -> dict:
    h = repo / ".harness"
    shutil.rmtree(h, ignore_errors=True)
    shutil.copytree(nucleo, h, ignore=shutil.ignore_patterns("__pycache__"))
    exclude = repo / ".git" / "info" / "exclude"
    if ".harness/" not in (exclude.read_text() if exclude.exists() else ""):
        exclude.write_text((exclude.read_text() if exclude.exists() else "") + "\n.harness/\n")
    r = subprocess.run([sys.executable, str(h / "extrair.py")], cwd=repo, capture_output=True, text=True)
    if r.returncode:
        return {"erro": r.stderr.strip().splitlines()[-1][:300] if r.stderr.strip() else f"saída {r.returncode}"}
    cat = json.loads((h / "catalogo.json").read_text(encoding="utf-8"))
    arestas = cat["arestas"]
    tratados = {a["para"] for a in arestas if a["tipo"] == "trata"}
    despachos = [a for a in arestas if a["tipo"] == "despacha"]
    return {"despacha": len(despachos), "com_handler": sum(a["para"] in tratados for a in despachos),
            "evento_de_dominio": sum(a.get("origem") == "evento-de-dominio" for a in despachos),
            "sem_handler": Counter(a["para"] for a in despachos if a["para"] not in tratados).most_common(5),
            "armadilhas": Counter(a["tipo"] for a in cat.get("armadilhas", [])).most_common()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pasta", required=True, help="onde ficam (ou serão clonados) os repositórios do corpus")
    ap.add_argument("--antigo", help="pasta de outro harness-core para comparar")
    args = ap.parse_args()
    pasta = Path(args.pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    for nome, motivo in CORPUS.items():
        destino = pasta / nome.replace("/", "_")
        if not destino.exists():
            subprocess.run(["git", "clone", "-q", "--depth", "1", f"https://github.com/{nome}.git", str(destino)], check=True)
        print(f"\n## {nome} — {motivo}")
        versoes = ([("antigo", Path(args.antigo))] if args.antigo else []) + [("atual", NUCLEO)]
        for rotulo, nucleo in versoes:
            print(f"  {rotulo}: {json.dumps(medir(destino, nucleo), ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
