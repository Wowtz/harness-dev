#!/usr/bin/env python3
"""Mede o extrator em repositórios .NET reais (precisão de despacho, evento de domínio, armadilhas).

Disciplina: toda ligação nova do extrator se prova em ≥2 repositórios reais que têm o padrão e dá
zero num controle que não tem. Este script clona (raso) o corpus, instala o núcleo em `.harness/`
de cada um, extrai e imprime as contagens; com `--antigo <pasta do núcleo>` compara com outra versão.

Com `--consultas`, mede também o que a 2.12 acrescentou, tratando todo arquivo de produção como novo: catálogo de
índices, consultas ao banco, N+1, filtro não-sargável, pendência de índice e os detectores de cancelamento e de
consistência — com amostras de cada achado para conferir à mão (falso positivo custa mais que silêncio). Desde a 2.15,
também os do CL-573 (catch morto em agregado, chave única sob filtro global e, nos testes, mock de agregado que lança)
e, na extração, quantos transversais saem "NÃO REGISTRADO".

Uso:
  python ferramentas/medir_corpus.py --pasta /tmp/corpus
  python ferramentas/medir_corpus.py --pasta /tmp/corpus --antigo /tmp/nucleo-2.9.1/harness-core
  python ferramentas/medir_corpus.py --pasta /tmp/corpus --consultas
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
    "dotnet-architecture/eShopOnWeb": "EF Core com migrações, especificações e repositório genérico",
    "JamesNK/Newtonsoft.Json": "controle: sem MediatR, sem EF — despacho, armadilhas e consultas devem dar zero",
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
            "armadilhas": Counter(a["tipo"] for a in cat.get("armadilhas", [])).most_common(),
            "nao_registrado": Counter(n.get("transversal") for n in cat["nos"] if n.get("nao_registrado")).most_common(),
            "trata_cadeia_generica": sum(a.get("origem") == "cadeia-generica" for a in arestas)}


def medir_consultas(repo: Path, amostras: int = 3) -> dict:
    """Detectores da 2.12+ sobre todo .cs de produção, como se fosse novo (o pior caso de ruído)."""
    sys.path.insert(0, str(repo / ".harness"))
    import consultas_codigo as cc
    import regras_codigo as rc
    cat = json.loads((repo / ".harness" / "catalogo.json").read_text(encoding="utf-8"))
    dbsets, conhecidos = cat.get("dbsets") or {}, cc.indices_conhecidos(cat, repo / ".harness")
    cfg = rc.config_regras(None, repo)
    arquivos = [l for l in subprocess.run(["git", "ls-files", "*.cs"], cwd=repo, capture_output=True, text=True).stdout.splitlines()
                if not rc.RE_TESTE_ARQUIVO.search(l) and "/Migrations/" not in l]
    contagem, exemplos = Counter(), {}
    def anotar(tipo, rel, linha, texto):
        contagem[tipo] += 1
        exemplos.setdefault(tipo, [])
        if len(exemplos[tipo]) < amostras:
            exemplos[tipo].append(f"{rel}:{linha} {texto[:140]}")
    for rel in arquivos:
        try:
            texto = (repo / rel).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for c in cc.consultas(texto, dbsets):
            contagem["consultas"] += 1
            for linha, trecho in c["nao_sargavel"]:
                anotar("nao-sargavel", rel, linha, trecho)
            for mensagem in cc.formas_caras(c, set(cat["colecoes"]) if "colecoes" in cat else None, cfg.get("_fatos")):
                anotar(mensagem.split(" em ")[0], rel, c["linha"], mensagem)
            achado = cc.avaliar_indices(c, conhecidos)
            if achado:
                anotar(achado["tipo"], rel, c["linha"], achado["mensagem"])
        for linha, mensagem in cc.n_mais_um(texto, None, dbsets):
            anotar("n+1", rel, linha, mensagem)
        for detector in ("token-de-cancelamento", "token-descartado", "sql-concatenado", "escrita-dupla",
                         "transacao-com-retry", "catch-morto-em-agregado", "chave-unica-sob-filtro"):
            for linha, trecho in rc.detectar(texto, rel, detector, cfg):
                chave = detector if detector not in ("token-de-cancelamento",) else (
                    "token:sem" if "sem CancellationToken" in trecho else "token:nao-repassado" if "não repassado" in trecho
                    else "token:descartado" if "descartado" in trecho else "token:campo")
                anotar(chave, rel, linha, trecho)
    testes = [l for l in subprocess.run(["git", "ls-files", "*.cs"], cwd=repo, capture_output=True, text=True).stdout.splitlines()
              if rc.RE_TESTE_ARQUIVO.search(l)]
    for rel in testes:
        try:
            texto = (repo / rel).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for linha, trecho in rc.detectar(texto, rel, "mock-agregado-lanca", cfg):
            anotar("mock-agregado-lanca", rel, linha, trecho)
    return {"indices": {"entidades": len(cat.get("indices") or {}), "dbsets": len(dbsets),
                        "com_filtro_global": sum(bool(i.get("filtros_globais")) for i in conhecidos.values()),
                        "unicos_parciais": sum(bool(x.get("filtro")) for i in conhecidos.values() for x in i.get("indices") or []),
                        "fontes": Counter(f for i in (cat.get("indices") or {}).values() for f in i.get("fontes", [])).most_common()},
            "fatos": cfg.get("_fatos"), "contagem": dict(contagem), "exemplos": exemplos}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pasta", required=True, help="onde ficam (ou serão clonados) os repositórios do corpus")
    ap.add_argument("--antigo", help="pasta de outro harness-core para comparar")
    ap.add_argument("--consultas", action="store_true",
                    help="mede também índices, consultas, N+1, formas caras, SQL concatenado e cancelamento (2.12+)")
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
        if args.consultas:
            print(f"  consultas: {json.dumps(medir_consultas(destino), ensure_ascii=False, indent=1)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
