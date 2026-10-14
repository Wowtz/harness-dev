#!/usr/bin/env python3
"""
mcp_harness.py — servidor MCP (stdio, local, só leitura) que expõe o mapa do harness como FERRAMENTAS.

Por que existe: sem isto, o agente lê catalogo.md/arquitetura.md/saude.json com grep e reasoning — gasta contexto
para achar um símbolo e refaz o preflight a cada turno. Com isto, cada pergunta vira UMA chamada determinística que
devolve só a resposta (símbolo, arquivo:linha, anotação, saúde, receita), e o preflight vira uma função.

Nunca escreve no repositório nem no .harness/ (exceto nada). Não chama modelo. Não sai para a rede.

Onde mora: `harness-template/mcp_harness.py` no repositório do harness é o ÚNICO original. O instalar.ps1/instalar.sh
copia o template inteiro para `<repo>/.harness/`, então cada repositório roda a SUA cópia — a mesma geração dos scripts
que produziram os artefatos. Não existe versão global concorrente, e portanto não existe skew de schema.
Agents e Power apontam para o caminho relativo `.harness/mcp_harness.py`, resolvido a partir da raiz do workspace.

Como acha o repositório, em ordem: parâmetro `raiz` → raiz fixada por `harness_usar` → HARNESS_ROOT (env) →
pasta atual subindo até achar `.harness/catalogo.json` → único repo registrado em ~/.kiro/harness/repos.txt.
"""
import json, os, re, subprocess, sys
from collections import defaultdict
from pathlib import Path
from typing import Optional

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore

srv = MCPServer("harness", instructions=(
    "Mapa local do repositório (harness). Use ANTES de abrir arquivos: harness_preflight → harness_buscar → harness_no / "
    "harness_fluxo / harness_impacto / harness_receita / harness_saude. Tudo é leitura; o mapa afirma presença, nunca ausência: "
    "resultado vazio significa 'não está no mapa', não 'não existe'."))

MAX = 7000
KIRO_HOME = Path(os.environ.get("KIRO_HOME", Path.home() / ".kiro"))
_SESSAO = {"raiz": None}   # fixada por harness_usar; vale enquanto o servidor viver

# ---------------------------------------------------------------- localizar repo / carregar
def raiz_de(raiz: Optional[str]) -> Path:
    if raiz:
        p = Path(raiz).expanduser().resolve()
        if (p / ".harness" / "catalogo.json").exists(): return p
        raise ValueError(f"{p} não tem .harness/catalogo.json — rode extrair.py lá, ou use harness_repos para ver os instalados")
    if _SESSAO["raiz"]: return Path(_SESSAO["raiz"])
    env = os.environ.get("HARNESS_ROOT")
    if env and (Path(env) / ".harness" / "catalogo.json").exists(): return Path(env).resolve()
    p = Path.cwd().resolve()
    for cand in [p, *p.parents]:
        if (cand / ".harness" / "catalogo.json").exists(): return cand
    # fallback: um único repo registrado → usa-o (Kiro pode subir o servidor fora do workspace)
    regs = [l.strip() for l in txt(KIRO_HOME / "harness" / "repos.txt").splitlines() if l.strip() and (Path(l.strip()) / ".harness" / "catalogo.json").exists()]
    if len(regs) == 1: return Path(regs[0]).resolve()
    raise ValueError("nenhum .harness/catalogo.json a partir da pasta atual" + (f"; {len(regs)} repos registrados — passe raiz=<caminho> (veja harness_repos)" if regs else "; passe raiz=<caminho do repo> ou registre com instalar-power -Repo"))

def H(raiz: Optional[str]) -> Path: return raiz_de(raiz) / ".harness"

def js(p: Path):
    try: return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except Exception as e: return {"_erro": f"{p.name}: {e}"}

def txt(p: Path) -> str:
    try: return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    except Exception: return ""

def cortar(s: str, n: int = MAX) -> str:
    return s if len(s) <= n else s[:n] + f"\n… [cortado: {len(s) - n} caracteres a mais; refine a consulta]"

def blocos(texto: str) -> dict:
    """'## cabeçalho' → corpo. Chave = último símbolo em crase do cabeçalho, senão o cabeçalho."""
    out, partes = {}, re.split(r"^##\s+(.*)$", texto, flags=re.M)
    for i in range(1, len(partes), 2):
        hdr, corpo = partes[i].strip(), (partes[i + 1] if i + 1 < len(partes) else "").strip()
        m = re.findall(r"`([^`]+)`", hdr)
        out[(m[-1] if m else hdr)] = (hdr, corpo)
    return out

def anotacoes(h: Path) -> dict:
    out = {}
    for ln in txt(h / "anotacoes.md").splitlines():
        m = re.match(r"^\s*-\s*`([^`]+)`\s*[—-]+\s*(.*)$", ln)
        if m: out[m.group(1).strip()] = m.group(2).strip()
    return out

def vocab(h: Path) -> dict:
    """canônico → sinônimos, e sinônimo → canônico"""
    canon, rev = {}, {}
    for ln in txt(h / "vocabulario.md").splitlines():
        m = re.match(r"^\s*-\s*([\wçãõáéíóúâêô-]+)\s*(?:—|-)\s*sin[oô]nimos?:\s*(.*)$", ln, re.I)
        if m:
            c = m.group(1).lower(); sins = [s.strip().lower() for s in m.group(2).split(",") if s.strip()]
            canon[c] = sins
            for s in sins: rev[s] = c
    return {"canonicos": canon, "reverso": rev}

def expandir(h: Path, termos: list) -> list:
    v = vocab(h); out = []
    for t in termos:
        t = t.lower().strip()
        if not t: continue
        c = v["reverso"].get(t, t)
        out += [c] + v["canonicos"].get(c, [])
    return list(dict.fromkeys(out))

def rodar(raiz: Path, *args, timeout=120) -> str:
    py = sys.executable or "python"
    try:
        r = subprocess.run([py, str(raiz / ".harness" / args[0]), *args[1:]], cwd=raiz, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return (r.stdout or "") + (("\n[stderr] " + r.stderr[-800:]) if r.returncode != 0 else "")
    except Exception as e:
        return f"falha ao rodar {args[0]}: {e}"

def git(raiz: Path, *args) -> str:
    try: return subprocess.run(["git", *args], cwd=raiz, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20).stdout.strip()
    except Exception: return ""

# ---------------------------------------------------------------- ferramentas
import functools
def guard(fn):
    @functools.wraps(fn)
    def w(*a, **k):
        try: return fn(*a, **k)
        except Exception as e: return f"erro ({type(e).__name__}): {e}"
    return w

@srv.tool()
@guard
def harness_repos() -> str:
    """Lista os repositórios com harness instalado nesta máquina (para passar como `raiz` quando o workspace não é o repo)."""
    p = KIRO_HOME / "harness" / "repos.txt"
    linhas = [l.strip() for l in txt(p).splitlines() if l.strip()]
    out = []
    for l in linhas:
        ok = (Path(l) / ".harness" / "catalogo.json").exists()
        out.append(f"- {l} {'(ok)' if ok else '(sem catálogo — rode extrair.py)'}")
    try: out.append(f"- (pasta atual) {raiz_de(None)}")
    except Exception: pass
    return "\n".join(out) or "nenhum repo registrado em ~/.kiro/harness/repos.txt — passe raiz=<caminho>"

@srv.tool()
@guard
def harness_usar(raiz: str) -> str:
    """Fixa o repositório padrão desta sessão. Chame UMA vez quando trabalhar com vários repos (ou quando o workspace
    aberto não é o repo): depois disso, todas as outras ferramentas funcionam sem passar `raiz`. Use harness_repos para ver os caminhos."""
    p = Path(raiz).expanduser().resolve()
    if not (p / ".harness" / "catalogo.json").exists():
        return f"{p} não tem .harness/catalogo.json — não fixei nada. Veja harness_repos."
    _SESSAO["raiz"] = str(p)
    g = (js(p / ".harness" / "catalogo.json") or {}).get("geracao") or {}
    return f"raiz da sessão: {p} · geração {str(g.get('id','?'))[:12]} · rode harness_preflight em seguida"

@srv.tool()
@guard
def harness_preflight(raiz: Optional[str] = None) -> str:
    """Estado dos artefatos gerados: existem? de que geração? o catálogo bate com o HEAD/dirty do git? há envelope pendente ou falha de pipeline?
    Chame UMA vez no início da tarefa em vez de abrir os JSONs. Retorna ok | obsoleto | ausente com os motivos."""
    r = raiz_de(raiz); h = r / ".harness"; prob = []; info = []
    cat, plano, der = js(h / "catalogo.json"), js(h / "plano-mapeamento.json"), js(h / "deriva.json")
    if not cat: return f"ausente: catalogo.json não existe em {h} — rode `python .harness/extrair.py`"
    g = cat.get("geracao") or {}
    info.append(f"catálogo: geração {str(g.get('id', '?'))[:12]} · {g.get('gerado_em') or cat.get('quando')} · {len(cat.get('nos', []))} nós · schema {cat.get('schema_version')}")
    for nome, obj in (("plano", plano), ("deriva", der)):
        if obj is None: info.append(f"{nome}: ausente")
        elif isinstance(obj, dict) and obj.get("_erro"): prob.append(obj["_erro"])
        else:
            gg = obj.get("geracao") or {}
            if gg and g and gg.get("id") != g.get("id"): prob.append(f"{nome}.geracao ≠ catálogo.geracao (rode o pipeline: extrair → planejar_mapeamento → arquitetura)")
    head = git(r, "rev-parse", "HEAD"); dirty = bool(git(r, "status", "--porcelain"))
    if g.get("head") and head and g["head"] != head: prob.append(f"catálogo gerado no HEAD {g['head'][:10]}, repo está em {head[:10]} — obsoleto")
    if g.get("dirty") is not None and g.get("dirty") != dirty: info.append(f"dirty: catálogo={g.get('dirty')} agora={dirty}")
    if (h / "falha-pipeline.md").exists(): prob.append("falha-pipeline.md presente: última execução do pipeline não terminou; gerados podem estar mistos")
    env = sorted(p.name for p in h.glob("eventos-*.jsonl"))
    if env: prob.append(f"envelope pendente: {', '.join(env)} — aplique com planejar_mapeamento.py --aplicar-eventos ANTES de regenerar")
    if (h / "eventos-orfaos.md").exists(): prob.append("eventos-orfaos.md presente (hook recusou pipeline por envelope pendente)")
    for f in ("arquitetura.md", "saude.json", "transversais.md", "pendentes.md", "topologia-repos.md", "fluxos-e2e.md", "anotacoes.md", "regras.md"):
        info.append(f"{f}: {'ok' if (h / f).exists() else 'ausente'}")
    estado = "obsoleto" if prob else "ok"
    return f"{estado}\n" + "\n".join(f"- {p}" for p in prob) + ("\n" if prob else "") + "\n".join(f"- {i}" for i in info)

@srv.tool()
@guard
def harness_buscar(termos: str, raiz: Optional[str] = None, limite: int = 20, kinds: str = "") -> str:
    """Busca símbolos no mapa por termos (expandidos pelo vocabulário): casa em id, nome, rota, tópico/fila, anotação e regras.
    `termos`: palavras separadas por espaço ou vírgula. `kinds`: filtro opcional (endpoint,servico,mensageria,repositorio,controller,metodo,component).
    Devolve id · kind · arquivo:linha · rota/tópico · anotação · saúde. Use antes de abrir qualquer arquivo."""
    r = raiz_de(raiz); h = r / ".harness"; cat = js(h / "catalogo.json")
    if not cat: return "sem catálogo"
    ts = expandir(h, re.split(r"[,\s]+", termos))
    anot = anotacoes(h); regras = blocos(txt(h / "regras.md")); saude = js(h / "saude.json") or {}
    filt = {k.strip() for k in kinds.split(",") if k.strip()}
    hits = []
    for n in cat["nos"]:
        if filt and n.get("kind") not in filt: continue
        alvo = " ".join([n["id"], n.get("rota_completa") or n.get("rota") or "", " ".join(n.get("literais", []) or []),
                         anot.get(n["id"], ""), regras.get(n["id"], ("", ""))[1][:400]]).lower()
        score = sum(2 if t in n["id"].lower() else 1 for t in ts if t in alvo)
        if score: hits.append((score, n))
    hits.sort(key=lambda x: (-x[0], x[1]["id"]))
    if not hits: return f"nada no mapa para {ts} — não significa que não existe: grep no código e proponha investigar. Termos expandidos: {ts}"
    out = []
    for sc, n in hits[:limite]:
        rota = (n.get("http") or "") + " " + (n.get("rota_completa") or n.get("rota") or "") if n.get("kind") == "endpoint" else ", ".join(n.get("literais", []) or [])
        sd = (saude.get("portas", {}).get(n["id"]) or saude.get("simbolos", {}).get(n["id"]) or {})
        st = f" · saude {sd.get('saude')}" if sd.get("saude") else (f" · bugfixes {sd.get('bugfixes')}" if sd.get("bugfixes") else "")
        tr = f" · TRANSVERSAL {n['transversal']}" if n.get("transversal") else ""
        an = f"\n    {anot[n['id']]}" if n["id"] in anot else ""
        out.append(f"- `{n['id']}` [{n.get('kind')}] {n.get('arquivo')}:{n.get('linha')} {rota.strip()}{st}{tr}{an}")
    return cortar(f"{len(hits)} acertos (mostrando {min(limite, len(hits))}) · termos: {ts}\n" + "\n".join(out))

@srv.tool()
@guard
def harness_no(simbolo: str, raiz: Optional[str] = None) -> str:
    """Tudo que o mapa sabe de UM símbolo (id completo ou sufixo): arquivo:linha, hash, bases, contrato, anotação, regras, transversal, registros,
    saúde, arestas de entrada/saída, clones e fluxos em que aparece. Use no lugar de abrir o arquivo quando só precisa saber o que ele é."""
    r = raiz_de(raiz); h = r / ".harness"; cat = js(h / "catalogo.json")
    nos = cat["nos"]; ids = {n["id"]: n for n in nos}
    n = ids.get(simbolo) or next((x for x in nos if x["id"].endswith("." + simbolo) or x["id"].split("__sig_")[0].endswith("." + simbolo) or x["id"].split("__sig_")[0] == simbolo), None)
    if not n:
        cands = [x["id"] for x in nos if simbolo.lower() in x["id"].lower()][:8]
        return "não está no mapa" + (f"; parecidos: {', '.join(cands)}" if cands else "")
    anot = anotacoes(h); regras = blocos(txt(h / "regras.md")); saude = js(h / "saude.json") or {}
    L = [f"`{n['id']}` [{n.get('kind')}] — {n.get('arquivo')}:{n.get('linha')} · hash {n.get('hash')} · tam {n.get('tam', '?')}"]
    if n.get("bases"): L.append(f"bases: {', '.join(map(str, n['bases']))}")
    if n.get("kind") == "endpoint": L.append(f"contrato: {n.get('http')} {n.get('rota_completa') or n.get('rota')}")
    if n.get("literais"): L.append(f"literais (tópico/fila): {', '.join(n['literais'])}")
    if n.get("transversal"): L.append(f"TRANSVERSAL: {n['transversal']} (grau {n.get('grau_entrada', 0)}) — não abrir ao trabalhar em quem o atravessa")
    for rg in n.get("registros", []) or []: L.append(f"registrado em {rg.get('arquivo')}:{rg.get('linha')} · {rg.get('escopo')}")
    if n.get("nao_registrado"): L.append("NÃO REGISTRADO (implementa interface de transversal mas ninguém liga)")
    L.append(f"anotação: {anot[n['id']]}" if n["id"] in anot else "anotação: (nenhuma — sem anotação, não afirme o que faz sem ler)")
    if n["id"] in regras: L.append("regras:\n" + regras[n["id"]][1][:1500])
    sd = saude.get("portas", {}).get(n["id"]) or saude.get("simbolos", {}).get(n["id"])
    if sd: L.append(f"saúde: {json.dumps(sd, ensure_ascii=False)}")
    ent = [a for a in cat["arestas"] if a["para"] == n["id"] or n["id"].endswith("." + a["para"]) or a["para"] == n["id"].split(".")[-1]]
    sai = [a for a in cat["arestas"] if a["de"] == n["id"]]
    if sai: L.append("sai para: " + "; ".join(f"{a['tipo']}→{a['para']}" for a in sai[:15]))
    if ent: L.append("quem chega: " + "; ".join(f"{a['de'].split('.')[-2] if '.' in a['de'] else ''}.{a['de'].split('.')[-1]} ({a['tipo']})" for a in ent[:15]))
    for g in cat.get("clones", []) or []:
        if n["id"] in g.get("membros", []): L.append(f"gêmeos: exemplar `{g['exemplar']}` · {len(g['membros'])} membros")
    fl = [hdr for k, (hdr, corpo) in blocos(txt(h / "fluxos-e2e.md")).items() if n["id"] in corpo or n["id"] == k]
    if fl: L.append("aparece nos fluxos: " + " | ".join(fl[:6]))
    return cortar("\n".join(L))

@srv.tool()
@guard
def harness_fluxo(porta: str, raiz: Optional[str] = None, profundidade: int = 4) -> str:
    """Fluxo forward de uma porta de entrada ('POST /api/x', só a rota, ou o símbolo): o roteiro de leitura com arquivo:linha de cada passo,
    mais o bloco curado de fluxos-e2e.md (com confianca: gerado|lido|humano, hipoteses, fora-do-mapa) se existir. Use para 'como funciona X'."""
    r = raiz_de(raiz); h = r / ".harness"
    gerado = rodar(r, "extrair.py", "--fluxo", porta, "--profundidade", str(profundidade))
    cur = [(hdr, corpo) for k, (hdr, corpo) in blocos(txt(h / "fluxos-e2e.md")).items()
           if porta.lower() in hdr.lower() or porta.lower() in k.lower() or re.sub(r"^\w+\s+", "", porta).strip("/").lower() in hdr.lower()]
    out = "## roteiro (gerado agora)\n" + gerado.strip()
    if cur: out += "\n\n## fluxos-e2e.md (curado)\n" + "\n\n".join(f"## {hdr}\n{corpo}" for hdr, corpo in cur[:2])
    else: out += "\n\n(sem bloco curado em fluxos-e2e.md para esta porta — confiança é a do roteiro gerado)"
    return cortar(out)

@srv.tool()
@guard
def harness_impacto(simbolo: str, raiz: Optional[str] = None, profundidade: int = 2) -> str:
    """Quem depende de um símbolo, por peso (1.0 contrato casado, 0.9 injeção/herança, 0.4 nome de método, 0.3 http não casado), profundidade limitada.
    Leia como 'o que EU SEI que quebra'; termina declarando o que o grafo não vê. Use antes de mudar assinatura, rota, tópico ou transversal."""
    r = raiz_de(raiz)
    return cortar(rodar(r, "extrair.py", "--impacto", simbolo, "--profundidade", str(profundidade)))

@srv.tool()
@guard
def harness_receita(papel_ou_intencao: str, raiz: Optional[str] = None, tecnologia: str = "") -> str:
    """'Como se cria um X aqui?': devolve a receita de arquitetura.md para um papel (endpoint, handler-comando, handler-query, consumer, job,
    repositorio, cliente-http, servico, angular-service, angular-component) ou uma intenção (criar, consultar, mensagem, background, persistir, externo, tela).
    Inclui exemplar real (arquivo:linha), esqueleto de assinaturas, pasta/sufixo/registro, checklist, variantes por tecnologia e a decisão humana (canônico/preferida) se houver."""
    r = raiz_de(raiz); h = r / ".harness"; arq = txt(h / "arquitetura.md")
    if not arq: return "arquitetura.md ausente — rode `python .harness/arquitetura.py`"
    mapa_int = {"criar": "handler-comando", "alterar": "handler-comando", "remover": "handler-comando", "consultar": "handler-query", "listar": "handler-query",
                "mensagem": "consumer", "fila": "consumer", "topico": "consumer", "tópico": "consumer", "background": "job", "agendado": "job",
                "persistir": "repositorio", "banco": "repositorio", "externo": "cliente-http", "terceiro": "cliente-http", "tela": "angular-component", "front": "angular-service"}
    chave = papel_ou_intencao.strip().lower()
    papel = mapa_int.get(chave, chave)
    sec5 = arq.split("## 5.")[1].split("\n## 6.")[0] if "## 5." in arq else ""
    partes = re.split(r"^### ", sec5, flags=re.M)
    bloco = next((p for p in partes if p.lower().startswith(papel)), None)
    dec = js(h / "decisoes-arquitetura.json") or {}
    extra = []
    can = (dec.get("canonicos") or {}).get(papel)
    if can: extra.append(f"canônico (decisão humana): `{can['id']}` fixado em {can.get('quando')} por {can.get('quem', '?')}")
    pref = (dec.get("respostas") or {}).get(f"tec-{papel}")
    if pref: extra.append(f"tecnologia preferida (decisão humana): {pref['valor']} ({pref.get('quando')})")
    if not bloco:
        sec6 = arq.split("## 6.")[1].split("\n## 7.")[0] if "## 6." in arq else ""
        return cortar(f"sem receita para '{papel}' neste repo. Papéis disponíveis: " + ", ".join(p.split(" ")[0] for p in partes[1:]) +
                      "\n\nSeção 6 (intenção → receita):\n" + sec6.strip() + "\n\nPapel sem receita: pergunte ao time / veja outros repos (topologia); não invente o padrão.")
    if tecnologia:
        extra.append(f"(filtro tecnologia={tecnologia}: veja a linha '**{tecnologia}**' dentro da receita; se não existir, o repo não usa essa tecnologia neste papel — introduzir exige confirmação humana)")
    return cortar("### " + bloco.strip() + ("\n\n" + "\n".join(extra) if extra else ""))

@srv.tool()
@guard
def harness_arquitetura(raiz: Optional[str] = None, secoes: str = "0,1,3,4,7") -> str:
    """Resumo de arquitetura.md por seções: 0 identidade · 1 idioma dos identificadores · 2 projetos · 3 DI · 4 patterns com evidência · 6 intenção→receita · 7 perguntas abertas/respondidas.
    Padrão 0,1,3,4,7 (~30 linhas). Use no início de /explicar, /reuso e /implementar em vez de reler o arquivo."""
    r = raiz_de(raiz); arq = txt(r / ".harness" / "arquitetura.md")
    if not arq: return "arquitetura.md ausente — rode `python .harness/arquitetura.py`"
    quer = {s.strip() for s in secoes.split(",")}
    out = []
    for m in re.finditer(r"^## (\d+)\.(.*?)(?=^## |\Z)", arq, flags=re.M | re.S):
        if m.group(1) in quer: out.append(("## " + m.group(1) + "." + m.group(2)).strip())
    if "dec" in quer or "8" in quer:
        m = re.search(r"^## Decisões humanas.*?(?=^## |\Z)", arq, flags=re.M | re.S)
        if m: out.append(m.group(0).strip())
    return cortar("\n\n".join(out) or "seções não encontradas")

@srv.tool()
@guard
def harness_saude(simbolo: str = "", raiz: Optional[str] = None, top: int = 10) -> str:
    """Tags de risco de saude.json: por símbolo (porta ou método) ou o top N de portas por score, mais hosts externos que mais falham.
    alto = teste antes + /impacto obrigatório; host alto = timeout/retry/fallback no plano. Se saude.json não existe, diz como gerar."""
    r = raiz_de(raiz); h = r / ".harness"; s = js(h / "saude.json")
    if not s: return "saude.json ausente — rode `python .harness/extrair.py --saude --dias 90` (git; sem modelo)"
    if simbolo:
        for grupo in ("portas", "simbolos", "hosts"):
            for k, v in (s.get(grupo) or {}).items():
                if k == simbolo or k.endswith("." + simbolo) or simbolo in k: return f"{grupo} `{k}`: {json.dumps(v, ensure_ascii=False)}"
        return f"`{simbolo}` sem dado de saúde (baixo ou não coberto) · janela {s.get('janela_dias')}d · gerado {s.get('quando')}"
    portas = sorted((s.get("portas") or {}).items(), key=lambda x: -x[1].get("score", 0))[:top]
    hosts = sorted((s.get("hosts") or {}).items(), key=lambda x: -x[1].get("erros_saida", 0))[:top]
    L = [f"janela {s.get('janela_dias')} dias · gerado {s.get('quando')}", "portas por risco:"]
    L += [f"- `{k}` {v.get('saude')} score {v.get('score')} · bugfixes {v.get('bugfixes', v.get('correcoes'))} · erros prod {v.get('erros_prod')}" for k, v in portas]
    if hosts: L += ["hosts externos:"] + [f"- `{k}` {v.get('saude')} · erros de saída {v.get('erros_saida')} · clientes {', '.join(v.get('clientes', []))}" for k, v in hosts]
    return cortar("\n".join(L))

@srv.tool()
@guard
def harness_pendentes(raiz: Optional[str] = None, secao: str = "") -> str:
    """Cobertura e o que falta (pendentes.md): só o cabeçalho de cobertura e a contagem por seção; passe `secao` (ex.: 'Regras suspeitas', 'Sem anotação', 'Transversais') para listar uma."""
    r = raiz_de(raiz); p = txt(r / ".harness" / "pendentes.md")
    if not p: return "pendentes.md ausente — rode extrair.py"
    b = blocos(p); L = [p.split("\n## ")[0].strip()]
    for k, (hdr, corpo) in b.items():
        n = sum(1 for l in corpo.splitlines() if l.startswith("- ") and not l.startswith("- nenhum"))
        L.append(f"- {hdr.split(' (')[0]}: {n}")
        if secao and secao.lower() in hdr.lower(): L.append(corpo[:3000])
    return cortar("\n".join(L))

@srv.tool()
@guard
def harness_transversais(raiz: Optional[str] = None) -> str:
    """transversais.md: middleware, filtros, behaviors, handlers de exceção, jobs, hubs — com registro, escopo, ordem e anotação. Anotar uma vez; nunca abrir ao trabalhar em quem os atravessa."""
    r = raiz_de(raiz); return cortar(txt(r / ".harness" / "transversais.md") or "transversais.md ausente — rode extrair.py")

@srv.tool()
@guard
def harness_topologia(chave: str = "", raiz: Optional[str] = None) -> str:
    """Quem fala com quem entre os repositórios (topologia-repos.md do --federar). Passe um tópico/fila ou rota para achar o OUTRO lado; vazio devolve o resumo."""
    r = raiz_de(raiz); t = txt(r / ".harness" / "topologia-repos.md")
    if not t: return "topologia-repos.md ausente neste repo — rode `python .harness/extrair.py --federar <repo1> <repo2> ...`"
    if not chave: return cortar(t[:4000])
    linhas = [l for l in t.splitlines() if chave.lower() in l.lower()]
    return cortar("\n".join(linhas) or f"`{chave}` não aparece na topologia: o outro lado está fora dos repos mapeados — pergunta para o time")

@srv.tool()
@guard
def harness_regras(termo: str, raiz: Optional[str] = None) -> str:
    """Regras de negócio (regras.md) cujo símbolo ou texto casa com o termo — validação, cálculo, decisão, invariante, com a condição literal. `[inferido]` = hipótese, não confirmada."""
    r = raiz_de(raiz); b = blocos(txt(r / ".harness" / "regras.md"))
    ts = expandir(r / ".harness", re.split(r"[,\s]+", termo))
    hits = [(k, corpo) for k, (hdr, corpo) in b.items() if any(t in (k + corpo).lower() for t in ts)]
    if not hits: return f"nenhuma regra mapeada para {ts} — pode ser encanamento, ou regra ainda não mapeada (/mapear). Não é ausência de regra no código."
    return cortar("\n\n".join(f"## {k}\n{corpo[:1200]}" for k, corpo in hits[:8]))

@srv.tool()
@guard
def harness_trabalhos(slug: str = "", raiz: Optional[str] = None) -> str:
    """Tarefas do harness (trabalhos/*.md): lista com veredito, ou o conteúdo de uma (bastão entre sessões). Passe o slug para ler."""
    r = raiz_de(raiz); d = r / ".harness" / "trabalhos"
    if slug:
        p = d / (slug if slug.endswith(".md") else slug + ".md"); return cortar(txt(p) or f"{p.name} não existe")
    out = []
    for p in sorted(d.glob("*.md")):
        if p.name == "README.md": continue
        t = txt(p); v = re.search(r"^veredito:\s*(.*)$", t, re.M)
        out.append(f"- {p.stem} · veredito: {v.group(1).strip() if v else '?'}")
    return "\n".join(out) or "nenhum trabalho"

@srv.tool()
@guard
def harness_vocabulario(termo: str = "", raiz: Optional[str] = None) -> str:
    """Expande um termo de negócio pelos sinônimos do vocabulário (ou lista os eixos). Use antes de buscar por texto no código."""
    r = raiz_de(raiz); h = r / ".harness"
    if termo: return f"{termo} → {expandir(h, [termo])}"
    return cortar(txt(h / "vocabulario.md")[:3000] or "vocabulario.md ausente")

if __name__ == "__main__":
    srv.run(transport="stdio")
