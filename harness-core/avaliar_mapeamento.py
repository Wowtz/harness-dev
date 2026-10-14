#!/usr/bin/env python3
"""Mede quanto cada modelo acerta no /mapear, contra um gabarito humano.

A escolha de modelo por tier (Haiku no médio e no econômico, Sonnet no forte)
era palpite. Isto a transforma em número: para cada símbolo do gabarito, compara
a classificação que um modelo gravou com a que o humano decidiu.

Duas fontes de classificação, que podem ser usadas juntas:
- o overlay (`mapa-semantico.jsonl`): o que cada modelo JÁ gravou em produção,
  sem gastar leitura nova. Vale o último evento por símbolo, se o hash ainda
  for o do gabarito;
- `--eventos`: envelopes de uma rodada de avaliação lado a lado (os mesmos
  símbolos lidos por Haiku e por Sonnet), gravados em `.harness/avaliacao-*.jsonl`.

Gabarito: `.harness/gabarito-mapeamento.jsonl`, dono humano, uma linha por símbolo:
  {"simbolo": "...", "hash": "...", "classe": "regra", "tier": "forte",
   "risco": "alto", "ambiguidade": "medio", "impacto": "alto", "nota": "..."}
`hash` é opcional: com ele, classificação de outra versão do corpo não conta.
Campos ausentes no gabarito não são avaliados.

Uso:
  python .harness/avaliar_mapeamento.py
  python .harness/avaliar_mapeamento.py --eventos .harness/avaliacao-haiku.jsonl .harness/avaliacao-sonnet.jsonl
  python .harness/avaliar_mapeamento.py --sugerir 40   # rascunho de gabarito para o humano revisar

Só lê. `--sugerir` imprime na saída; quem grava o gabarito é o humano.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

CAMPOS = ("classe", "tier", "risco", "ambiguidade", "impacto")
ORDEM_TIER = {"deterministico": 0, "economico": 1, "medio": 2, "forte": 3}


def ler_jsonl(caminho: Path) -> list[dict]:
    linhas = []
    for numero, linha in enumerate(caminho.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not linha.strip():
            continue
        try:
            objeto = json.loads(linha)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{caminho.name} linha {numero}: JSON inválido ({exc.msg})")
        if isinstance(objeto, dict):
            linhas.append(objeto)
    return linhas


def carregar_gabarito(caminho: Path) -> dict[str, dict]:
    if not caminho.exists():
        raise SystemExit(
            f"gabarito ausente: {caminho}. Gere um rascunho com --sugerir N, revise cada linha "
            "e salve como gabarito-mapeamento.jsonl."
        )
    gabarito = {}
    for item in ler_jsonl(caminho):
        simbolo = item.get("simbolo")
        if isinstance(simbolo, str) and simbolo:
            gabarito[simbolo] = item
    if not gabarito:
        raise SystemExit(f"{caminho.name} não tem nenhuma linha com `simbolo`")
    return gabarito


def rotulo_modelo(evento: dict, cabecalho: dict | None = None) -> str:
    cabecalho = cabecalho or {}
    modelo = evento.get("modelo") or cabecalho.get("modelo") or "?"
    agente = evento.get("agente") or cabecalho.get("agente") or (evento.get("origem") or "").replace("agente:", "") or "?"
    return f"{modelo} ({agente})"


def classificacoes_do_overlay(pasta: Path, gabarito: dict) -> dict[str, dict[str, dict]]:
    """modelo → símbolo → último evento lido (revisado=true) daquele modelo."""
    caminho = pasta / "mapa-semantico.jsonl"
    por_modelo: dict[str, dict[str, dict]] = defaultdict(dict)
    if not caminho.exists():
        return por_modelo
    for evento in ler_jsonl(caminho):
        if evento.get("tipo") != "classificacao" or evento.get("revisado") is not True:
            continue
        simbolo = evento.get("simbolo")
        if simbolo in gabarito:
            por_modelo[rotulo_modelo(evento)][simbolo] = evento
    return por_modelo


def classificacoes_de_envelopes(caminhos: list[Path], gabarito: dict) -> dict[str, dict[str, dict]]:
    por_modelo: dict[str, dict[str, dict]] = defaultdict(dict)
    for caminho in caminhos:
        linhas = ler_jsonl(caminho)
        cabecalho = linhas[0] if linhas and "schema_version" in linhas[0] and "simbolo" not in linhas[0] else {}
        for evento in linhas[1:] if cabecalho else linhas:
            simbolo = evento.get("simbolo")
            if simbolo in gabarito:
                por_modelo[f"{rotulo_modelo(evento, cabecalho)} · {caminho.name}"][simbolo] = evento
    return por_modelo


def avaliar(gabarito: dict, classificados: dict[str, dict]) -> dict:
    acertos, totais = Counter(), Counter()
    tier_abaixo = tier_acima = 0
    confusao_tier: Counter = Counter()
    divergencias = []
    hash_diferente = 0
    for simbolo, evento in classificados.items():
        ouro = gabarito[simbolo]
        if ouro.get("hash") and evento.get("hash") and ouro["hash"] != evento["hash"]:
            hash_diferente += 1
            continue
        erros = []
        for campo in CAMPOS:
            if campo not in ouro:
                continue
            totais[campo] += 1
            if evento.get(campo) == ouro[campo]:
                acertos[campo] += 1
            else:
                erros.append(f"{campo}: {evento.get(campo)} ≠ {ouro[campo]}")
        if "tier" in ouro and evento.get("tier") in ORDEM_TIER and ouro["tier"] in ORDEM_TIER:
            confusao_tier[(ouro["tier"], evento["tier"])] += 1
            diferenca = ORDEM_TIER[evento["tier"]] - ORDEM_TIER[ouro["tier"]]
            tier_abaixo += diferenca < 0
            tier_acima += diferenca > 0
        if erros:
            divergencias.append((simbolo, erros))
    return {
        "avaliados": len(classificados) - hash_diferente,
        "hash_diferente": hash_diferente,
        "acertos": acertos, "totais": totais,
        "tier_abaixo": tier_abaixo, "tier_acima": tier_acima,
        "confusao_tier": confusao_tier, "divergencias": divergencias,
    }


def render(gabarito: dict, por_modelo: dict[str, dict[str, dict]], limite_divergencias: int) -> str:
    L = [f"# Avaliação do mapeamento contra o gabarito ({len(gabarito)} símbolo(s))", ""]
    if not por_modelo:
        L.append("Nenhum modelo classificou (com revisado=true) símbolos do gabarito ainda.")
        return "\n".join(L)
    L.append("| modelo | avaliados | " + " | ".join(CAMPOS) + " | tier abaixo do gabarito | tier acima |")
    L.append("|---|---|" + "---|" * len(CAMPOS) + "---|---|")
    resultados = {}
    for modelo in sorted(por_modelo):
        r = avaliar(gabarito, por_modelo[modelo])
        resultados[modelo] = r
        celulas = [
            f"{100 * r['acertos'][c] / r['totais'][c]:.0f}% ({r['acertos'][c]}/{r['totais'][c]})" if r["totais"][c] else "—"
            for c in CAMPOS
        ]
        L.append(f"| {modelo} | {r['avaliados']} | " + " | ".join(celulas)
                 + f" | {r['tier_abaixo']} | {r['tier_acima']} |")
    L += ["", "**Tier abaixo do gabarito é o erro caro**: o símbolo cai num modelo mais fraco ou vira",
          "determinístico sem leitura. Tier acima só custa dinheiro.", ""]
    for modelo, r in resultados.items():
        if r["hash_diferente"]:
            L.append(f"- {modelo}: {r['hash_diferente']} classificação(ões) ignorada(s) por hash diferente do gabarito")
        if r["confusao_tier"]:
            pares = ", ".join(f"{o}→{m}: {n}" for (o, m), n in sorted(r["confusao_tier"].items()) if o != m)
            if pares:
                L.append(f"- {modelo}: tier gabarito→modelo quando erra: {pares}")
    for modelo, r in resultados.items():
        if r["divergencias"]:
            L += ["", f"## Divergências — {modelo} (primeiras {limite_divergencias})"]
            for simbolo, erros in r["divergencias"][:limite_divergencias]:
                L.append(f"- `{simbolo}`: " + "; ".join(erros))
    return "\n".join(L)


def sugerir(pasta: Path, quantidade: int, semente: int) -> str:
    """Rascunho de gabarito, estratificado por tier do plano, com a classificação atual como ponto de partida."""
    plano = json.loads((pasta / "plano-mapeamento.json").read_text(encoding="utf-8-sig"))
    itens = [i for i in plano.get("itens", []) if isinstance(i, dict) and i.get("tier") in ("forte", "medio", "economico")]
    por_tier = defaultdict(list)
    for item in itens:
        por_tier[item["tier"]].append(item)
    aleatorio = random.Random(semente)
    escolhidos = []
    for tier in ("forte", "medio", "economico"):
        grupo = por_tier[tier]
        aleatorio.shuffle(grupo)
        # Primeiro os já lidos por modelo: sem classificação gravada não há o que comparar.
        grupo.sort(key=lambda i: i.get("estado") != "revisado")
        escolhidos += grupo[: max(1, quantidade // 3)] if grupo else []
    saida = []
    for item in escolhidos[:quantidade]:
        saida.append(json.dumps({
            "simbolo": item.get("id") or item.get("simbolo"), "hash": item.get("hash"),
            "classe": item.get("classe"), "tier": item.get("tier"), "risco": item.get("risco"),
            "ambiguidade": item.get("ambiguidade"), "impacto": item.get("impacto"),
            "nota": "RASCUNHO: valores do plano atual; confirme cada campo lendo o código antes de usar",
        }, ensure_ascii=False))
    return "\n".join(saida)


def main() -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--raiz", default=None)
    ap.add_argument("--gabarito", default=None, help="padrão: .harness/gabarito-mapeamento.jsonl")
    ap.add_argument("--eventos", nargs="+", default=None, help="envelopes de avaliação lado a lado")
    ap.add_argument("--sem-overlay", action="store_true", help="avalia só os --eventos")
    ap.add_argument("--divergencias", type=int, default=20)
    ap.add_argument("--sugerir", type=int, default=None, metavar="N",
                    help="imprime um rascunho de gabarito com N símbolos para o humano revisar")
    ap.add_argument("--semente", type=int, default=7)
    args = ap.parse_args()
    raiz = Path(args.raiz).resolve() if args.raiz else Path(__file__).resolve().parent.parent
    pasta = raiz / ".harness"
    if args.sugerir is not None:
        print(sugerir(pasta, args.sugerir, args.semente))
        return 0
    gabarito = carregar_gabarito(Path(args.gabarito) if args.gabarito else pasta / "gabarito-mapeamento.jsonl")
    por_modelo: dict[str, dict[str, dict]] = {}
    if not args.sem_overlay:
        por_modelo.update(classificacoes_do_overlay(pasta, gabarito))
    if args.eventos:
        por_modelo.update(classificacoes_de_envelopes([Path(e) for e in args.eventos], gabarito))
    print(render(gabarito, por_modelo, args.divergencias))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
