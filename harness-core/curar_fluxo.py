#!/usr/bin/env python3
"""Fecha lacunas de fluxo no uso: a próxima consulta já sai ponta a ponta.

Dois níveis, porque lacuna isolada e lacuna sistêmica pedem respostas diferentes:

1. Ligação curada (`.harness/arestas-curadas.jsonl`): uma aresta que o parser não
   enxerga — reflexão, DI por configuração, despacho indireto. Quem acha a lacuna e
   tem evidência inequívoca (arquivo:linha) grava; dúvida de intenção vai ao humano.
   Cada ligação guarda o hash das duas pontas: se o código mudar, ela deixa de valer
   e volta como suspeita (`--listar-suspeitas`), em vez de mentir em silêncio.

2. Padrão (`.harness/padroes-fluxo.json`): a MESMA lacuna se repetindo — por exemplo,
   todo handler que herda de uma base do framework interno. Uma regra corrige todas.
   Muda todos os fluxos, então é decisão humana: só grava com `--aprovado-por`.
   `--sugerir-padroes` encontra as candidatas sozinho.

As ligações entram no grafo na próxima extração e já valem, na hora, para
`extrair.py --fluxo` e `--impacto`.

Uso:
  python .harness/curar_fluxo.py --de <id> --para <id> --tipo chama --evidencia "Pedido.cs:42 chama via reflexão" --autor agente:explicar
  python .harness/curar_fluxo.py --remover --de <id> --para <id> --tipo chama --autor humano:Walter
  python .harness/curar_fluxo.py --listar | --listar-suspeitas | --listar-padroes
  python .harness/curar_fluxo.py --sugerir-padroes
  python .harness/curar_fluxo.py --padrao-base ApplicationQueryCommandBase --trata-argumento 1 --aprovado-por Walter
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

TIPOS = ("chama", "trata-casada", "injeta", "http-casada", "publica-em", "consome-de")
RE_ARQUIVO_LINHA = re.compile(r"[\w\-./\\]+\.[A-Za-z0-9]{1,6}:\d+")
ARESTAS = "arestas-curadas.jsonl"
PADROES = "padroes-fluxo.json"


class Recusa(Exception):
    pass


def agora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")


def carregar_catalogo(pasta: Path) -> dict:
    caminho = pasta / "catalogo.json"
    if not caminho.exists():
        raise Recusa("sem catalogo.json — rode a extração primeiro")
    return json.loads(caminho.read_text(encoding="utf-8-sig"))


def gravar_atomico(caminho: Path, conteudo: str) -> None:
    temporario = caminho.with_name(f".{caminho.name}.{os.getpid()}.tmp")
    temporario.write_text(conteudo, encoding="utf-8", newline="\n")
    os.replace(temporario, caminho)


def ler_curadas(pasta: Path) -> dict[tuple, dict]:
    caminho = pasta / ARESTAS
    vigentes: dict[tuple, dict] = {}
    if caminho.exists():
        for linha in caminho.read_text(encoding="utf-8-sig").splitlines():
            if linha.strip():
                item = json.loads(linha)
                vigentes[(item["de"], item["para"], item["tipo"])] = item
    return {k: v for k, v in vigentes.items() if not v.get("removida")}


def curar(pasta: Path, de: str, para: str, tipo: str, evidencia: str, autor: str) -> dict:
    if tipo not in TIPOS:
        raise Recusa(f"tipo deve ser um de {list(TIPOS)}")
    if not RE_ARQUIVO_LINHA.search(evidencia or ""):
        raise Recusa("a evidência precisa citar ao menos um arquivo:linha (ex.: Pedido.cs:42)")
    if not autor or not re.match(r"^(agente|humano):\S+", autor):
        raise Recusa("autor deve ser 'agente:<quem>' ou 'humano:<nome>'")
    por_id = {n["id"]: n for n in carregar_catalogo(pasta)["nos"]}
    faltando = [s for s in (de, para) if s not in por_id]
    if faltando:
        raise Recusa(f"não está no catálogo: {faltando} — use o id exato que harness_buscar/harness_no devolvem")
    item = {"de": de, "para": para, "tipo": tipo, "evidencia": evidencia, "autor": autor, "quando": agora(),
            "hash_de": por_id[de].get("hash"), "hash_para": por_id[para].get("hash")}
    acrescentar(pasta / ARESTAS, item)
    return item


def remover(pasta: Path, de: str, para: str, tipo: str, autor: str) -> None:
    if (de, para, tipo) not in ler_curadas(pasta):
        raise Recusa("essa ligação não está curada")
    acrescentar(pasta / ARESTAS, {"de": de, "para": para, "tipo": tipo, "removida": True,
                                  "autor": autor, "quando": agora()})


def acrescentar(caminho: Path, item: dict) -> None:
    anterior = caminho.read_text(encoding="utf-8-sig") if caminho.exists() else ""
    if anterior and not anterior.endswith("\n"):
        anterior += "\n"
    gravar_atomico(caminho, anterior + json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")


def sugerir_padroes(pasta: Path, minimo: int = 3) -> list[dict]:
    """Lacuna sistêmica: mensagens despachadas sem handler ligado, cujas classes que as
    tratam herdam da MESMA base genérica. Cada base que se repete vira um candidato."""
    cat = carregar_catalogo(pasta)
    casadas = {a["de"] for a in cat["arestas"] if a["tipo"] == "trata-casada"}
    sem_handler = Counter(a["para"].split(".")[-1] for a in cat["arestas"]
                          if a["tipo"] == "despacha" and a["de"] not in casadas)
    if not sem_handler:
        return []
    candidatos: dict[tuple, list] = defaultdict(list)
    for n in cat["nos"]:
        for base in n.get("bases") or []:
            nome_base = re.sub(r"<.*", "", base).split(".")[-1].strip()
            miolo = base[base.find("<") + 1:base.rfind(">")] if "<" in base else ""
            args, atual, prof = [], "", 0
            for ch in miolo:
                prof += (ch == "<") - (ch == ">")
                if ch == "," and prof == 0:
                    args.append(atual.strip())
                    atual = ""
                else:
                    atual += ch
            if atual.strip():
                args.append(atual.strip())
            for posicao, arg in enumerate(args, 1):
                if re.sub(r"<.*", "", arg).split(".")[-1] in sem_handler:
                    candidatos[(nome_base, posicao)].append(n["id"])
    ja = {p["base"] for p in listar_padroes(pasta)}
    return sorted(({"base": b, "trata_argumento": pos, "handlers": len(ids), "exemplos": ids[:3]}
                   for (b, pos), ids in candidatos.items() if len(ids) >= minimo and b not in ja),
                  key=lambda c: -c["handlers"])


def listar_padroes(pasta: Path) -> list[dict]:
    caminho = pasta / PADROES
    if not caminho.exists():
        return []
    return json.loads(caminho.read_text(encoding="utf-8-sig")).get("padroes", [])


def aprovar_padrao(pasta: Path, base: str, argumento: int, aprovado_por: str) -> dict:
    if not aprovado_por or aprovado_por.lower().startswith("agente"):
        raise Recusa("padrão muda todos os fluxos: só grava com --aprovado-por <nome do humano> depois do sim explícito")
    if argumento < 1:
        raise Recusa("--trata-argumento começa em 1")
    padroes = [p for p in listar_padroes(pasta) if p.get("base") != base]
    novo = {"base": base, "trata_argumento": argumento, "aprovado_por": aprovado_por, "quando": agora()}
    padroes.append(novo)
    gravar_atomico(pasta / PADROES, json.dumps({"padroes": padroes}, ensure_ascii=False, indent=2) + "\n")
    return novo


def main() -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser(description="Fecha lacunas de fluxo: ligação curada ou padrão aprovado.")
    ap.add_argument("--raiz", default=None)
    ap.add_argument("--de")
    ap.add_argument("--para")
    ap.add_argument("--tipo", choices=TIPOS)
    ap.add_argument("--evidencia")
    ap.add_argument("--autor")
    ap.add_argument("--remover", action="store_true")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--listar-suspeitas", action="store_true")
    ap.add_argument("--listar-padroes", action="store_true")
    ap.add_argument("--sugerir-padroes", action="store_true")
    ap.add_argument("--padrao-base")
    ap.add_argument("--trata-argumento", type=int, default=1)
    ap.add_argument("--aprovado-por")
    args = ap.parse_args()
    if not (args.listar or args.listar_suspeitas or args.listar_padroes or args.sugerir_padroes):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from arvore_trabalhos import recusar_em_worktree
        recusar_em_worktree(__file__, "curar_fluxo.py (grava curadoria de fluxo)")
    raiz = Path(args.raiz).resolve() if args.raiz else Path(__file__).resolve().parent.parent
    pasta = raiz / ".harness"
    try:
        if args.listar:
            curadas = ler_curadas(pasta)
            print(f"{len(curadas)} ligação(ões) curada(s)")
            for item in curadas.values():
                print(f"- {item['de']} --{item['tipo']}--> {item['para']} · {item.get('evidencia')} · {item.get('autor')}")
        elif args.listar_suspeitas:
            suspeitas = carregar_catalogo(pasta).get("arestas_curadas_suspeitas") or []
            print(f"{len(suspeitas)} ligação(ões) curada(s) suspeita(s)")
            for s in suspeitas:
                print(f"- {s['de']} --{s['tipo']}--> {s['para']}: {s['motivo']} · evidência antiga: {s.get('evidencia')}")
        elif args.listar_padroes:
            for p in listar_padroes(pasta):
                print(f"- base {p['base']} trata o argumento {p['trata_argumento']} · aprovado por {p.get('aprovado_por')} em {p.get('quando')}")
        elif args.sugerir_padroes:
            candidatos = sugerir_padroes(pasta)
            if not candidatos:
                print("nenhum padrão candidato: não há lacuna de handler que se repita")
            for c in candidatos:
                print(f"- base {c['base']} · argumento {c['trata_argumento']} · {c['handlers']} handler(s) ligaria(m) · ex.: {', '.join(c['exemplos'])}")
            if candidatos:
                print("\nAprovar é decisão humana (muda todos os fluxos). Depois do sim explícito:\n"
                      "  python .harness/curar_fluxo.py --padrao-base <base> --trata-argumento <n> --aprovado-por <nome>")
        elif args.padrao_base:
            p = aprovar_padrao(pasta, args.padrao_base, args.trata_argumento, args.aprovado_por or "")
            print(f"padrão gravado: base {p['base']} trata o argumento {p['trata_argumento']} · vale a partir da próxima extração")
        elif args.remover:
            remover(pasta, args.de, args.para, args.tipo, args.autor or "")
            print("ligação removida")
        elif args.de and args.para and args.tipo:
            item = curar(pasta, args.de, args.para, args.tipo, args.evidencia or "", args.autor or "")
            print(f"ligação curada: {item['de']} --{item['tipo']}--> {item['para']} · já vale para --fluxo/--impacto; "
                  "entra no grafo na próxima extração")
        else:
            ap.print_help()
            return 2
        return 0
    except Recusa as exc:
        print(f"recusado: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
