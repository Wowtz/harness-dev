#!/usr/bin/env python3
"""Requisitos de estado do trabalho do /reuso: o que tem de estar provado no mapa antes de `pendente` e `aprovado`.

- Bugfix: `## Causa raiz` com `símbolo@hash` que confere com o catálogo atual, e `porta:` cujo fluxo forward
  (o mesmo do harness_fluxo) alcança a causa. Vale mesmo quando o humano colou o diff da correção: diff não é causa.
- Todo trabalho: transversal de grau ≥ 50 sem anotação curada (com `arquivo:linha`) no fluxo das portas, ou na
  cadeia de bases dos tipos dos arquivos autorizados, é lacuna bloqueante — a base que envolve o fluxo (try/catch,
  transação, retry) decide o comportamento e não aparece como passo.

Sem lacuna, grava `trabalhos/<slug>.requisitos.json`, o atestado que o portão confere ao gravar `pendente`/`aprovado`
(vale para a causa raiz, as portas e os arquivos autorizados desta versão, e para o catálogo desta geração).

Uso: python .harness/requisitos_trabalho.py <slug>     (saída 0 sem lacuna; 1 com lacuna; 2 sem trabalho ou catálogo)
"""
from __future__ import annotations

import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))

import arvore_trabalhos as arvore  # noqa: E402

PROFUNDIDADE = 8


def _resolver_simbolo(cat: dict, simbolo: str) -> dict | None:
    nos = cat["nos"]
    exato = next((n for n in nos if n["id"] == simbolo), None)
    if exato:
        return exato
    return next((n for n in nos if n["id"].endswith("." + simbolo) or n["id"].split("__sig_")[0] == simbolo
                 or n["id"].split("__sig_")[0].endswith("." + simbolo)), None)


def _confere_hash(no: dict, valor: str) -> bool:
    hashes = {no.get("hash")} | {d.get("hash") for d in no.get("declaracoes") or [] if isinstance(d, dict)}
    return any(h and (h.startswith(valor) or valor.startswith(h)) for h in hashes)


def conferir(pasta: Path, slug: str) -> tuple[list[str], list[str], dict]:
    """(lacunas, notas, resumo do atestado)."""
    import extrair
    texto = (pasta / "trabalhos" / f"{slug}.md").read_text(encoding="utf-8", errors="replace")
    lacunas = list(arvore.lacunas_estruturais(texto))
    notas: list[str] = []
    cat = extrair.carregar_json(pasta / "catalogo.json")
    if not cat:
        raise FileNotFoundError("sem catalogo.json: rode `python .harness/extrair.py` antes")
    extrair.recarregar_curadas(cat, pasta)
    anot = extrair.anotacoes_por_simbolo(pasta / "anotacoes.md")
    bugfix = arvore.tipo_do_trabalho(texto) == "bugfix"

    causas = []
    for simbolo, valor in arvore.causas(texto) if bugfix else []:
        no = _resolver_simbolo(cat, simbolo)
        if no is None:
            lacunas.append(f"causa raiz `{simbolo}@{valor}` não está no catálogo (harness_no do símbolo, não de memória)")
        elif not _confere_hash(no, valor):
            lacunas.append(f"causa raiz `{simbolo}@{valor}`: o hash atual é `{no.get('hash')}` — o código mudou depois "
                           "da fotografia; releia o símbolo e refaça a causa")
        else:
            causas.append(no)

    criticas: dict[str, dict] = {}
    alcancados: set[str] = set()
    portas_ok = []
    for porta in arvore.portas(texto):
        origens = extrair.resolver_entrada(cat, porta)
        if len(origens) != 1:
            lacunas.append(f"porta `{porta}` " + ("não está no mapa" if not origens else
                                                  f"é ambígua ({', '.join(origens[:4])})")
                           + ": use `VERBO /rota` ou o id do símbolo de entrada")
            continue
        passos = extrair.fluxo(cat, origens[0], PROFUNDIDADE)
        tipos, transversais = extrair.transversais_no_fluxo(cat, passos)
        alcancados |= {p[1] for p in passos} | tipos
        portas_ok.append(porta)
        notas.append(f"porta `{porta}` → `{origens[0]}`: {len(passos)} passo(s), {len(transversais)} transversal(is) no caminho")
        for t in extrair.lacunas_de_transversal(transversais, anot):
            criticas.setdefault(t["id"], {**t, "_onde": f"no fluxo de `{porta}`"})

    for no in causas:
        if portas_ok and not ({no["id"], extrair.dono_no_catalogo(no) or ""} & alcancados):
            lacunas.append(f"causa raiz `{no['id']}` não está no fluxo de {', '.join(f'`{p}`' for p in portas_ok)} "
                           "segundo o mapa: prove a ligação lendo (arquivo:linha) e cure com harness_curar_aresta, "
                           "ou a causa está em outro lugar")

    autorizados = _arquivos_autorizados(pasta, slug)
    tipos_da_lista = [n for n in cat["nos"] if n.get("arquivo") in autorizados and n.get("kind") not in extrair.KINDS_MEMBRO]
    _, transversais_da_lista = extrair.tipos_e_bases(cat, tipos_da_lista)
    for t in extrair.lacunas_de_transversal(transversais_da_lista, anot):
        criticas.setdefault(t["id"], {**t, "_onde": "na cadeia de bases dos arquivos autorizados"})

    for t in criticas.values():
        lacunas.append(f"transversal `{t['id']}` ({t['transversal']}, grau {t.get('grau_entrada', 0)}) {t['_onde']} sem "
                       f"anotação curada: leia {t.get('arquivo')}:{t.get('linha')} e grave em `anotacoes.md`: "
                       f"- `{t['id']}` — [transversal] <efeito: o que captura, engole, transaciona, repete ou devolve> "
                       "(<arquivo>:<linha>)")
    resumo = {"tipo": arvore.tipo_do_trabalho(texto), "portas": portas_ok,
              "causas": [f"{n['id']}@{n.get('hash')}" for n in causas]}
    return lacunas, notas, resumo


def _arquivos_autorizados(pasta: Path, slug: str) -> set[str]:
    import validar_entrega
    try:
        return set(validar_entrega.arquivos_autorizados(pasta, slug))
    except validar_entrega.Ambiente:
        return set()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    slug = argv[0].removesuffix(".md")
    if not (PASTA / "trabalhos" / f"{slug}.md").is_file():
        print(f"não achei .harness/trabalhos/{slug}.md")
        return 2
    try:
        lacunas, notas, resumo = conferir(PASTA, slug)
    except FileNotFoundError as erro:
        print(str(erro))
        return 2
    texto = (PASTA / "trabalhos" / f"{slug}.md").read_text(encoding="utf-8", errors="replace")
    print(f"# Requisitos do trabalho {slug} (tipo {resumo['tipo'] or '?'})")
    print("\n".join(f"- {n}" for n in notas) or "- nenhuma porta declarada (`porta:`)")
    if lacunas:
        print(f"\nLACUNAS ({len(lacunas)}) — o trabalho fica em `elaboracao` até resolver todas:")
        print("\n".join(f"- {lacuna}" for lacuna in lacunas))
        return 1
    destino = arvore.gravar_atestado(PASTA, slug, texto, resumo)
    print(f"\nsem lacuna: atestado em .harness/trabalhos/{destino.name}. O trabalho pode entrar em `pendente`; mudar causa "
          "raiz, portas ou arquivos autorizados, ou regenerar o catálogo, pede rodar de novo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
