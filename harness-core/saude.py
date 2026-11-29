#!/usr/bin/env python3
"""
saude.py — histórico de saúde por endpoint e por regra de negócio. Arquivo único, roda sozinho.

Coloque em <repo>/.harness/saude.py (ao lado de extrair.py — ele reutiliza o catálogo já extraído; não reextrai nada).

  python .harness/saude.py                       # janela padrão 180 dias, série por mês
  python .harness/saude.py --dias 365 --por semana
  python .harness/saude.py --logs erros.csv      # soma erros de produção por endpoint/período (CSV do --saude)
  python .harness/saude.py --top 15

Saídas em .harness/:
  saude-historico.md    séries por período: bugfixes por ENDPOINT (fluxo e2e inteiro) e por REGRA DE NEGÓCIO (símbolos com bloco em regras.md),
                        tendência contra a execução anterior, e MIGRAÇÃO (porta que sobe no período seguinte ao que outra desceu).
  saude-historico.json  snapshots acumulados (um por execução) — é o que permite comparar "antes × depois".

Como conta: merges no first-parent com branch bugfix/|hotfix/ (forte) — fallback: commits com fix/bug/corrig na mensagem.
Cada trecho alterado no diff do bugfix é creditado ao SÍMBOLO que o contém (por linha), e a porta recebe a soma dos símbolos do seu fluxo.
"""
import argparse, json, re, sys, subprocess, bisect
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
try:
    import extrair  # fluxo(), ler_blocos(), normalizar_rota(), rotas_casam()
except Exception as e:
    print(f"precisa do extrair.py na mesma pasta (versão com --saude): {e}"); sys.exit(1)

RE_FIX = re.compile(r"\b(fix|bug|hotfix|corrig|correç|ajust|erro|falha|revert)\w*", re.I)
RE_BR_FIX = re.compile(r"\b(bugfix|hotfix|fix)/", re.I)
RE_BR_FEAT = re.compile(r"\b(feature|feat)/", re.I)


def git(raiz, *args):
    try:
        return subprocess.run(["git", *args], cwd=raiz, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180).stdout
    except Exception as e:
        print(f"[aviso] git {args[0]} falhou: {e}", file=sys.stderr); return ""


def periodo(data_iso: str, por: str) -> str:
    d = datetime.fromisoformat(data_iso[:19]) if "T" in data_iso or " " in data_iso else datetime.strptime(data_iso[:10], "%Y-%m-%d")
    if por == "semana":
        y, w, _ = d.isocalendar(); return f"{y}-S{w:02d}"
    return d.strftime("%Y-%m")


def mudancas(raiz: Path, dias: int):
    """[{id, msg, tipo, data, hunks:[(arquivo, linha, n)]}], metodo"""
    fmt = "--pretty=format:%H%x1f%cI%x1f%s%x1f%b"
    uni = []
    for ln in git(raiz, "log", f"--since={dias} days ago", "--first-parent", "--merges", fmt).split("\n"):
        if "\x1f" not in ln: continue
        h, data, sub, body = (ln.split("\x1f") + ["", "", ""])[:4]
        msg = sub + " " + body
        tipo = "bugfix" if RE_BR_FIX.search(msg) else "feature" if RE_BR_FEAT.search(msg) else None
        if tipo: uni.append({"id": h, "msg": sub, "tipo": tipo, "data": data, "rng": (f"{h}^1", h)})
    metodo = "por branch (merges bugfix/ e feature/)"
    if len(uni) < 3:
        metodo = "por mensagem de commit (fallback)"
        uni = []
        for ln in git(raiz, "log", f"--since={dias} days ago", "--no-merges", fmt).split("\n"):
            if "\x1f" not in ln: continue
            h, data, sub, _ = (ln.split("\x1f") + ["", "", ""])[:4]
            tipo = "bugfix" if (RE_BR_FIX.search(sub) or RE_FIX.search(sub)) else "feature" if RE_BR_FEAT.search(sub) else "outro"
            uni.append({"id": h, "msg": sub, "tipo": tipo, "data": data, "rng": (f"{h}^", h)})
    for u in uni:
        u["hunks"] = []; arq = None
        for ln in git(raiz, "diff", "-U0", "--no-color", "--diff-filter=AM", u["rng"][0], u["rng"][1], "--", "*.cs", "*.ts").splitlines():
            if ln.startswith("+++ b/"): arq = ln[6:].strip().replace("\\", "/")
            elif ln.startswith("@@") and arq:
                m = re.search(r"\+(\d+)(?:,(\d+))?", ln)
                if m: u["hunks"].append((arq, int(m.group(1)), int(m.group(2) or 1)))
    return uni, metodo


def rotulo(ids, ident, com_dono=True):
    """`Dono.Nome` legível. IDs assinados (`Metodo__sig_…`) e interface explícita têm pontos e
    sufixo que um split por "." corta errado; o extrator já sabe separar dono e nome."""
    no = ids.get(ident)
    if not no: return ident.rsplit(".", 1)[-1]
    nome = extrair.nome_no_catalogo(no)
    dono = extrair.dono_no_catalogo(no) if com_dono else None
    if not dono: return nome
    return f"{extrair.nome_no_catalogo(ids[dono]) if dono in ids else dono.rsplit('.', 1)[-1]}.{nome}"


def atribuir(cat, uni):
    """símbolo → {periodo → {"bugfix": n, "feature": n, "msgs": [...]}}"""
    ids = {n["id"]: n for n in cat["nos"]}
    por_arq = defaultdict(list)
    for n in cat["nos"]: por_arq[n["arquivo"]].append((n["linha"], n["id"]))
    for a in por_arq: por_arq[a].sort()
    out = defaultdict(lambda: defaultdict(lambda: {"bugfix": 0, "feature": 0, "msgs": []}))
    for u in uni:
        tocados = set()
        for arq, linha, _ in u["hunks"]:
            lst = por_arq.get(arq)
            if not lst: continue
            i = bisect.bisect_right(lst, (linha, "\uffff")) - 1
            if i >= 0:
                tocados.add(lst[i][1])
                cls = extrair.dono_no_catalogo(ids[lst[i][1]])
                if cls and any(x[1] == cls for x in lst): tocados.add(cls)
        for sym in tocados:
            c = out[sym][u["per"]]; c[u["tipo"]] = c.get(u["tipo"], 0) + 1
            if u["tipo"] == "bugfix" and len(c["msgs"]) < 4: c["msgs"].append(u["msg"][:60])
    return out


def erros_por_porta(cat, logs, por):
    out = defaultdict(lambda: defaultdict(int))
    if not logs: return out
    portas = [(n, (n.get("http") or "").upper(), (n.get("rota_completa") or "").strip("/")) for n in cat["nos"] if n["kind"] == "endpoint"]
    for r in logs:
        if r.get("direcao", "entrada").lower() != "entrada": continue
        st = r.get("status", "")
        if not (st.startswith("5") or r.get("excecao")): continue
        rota = extrair.normalizar_rota(r.get("rota", "")).strip("/"); verbo = r.get("verbo", "").upper()
        alvo = [n for n, v, rc in portas if rc and (not verbo or v == verbo) and extrair.rotas_casam(rota, rc)]
        if alvo and r.get("data"):
            try: out[alvo[0]["id"]][periodo(r["data"], por)] += 1
            except Exception: pass
    return out


def main():
    for _fluxo in (sys.stdout, sys.stderr):
        try:
            _fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=180)
    ap.add_argument("--por", choices=["mes", "semana"], default="mes")
    ap.add_argument("--logs", default=None)
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    sys.path.insert(0, str(AQUI))
    from arvore_trabalhos import recusar_em_worktree
    recusar_em_worktree(__file__, "saude.py (gera saude.json)")
    raiz = AQUI.parent
    cat = json.loads((AQUI / "catalogo.json").read_text(encoding="utf-8")) if (AQUI / "catalogo.json").exists() else None
    if not cat: print("sem catalogo.json — rode python .harness/extrair.py antes"); sys.exit(1)
    ids = {n["id"]: n for n in cat["nos"]}
    uni, metodo = mudancas(raiz, a.dias)
    for u in uni: u["per"] = periodo(u["data"], a.por)
    cont = atribuir(cat, uni)
    periodos = sorted({u["per"] for u in uni})
    logs = None
    if a.logs:
        import csv
        with open(a.logs, encoding="utf-8", errors="replace", newline="") as f:
            logs = [{k.strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]
    erros = erros_por_porta(cat, logs, a.por)
    for pe in erros.values(): periodos = sorted(set(periodos) | set(pe))

    # ---- por endpoint (fluxo e2e)
    portas = {}
    for n in cat["nos"]:
        if n["kind"] not in ("endpoint", "mensageria"): continue
        syms = {n["id"]} | {no for _, no, _, _, _, _ in extrair.fluxo(cat, n["id"], 3) if no in ids}
        serie = {p: sum(cont[s][p]["bugfix"] for s in syms if p in cont[s]) for p in periodos}
        feat = sum(cont[s][p]["feature"] for s in syms for p in periodos if p in cont[s])
        culpados = sorted(((s, sum(cont[s][p]["bugfix"] for p in periodos if p in cont[s])) for s in syms), key=lambda x: -x[1])
        culpados = [(s, c) for s, c in culpados if c]
        portas[n["id"]] = {"rota": (f"{n.get('http', '')} {n.get('rota_completa', '')}".strip() or ", ".join(n.get("literais", []))),
                           "serie": serie, "total": sum(serie.values()), "features": feat, "erros": dict(erros.get(n["id"], {})),
                           "onde": culpados[:4]}
    # ---- por regra de negócio
    pr = AQUI / "regras.md"
    regras = extrair.ler_blocos(pr.read_text(encoding="utf-8")) if pr.exists() else {}
    por_regra = {}
    for sym, (hdr, corpo) in regras.items():
        if sym not in ids: continue
        serie = {p: cont[sym][p]["bugfix"] if p in cont[sym] else 0 for p in periodos}
        tipos = re.findall(r"^- \[(\w+)\]", corpo, re.M)
        por_regra[sym] = {"serie": serie, "total": sum(serie.values()), "tipos": tipos[:5],
                          "msgs": [m for p in periodos if p in cont[sym] for m in cont[sym][p]["msgs"]][:4]}

    # ---- histórico (snapshots) e tendência
    pj = AQUI / "saude-historico.json"
    hist = json.loads(pj.read_text(encoding="utf-8")) if pj.exists() else []
    anterior = hist[-1] if hist else None
    agora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    snap = {"quando": agora, "dias": a.dias, "por": a.por, "metodo": metodo,
            "portas": {k: {"total": v["total"], "ultimo": v["serie"].get(periodos[-1], 0) if periodos else 0} for k, v in portas.items()},
            "regras": {k: {"total": v["total"]} for k, v in por_regra.items()}}
    hist.append(snap); pj.write_text(json.dumps(hist[-30:], ensure_ascii=False, indent=1), encoding="utf-8")

    def tend(k, grupo):
        if not anterior or k not in anterior.get(grupo, {}): return ""
        d = (portas if grupo == "portas" else por_regra)[k]["total"] - anterior[grupo][k]["total"]
        return f" · **↑{d}**" if d > 0 else f" · ↓{-d}" if d < 0 else " · ="

    # ---- migração: porta A desce entre períodos consecutivos e porta B sobe no mesmo passo
    migr = []
    for i in range(1, len(periodos)):
        p0, p1 = periodos[i - 1], periodos[i]
        desceram = [k for k, v in portas.items() if v["serie"].get(p0, 0) > v["serie"].get(p1, 0) and v["serie"].get(p0, 0) >= 2]
        subiram = [k for k, v in portas.items() if v["serie"].get(p1, 0) > v["serie"].get(p0, 0) and v["serie"].get(p1, 0) >= 2]
        for d in desceram:
            for s in subiram:
                if d != s: migr.append((p0, p1, d, s))

    # ---- render
    L = [f"# Saúde — histórico · {agora} · janela {a.dias} dias · por {a.por} · {sum(1 for u in uni if u['tipo']=='bugfix')} bugfixes ({metodo})" + (f" · logs: {len(logs)} linhas" if logs else ""), "",
         "Contagem por período de bugfixes creditados aos símbolos de cada fluxo (atribuição por linha do diff). Tendência (↑↓) compara o TOTAL com a execução anterior deste script.",
         "Isto diz ONDE e QUANDO; não diz por quê. Causa exige ler o diff do branch citado.", ""]
    cab = "| " + " | ".join(periodos) + " |" if periodos else ""
    sep = "|" + "---|" * len(periodos) if periodos else ""
    L += [f"## Por endpoint — fluxo e2e (top {a.top})", "",
          f"| endpoint | total {cab}", f"|---|---{sep}"]
    for k, v in sorted(portas.items(), key=lambda x: -x[1]["total"])[:a.top]:
        if v["total"] == 0 and not v["erros"]: continue
        cel = " | ".join(str(v["serie"].get(p, 0)) + (f" (+{v['erros'][p]}p)" if v["erros"].get(p) else "") for p in periodos)
        L.append(f"| `{rotulo(ids, k)}` {v['rota']} | {v['total']}{tend(k, 'portas')} | {cel} |")
    L.append("")
    L.append("`(+Np)` = erros de produção no período (só com --logs).")
    L.append("")
    L.append("### Onde os bugfixes caem dentro de cada fluxo")
    for k, v in sorted(portas.items(), key=lambda x: -x[1]["total"])[:a.top]:
        if v["onde"]:
            L.append(f"- `{rotulo(ids, k, False)}` → " + ", ".join(f"`{rotulo(ids, s)}`×{c}" for s, c in v["onde"]))
    L += ["", f"## Por regra de negócio — símbolos com bloco em regras.md ({len(por_regra)} regras mapeadas)", ""]
    if not por_regra:
        L.append("regras.md vazio ou sem símbolos casados — o /mapear preenche; volte aqui depois.")
    else:
        L += [f"| regra (símbolo) | tipos | total {cab}", f"|---|---|---{sep}"]
        for k, v in sorted(por_regra.items(), key=lambda x: -x[1]["total"]):
            if v["total"] == 0: continue
            L.append(f"| `{rotulo(ids, k)}` | {', '.join(v['tipos'])} | {v['total']}{tend(k, 'regras')} | " + " | ".join(str(v["serie"].get(p, 0)) for p in periodos) + " |")
        L.append("")
        tot_reg = sum(v["total"] for v in por_regra.values()); tot_all = sum(1 for u in uni if u["tipo"] == "bugfix")
        L.append(f"Bugfixes que tocaram regra mapeada: {tot_reg} de {tot_all}. " + ("Maioria FORA das regras: a dor é encanamento (integração, mapeamento, transversal), ou as regras ainda não cobrem onde dói." if tot_all and tot_reg < tot_all / 2 else "Maioria DENTRO das regras: a dor é de negócio — leve o regras.md para o PO."))
        for k, v in sorted(por_regra.items(), key=lambda x: -x[1]["total"])[:8]:
            for m in v["msgs"][:2]: L.append(f"- `{rotulo(ids, k, False)}` · {m}")
    L += ["", "## Migração — porta que sobe no período seguinte ao que outra desceu"]
    if migr:
        for p0, p1, d, s in migr[:20]:
            L.append(f"- {p0}→{p1}: `{rotulo(ids, d, False)}` desceu, `{rotulo(ids, s, False)}` subiu — confira se compartilham símbolo (fluxo) ou arquivo (acoplamento temporal no saude.md)")
    else:
        L.append("- nenhum padrão de migração na janela (precisa de ≥2 bugfixes num período para contar)")
    L += ["", "## Tendência geral vs execução anterior"]
    if anterior:
        L.append(f"- anterior: {anterior['quando']} (janela {anterior['dias']}d). Portas que pioraram: " +
                 (", ".join(f"`{rotulo(ids, k, False)}`" for k, v in portas.items() if k in anterior["portas"] and v["total"] > anterior["portas"][k]["total"]) or "nenhuma") +
                 ". Melhoraram: " + (", ".join(f"`{rotulo(ids, k, False)}`" for k, v in portas.items() if k in anterior["portas"] and v["total"] < anterior["portas"][k]["total"]) or "nenhuma"))
    else:
        L.append("- primeira execução: sem base de comparação. Rode de novo daqui a 2 semanas.")
    (AQUI / "saude-historico.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(L[0]); print(f"→ {AQUI / 'saude-historico.md'}  (snapshots: {len(hist)})")


if __name__ == "__main__":
    main()
