#!/usr/bin/env python3
"""
mcp_harness.py — servidor MCP (stdio, local) que expõe o mapa do harness como FERRAMENTAS.

Por que existe: sem isto, o agente lê catalogo.md/arquitetura.md/saude.json com grep e reasoning — gasta contexto
para achar um símbolo e refaz o preflight a cada turno. Com isto, cada pergunta vira UMA chamada determinística que
devolve só a resposta (símbolo, arquivo:linha, anotação, saúde, receita), e o preflight vira uma função.

Nunca escreve no repositório. Quase tudo é leitura; no .harness/ escrevem três ferramentas, cada uma num arquivo só:
`harness_gravar_eventos` acrescenta eventos já validados ao envelope da partição (.harness/eventos-*.jsonl) e recusa
qualquer outro caminho; `harness_curar_aresta` acrescenta uma ligação provada por arquivo:linha; `harness_aprovar_padrao`
grava (ou substitui, para a mesma base) um padrão de fluxo, só com o nome do humano que aprovou.
`harness_validar_envelope` roda a validação do planner sem escrever e sem lock. Não chama modelo. Não sai para a rede.

Onde mora: `harness-core/mcp_harness.py` é o ÚNICO original, e nao existe copia por cliente. O instalador
copia o template inteiro para `<repo>/.harness/`, então cada repositório roda a SUA cópia — a mesma geração dos scripts
que produziram os artefatos. Não existe versão global concorrente, e portanto não existe skew de schema.
O `.mcp.json` aponta para o caminho relativo `.harness/mcp_harness.py`, resolvido a partir da raiz do workspace.

Como acha o repositório, em ordem: parâmetro `raiz` → raiz fixada por `harness_usar` → HARNESS_ROOT (env) →
pasta atual subindo até achar `.harness/catalogo.json` → único repo registrado em <HARNESS_HOME>/harness/repos.txt.
"""
import hashlib, importlib.util, json, os, re, subprocess, sys, unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Optional

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore

try:
    from mcp.types import ToolAnnotations
except ImportError:  # SDK antigo ou substituto de teste: o servidor sobe sem anotações
    ToolAnnotations = None


def _anotacoes(**dicas):
    return ToolAnnotations(**dicas) if ToolAnnotations else None


# Dicas para o cliente (não garantia): no Claude Code, ferramenta MCP somente-leitura roda em
# PARALELO com as outras somente-leitura; sem a dica, tudo roda em fila. Errar para mais cria
# corrida: harness_usar/harness_preflight fixam a raiz da sessão (_SESSAO) e escritoras gravam
# em .harness/ — essas ficam sequenciais.
LEITURA = _anotacoes(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
ESTADO = _anotacoes(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
ESCRITA = _anotacoes(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
ESCRITA_IDEMPOTENTE = _anotacoes(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
SUBSTITUI = _anotacoes(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)

srv = MCPServer("harness", instructions=(
    "Mapa local do repositório (harness). Use ANTES de abrir arquivos: harness_preflight → harness_buscar → harness_no / "
    "harness_fluxo / harness_impacto / harness_receita / harness_saude. Consultar é só leitura; escrevem apenas "
    "harness_gravar_eventos (/mapear), harness_curar_aresta (lacuna provada) e harness_aprovar_padrao (só com o sim do "
    "humano). O mapa afirma presença, nunca ausência: "
    "resultado vazio significa 'não está no mapa', não 'não existe'."))

MAX = 7000
MAX_EXEMPLO = 16_000  # a seção inteira: cortada, ela perde o "Não faça", que vem no fim


def ferramenta(anotacoes=LEITURA):
    """@srv.tool() com as dicas de comportamento e sem saída estruturada: toda ferramenta devolve texto, e o
    envelope {"result": <texto>} só repetiria a resposta na chamada e o schema dela no tools/list.
    SDK que não conhece uma das opções registra com as que conhece."""
    for opcoes in ({"annotations": anotacoes, "structured_output": False}, {"annotations": anotacoes}, {}):
        try:
            return srv.tool(**opcoes)
        except TypeError:
            continue


def casa_harness() -> Path:
    """Registro fora do repositório: onde vivem repos.txt e a topologia federada.

    Neutra de propósito. O núcleo é consumido por mais de um cliente — hoje o
    Claude Code e o Kiro, amanhã outro — e nenhum deles deve emprestar o nome
    para a camada compartilhada: instalar só um não pode obrigar o usuário a ter
    a pasta do outro.

    Ordem: HARNESS_HOME → KIRO_HOME (legado, ainda honrado) → `~/.harness`. A
    exceção existe para não quebrar quem já tem: se `~/.kiro` existe e
    `~/.harness` não, continua valendo o antigo até alguém migrar.
    """
    env = os.environ.get("HARNESS_HOME") or os.environ.get("KIRO_HOME")
    if env:
        return Path(env).expanduser()
    nova, antiga = Path.home() / ".harness", Path.home() / ".kiro"
    return antiga if (antiga.exists() and not nova.exists()) else nova


CASA = casa_harness()
REGISTRO = CASA / "harness" / "repos.txt"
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
    # fallback: um único repo registrado → usa-o (o cliente pode subir o servidor fora do workspace)
    regs = [l.strip() for l in txt(REGISTRO).splitlines() if l.strip() and (Path(l.strip()) / ".harness" / "catalogo.json").exists()]
    if len(regs) == 1: return Path(regs[0]).resolve()
    raise ValueError("não sei qual repositório usar"
                     + (f" ({len(regs)} registrados)" if regs else "")
                     + ". Faça agora: chame harness_preflight sem argumentos (descobre pela pasta aberta no editor); "
                       "se não resolver, harness_usar(raiz=<pasta raiz do workspace>) uma vez e repita esta chamada. "
                       "Não volte a ler catalogo.md/json à mão por causa deste erro.")

def H(raiz: Optional[str]) -> Path: return raiz_de(raiz) / ".harness"

def raiz_da_pasta() -> Optional[Path]:
    """O repositório com harness que contém a pasta de trabalho do servidor, se houver."""
    p = Path.cwd().resolve()
    return next((c for c in [p, *p.parents] if (c / ".harness" / "catalogo.json").exists()), None)

def aviso_raiz_divergente() -> str:
    """O servidor é UM por sessão e os subagentes o compartilham: `harness_usar` de um deles vale para todos.
    Sem este aviso, o preflight sem `raiz` devolvia o catálogo do outro repositório como se fosse o da tarefa."""
    fixada, pasta = _SESSAO["raiz"], raiz_da_pasta()
    if fixada and pasta and Path(fixada).resolve() != pasta:
        return (f"ATENÇÃO: a raiz fixada nesta sessão é {fixada}, mas a pasta de trabalho é {pasta}. As respostas sem `raiz` "
                f"são do primeiro. Para o repositório desta pasta passe raiz=\"{pasta}\" (ou harness_usar de volta); "
                "subagente que precisa de outro repositório deve passar `raiz=` em cada chamada, não fixar.\n")
    return ""

_CACHE: dict = {}     # caminho -> ((mtime_ns, tamanho), objeto já parseado)
_OVERLAY: dict = {}   # caminho -> ((mtime_ns, tamanho), {simbolo: último evento})

def js(p: Path):
    """JSON com cache por arquivo, invalidado por mtime+tamanho.

    Sem isto cada ferramenta reparseia catalogo.json (dezenas de MB) e plano-mapeamento.json
    (mais ainda): o servidor é um processo vivo, então pagar o parse a cada chamada é
    desperdício puro. Guardar custa RAM local, que é barata; o que se economiza é token e
    espera do agente. A chave inclui mtime e tamanho, então rodar o pipeline invalida
    sozinho — não existe servir geração velha por cache preso."""
    if not p.exists(): return None
    try: st = p.stat()
    except OSError as e: return {"_erro": f"{p.name}: {e}"}
    assinatura = (st.st_mtime_ns, st.st_size)
    guardado = _CACHE.get(str(p))
    if guardado and guardado[0] == assinatura: return guardado[1]
    try: obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e: return {"_erro": f"{p.name}: {e}"}
    _CACHE[str(p)] = (assinatura, obj)   # uma entrada por caminho: a versão velha sai
    return obj

def overlay(h: Path) -> dict:
    """`simbolo` → último evento do overlay semântico, com o mesmo cache de `js`.

    `mapa-semantico.jsonl` é append-only: o símbolo reaparece a cada campanha e vale o
    último evento. Sem ler isto o servidor não enxerga NADA do que o /mapear produziu —
    resumo, tier e procedência ficam invisíveis, e `harness_no` responde "sem anotação"
    para símbolo cujo corpo um modelo leu inteiro."""
    p = h / "mapa-semantico.jsonl"
    if not p.exists(): return {}
    try: st = p.stat()
    except OSError: return {}
    assinatura = (st.st_mtime_ns, st.st_size)
    guardado = _OVERLAY.get(str(p))
    if guardado and guardado[0] == assinatura: return guardado[1]
    por_simbolo: dict = {}
    for linha in txt(p).splitlines():
        linha = linha.strip()
        if not linha: continue
        try: ev = json.loads(linha)
        except Exception: continue   # linha corrompida não derruba a consulta inteira
        s = ev.get("simbolo")
        if isinstance(s, str) and s: por_simbolo[s] = ev
    _OVERLAY[str(p)] = (assinatura, por_simbolo)
    return por_simbolo

def linhas_overlay(ev: Optional[dict], hash_atual: Optional[str]) -> list:
    """Procedência de um símbolo em linhas legíveis, com aviso quando o corpo mudou.

    O hash do evento é o do corpo no momento da leitura. Se o corpo mudou depois, o que
    está escrito ali descreve outra versão — e é mais barato o agente descobrir isso aqui
    do que abrir o arquivo e comparar na mão."""
    if not ev: return []
    eixos = " · ".join(f"{k}={ev[k]}" for k in ("classe", "tier", "risco", "ambiguidade", "impacto", "confianca") if ev.get(k))
    proc = "lido" if ev.get("revisado") else "classificado sem leitura concluída (revisado=false)"
    L = [f"mapeamento [{proc}]: {eixos}"]
    if ev.get("resumo"): L.append(f"resumo: {ev['resumo']}")
    for e in (ev.get("evidencias") or [])[:5]: L.append(f"  evidência: {e}")
    if ev.get("herdado_de"): L.append(f"herdado de: {ev['herdado_de']} (mesmo corpo, contexto próprio não afirmado)")
    hv = ev.get("hash")
    if hv and hash_atual and hv != hash_atual:
        L.append(f"ATENÇÃO: mapeado no corpo {hv}, hoje o corpo é {hash_atual} — mudou depois da leitura; confira antes de usar")
    elif hv:
        L.append(f"mapeado no corpo {hv} (igual ao atual)")
    return L

def txt(p: Path) -> str:
    # lstrip do BOM: PowerShell 5.1 grava UTF-8 COM BOM em Add-Content/Out-File,
    # e sem isto o BOM entra na primeira linha. Em repos.txt isso virava um caminho
    # "\ufeffC:\Repos\..." que nunca existe, quebrando o fallback multi-repo.
    try: return p.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff") if p.exists() else ""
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
                           encoding="utf-8", errors="replace", timeout=timeout,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        return (r.stdout or "") + (("\n[stderr] " + r.stderr[-800:]) if r.returncode != 0 else "")
    except Exception as e:
        return f"falha ao rodar {args[0]}: {e}"

def git(raiz: Path, *args) -> str:
    try: return subprocess.run(["git", *args], cwd=raiz, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20).stdout.strip()
    except Exception: return ""

def _modulo_arvore(h: Path):
    """O `arvore_trabalhos.py` do núcleo instalado no repositório (o servidor do power roda fora dele), ou None."""
    caminho = h / "arvore_trabalhos.py"
    if not caminho.is_file(): return None
    nome = "arvore_trabalhos_mcp_" + hashlib.sha1(str(caminho.resolve()).encode()).hexdigest()[:10]
    if nome not in sys.modules:
        spec = importlib.util.spec_from_file_location(nome, caminho)
        modulo = importlib.util.module_from_spec(spec)
        sys.modules[nome] = modulo
        spec.loader.exec_module(modulo)
    return sys.modules[nome]

# ---------------------------------------------------------------- ferramentas
import functools
def guard(fn):
    @functools.wraps(fn)
    def w(*a, **k):
        try: return fn(*a, **k)
        except Exception as e: return f"erro ({type(e).__name__}): {e}"
    return w

@ferramenta()
@guard
def harness_repos() -> str:
    """Lista os repositórios com harness instalado nesta máquina (para passar como `raiz` quando o workspace não é o repo)."""
    p = REGISTRO
    linhas = [l.strip() for l in txt(p).splitlines() if l.strip()]
    out = []
    for l in linhas:
        ok = (Path(l) / ".harness" / "catalogo.json").exists()
        out.append(f"- {l} {'(ok)' if ok else '(sem catálogo — rode extrair.py)'}")
    try: out.append(f"- (pasta atual) {raiz_de(None)}")
    except Exception: pass
    return "\n".join(out) or f"nenhum repo registrado em {REGISTRO} — passe raiz=<caminho>"

@ferramenta(ESTADO)
@guard
def harness_usar(raiz: str) -> str:
    """Fixa o repositório padrão desta sessão. Chame UMA vez quando trabalhar com vários repos (ou quando o workspace
    aberto não é o repo): depois disso, todas as outras ferramentas funcionam sem passar `raiz`. Use harness_repos para ver os caminhos."""
    p = Path(raiz).expanduser().resolve()
    if not (p / ".harness" / "catalogo.json").exists():
        return f"{p} não tem .harness/catalogo.json — não fixei nada. Veja harness_repos."
    _SESSAO["raiz"] = str(p)
    g = (js(p / ".harness" / "catalogo.json") or {}).get("geracao") or {}
    pasta = raiz_da_pasta()
    aviso = (f"\nATENÇÃO: a pasta de trabalho é {pasta}, não esta. Isto vale para TODOS os agentes da sessão; "
             "para consultar outro repositório sem mexer nos demais, passe `raiz=` em cada chamada.") if pasta and pasta != p else ""
    return f"raiz da sessão: {p} · geração {str(g.get('id','?'))[:12]} · rode harness_preflight em seguida" + aviso

async def _descobrir_raiz(ctx) -> str:
    """Sem `raiz` e sem raiz fixada: pergunta ao cliente quais pastas estão abertas (MCP roots).

    É o caso do power do Kiro: o servidor roda na pasta do power, fora do repo, e com
    vários repos registrados não há como adivinhar. Se exatamente uma pasta aberta tem
    .harness/, ela vira a raiz da sessão — sem o agente precisar saber de nada disso."""
    try:
        raiz_de(None)
        return ""                       # cwd, HARNESS_ROOT ou repo único já resolvem
    except Exception:
        pass
    if ctx is None:
        return ""
    try:
        # roots foi descontinuado na especificação MCP (SEP-2577, 2026-07); enquanto o
        # cliente ainda responder, vale. Sem ele, a mensagem de raiz_de ensina harness_usar.
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            resposta = await ctx.session.list_roots()
    except Exception:
        return ""                       # cliente sem suporte a roots: segue o fluxo normal
    candidatas = []
    for root in getattr(resposta, "roots", []) or []:
        uri = str(getattr(root, "uri", ""))
        if not uri.startswith("file:"):
            continue
        from urllib.parse import unquote, urlparse
        caminho = unquote(urlparse(uri).path)
        if re.match(r"^/[A-Za-z]:", caminho):
            caminho = caminho[1:]       # file:///C:/Repo/x → C:/Repo/x
        p = Path(caminho)
        for cand in [p, *p.parents]:
            if (cand / ".harness" / "catalogo.json").exists():
                candidatas.append(cand.resolve())
                break
    candidatas = sorted(set(candidatas))
    if len(candidatas) == 1:
        _SESSAO["raiz"] = str(candidatas[0])
        return f"raiz da sessão descoberta pelo workspace aberto: {candidatas[0]}\n"
    if len(candidatas) > 1:
        return ("várias pastas abertas têm harness: " + ", ".join(map(str, candidatas))
                + " — chame harness_usar(raiz=<a do trabalho>)\n")
    return ""


try:
    from mcp.server.mcpserver import Context
except ImportError:
    try:  # mcp 1.x
        from mcp.server.fastmcp import Context  # type: ignore
    except ImportError:  # servidor carregado com stub (testes): sem injeção de contexto
        Context = None  # type: ignore


@ferramenta(ESTADO)
async def harness_preflight(raiz: Optional[str] = None, ctx: Context = None) -> str:
    """PRIMEIRA chamada de toda tarefa. Estado dos artefatos gerados: existem? de que geração? o catálogo bate com o
    HEAD/dirty do git? há envelope pendente ou falha de pipeline? Traz também a falha já usada em ataque que atinge
    repositório desta máquina: conte ao humano antes da tarefa. Sem `raiz`, descobre o repo pela pasta aberta no
    editor e o fixa para a sessão. Use em vez de abrir os JSONs. Retorna ok | obsoleto | ausente com os motivos."""
    try:
        aviso = await _descobrir_raiz(ctx) if not raiz and not _SESSAO["raiz"] else ""
        divergente = aviso_raiz_divergente() if not raiz else ""
        return divergente + aviso + _preflight(raiz)
    except Exception as e:
        return f"erro ({type(e).__name__}): {e}"


def _preflight(raiz: Optional[str] = None) -> str:
    r = raiz_de(raiz); h = r / ".harness"; prob = []; info = []
    cat, plano, der = js(h / "catalogo.json"), js(h / "plano-mapeamento.json"), js(h / "deriva.json")
    if not cat: return f"ausente: catalogo.json não existe em {h} — rode `python .harness/extrair.py`"
    g = cat.get("geracao") or {}
    info.append(f"catálogo: geração {str(g.get('id', '?'))[:12]} · {g.get('gerado_em') or cat.get('quando')} · {len(cat.get('nos', []))} nós · schema {cat.get('schema_version')}")
    # Cada gerado guarda a geração num lugar DIFERENTE. Ler a chave errada não é
    # detalhe: em `deriva` dá falso "obsoleto" para sempre, e em `plano` a
    # comparação nunca roda — `plano["geracao"]` é None, o `and` curto-circuita e
    # a checagem mais importante do preflight passa calada.
    #   catalogo.json         -> geracao
    #   plano-mapeamento.json -> geracao_catalogo
    #   deriva.json           -> geracao.atual   (geracao.anterior = a de antes)
    def geracao_de(nome: str, obj: dict) -> dict:
        if nome == "plano": return obj.get("geracao_catalogo") or {}
        if nome == "deriva": return (obj.get("geracao") or {}).get("atual") or {}
        return obj.get("geracao") or {}
    for nome, obj in (("plano", plano), ("deriva", der)):
        if obj is None:
            info.append(f"{nome}: ausente"); continue
        if isinstance(obj, dict) and obj.get("_erro"):
            prob.append(obj["_erro"]); continue
        gg = geracao_de(nome, obj)
        if not gg:
            prob.append(f"{nome}: sem objeto de geração — gerado por pipeline antigo, não é evidência atual"); continue
        if g and gg.get("id") != g.get("id"):
            prob.append(f"{nome}.geracao ≠ catálogo.geracao (rode o pipeline: extrair → planejar_mapeamento → arquitetura)")
        else:
            # O contrato exige igualdade da geração COMPLETA, não só do id.
            for campo in ("origem", "head", "dirty", "catalogo_hash"):
                if g.get(campo) != gg.get(campo):
                    prob.append(f"{nome}.geracao.{campo} ≠ catálogo ({gg.get(campo)!r} vs {g.get(campo)!r})")
    head = git(r, "rev-parse", "HEAD"); dirty = bool(git(r, "status", "--porcelain"))
    if g.get("head") and head and g["head"] != head: prob.append(f"catálogo gerado no HEAD {g['head'][:10]}, repo está em {head[:10]} — obsoleto")
    if g.get("dirty") is not None and g.get("dirty") != dirty: info.append(f"dirty: catálogo={g.get('dirty')} agora={dirty}")
    if (h / "falha-pipeline.md").exists(): prob.append("falha-pipeline.md presente: última execução do pipeline não terminou; gerados podem estar mistos")
    # Vazio é rastro de partição abortada antes do primeiro byte: não é leitura pendente.
    env = sorted(p.name for p in h.glob("eventos-*.jsonl") if txt(p).strip())
    if env: prob.append(f"envelope pendente: {', '.join(env)} — aplique com planejar_mapeamento.py --aplicar-eventos ANTES de regenerar")
    if (h / "eventos-orfaos.md").exists(): prob.append("eventos-orfaos.md presente (hook recusou pipeline por envelope pendente)")
    for f in ("arquitetura.md", "saude.json", "transversais.md", "pendentes.md", "topologia-repos.md", "fluxos-e2e.md", "anotacoes.md", "regras.md"):
        info.append(f"{f}: {'ok' if (h / f).exists() else 'ausente'}")
    pedido = None
    try: pedido = _modulo_da_harness(h, "base_seguranca").pendencia()
    except Exception as e: info.append(f"lista de fragilidades e CVEs: situação não conferida ({type(e).__name__}: {e})")
    exploradas = ""
    try: exploradas = _modulo_da_harness(h, "seguranca").aviso_do_dia(r)
    except (Exception, SystemExit) as e: info.append(f"falhas exploradas: não conferidas ({type(e).__name__}: {e}); rode `python .harness/seguranca.py --exploradas`")  # SystemExit: faltam os parsers
    nucleo = h / "nucleo.json"
    try: info.append(f"versão do harness: {json.loads(nucleo.read_text(encoding='utf-8-sig')).get('versao', '?')}")
    except Exception: info.append("versão do harness: nucleo.json ilegível ou ausente")
    estado = "obsoleto" if prob else "ok"
    return f"{estado}\n" + (f"- {pedido}\n" if pedido else "") + (f"- {exploradas}\n  Conte isto ao humano antes da tarefa, com o conserto. Não trava a escrita.\n" if exploradas else "") + "\n".join(f"- {p}" for p in prob) + ("\n" if prob else "") + "\n".join(f"- {i}" for i in info)

@ferramenta()
@guard
def harness_buscar(termos: str, raiz: Optional[str] = None, limite: int = 20, kinds: str = "") -> str:
    """Busca símbolos no mapa por termos (expandidos pelo vocabulário): casa em id, nome, rota, tópico/fila, anotação e regras.
    `termos`: palavras separadas por espaço ou vírgula. `kinds`: filtro opcional (endpoint,servico,mensageria,repositorio,controller,metodo,component).
    Devolve id · kind · arquivo:linha · rota/tópico · anotação · saúde. Use antes de abrir qualquer arquivo."""
    r = raiz_de(raiz); h = r / ".harness"; cat = js(h / "catalogo.json")
    if not cat: return "sem catálogo"
    ts = expandir(h, re.split(r"[,\s]+", termos))
    anot = anotacoes(h); regras = blocos(txt(h / "regras.md")); saude = js(h / "saude.json") or {}
    ovl = overlay(h)   # o resumo do /mapear é texto de busca: descreve responsabilidade, não nome
    filt = {k.strip() for k in kinds.split(",") if k.strip()}
    hits = []
    for n in cat["nos"]:
        if filt and n.get("kind") not in filt: continue
        alvo = " ".join([n["id"], n.get("rota_completa") or n.get("rota") or "", " ".join(n.get("literais", []) or []),
                         anot.get(n["id"], ""), regras.get(n["id"], ("", ""))[1][:400],
                         (ovl.get(n["id"], {}) or {}).get("resumo", "")]).lower()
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
        ev = ovl.get(n["id"]) or {}
        an = f"\n    {anot[n['id']]}" if n["id"] in anot else (f"\n    [{ev.get('tier', '?')}] {ev['resumo']}" if ev.get("resumo") else "")
        out.append(f"- `{n['id']}` [{n.get('kind')}] {n.get('arquivo')}:{n.get('linha')} {rota.strip()}{st}{tr}{an}")
    return cortar(f"{len(hits)} acertos (mostrando {min(limite, len(hits))}) · termos: {ts}\n" + "\n".join(out))

@ferramenta()
@guard
def harness_no(simbolo: str, raiz: Optional[str] = None, formato: str = "detalhado") -> str:
    """Tudo que o mapa sabe de UM símbolo (id completo ou sufixo): arquivo:linha, hash, bases, contrato, anotação, regras, transversal, registros,
    saúde, arestas de entrada/saída, clones e fluxos em que aparece. Use no lugar de abrir o arquivo quando só precisa saber o que ele é.
    formato="conciso" devolve só identidade, anotação e o aviso de transversal — use em triagem, quando a pergunta é "é este?".
    formato="detalhado" (padrão) devolve tudo — use quando vai decidir ou implementar em cima do símbolo."""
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
    if n.get("nao_registrado"): L.append("NÃO REGISTRADO — o extrator não achou Use*/Add*/atributo/varredura que o ligue: "
                                          "código morto, reflexão ou padrão que ele não conhece; confirme lendo antes de concluir")
    ov = overlay(h).get(n["id"])
    if n["id"] in anot: L.append(f"anotação: {anot[n['id']]}")
    elif not ov: L.append("anotação: (nenhuma — sem anotação e sem mapeamento, não afirme o que faz sem ler)")
    L += linhas_overlay(ov, n.get("hash"))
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
    if formato.strip().lower().startswith("conc"):
        guardar = [l for l in L if l.startswith(("`", "anotação:", "TRANSVERSAL:", "contrato:"))]
        omitidas = len(L) - len(guardar)
        if omitidas:
            guardar.append(f"[conciso: {omitidas} linhas omitidas; formato=\"detalhado\" traz o resto]")
        return cortar("\n".join(guardar))
    return cortar("\n".join(L))

# ---------------------------------------------------------------- plano de mapeamento
# O plano é o artefato mais rico do harness e o mais caro de abrir. Servi-lo daqui é o
# ponto inteiro do servidor: o processo paga o parse uma vez por geração e o agente
# recebe só o recorte, em vez de carregar dezenas de MB de Markdown para achar um campo.
ESTADOS_RESOLVIDOS = ("revisado", "herdado", "estrutural")

def _plano(h: Path):
    p = js(h / "plano-mapeamento.json")
    if not p: return None, "plano-mapeamento.json ausente — rode `python .harness/planejar_mapeamento.py`"
    if isinstance(p, dict) and p.get("_erro"): return None, p["_erro"]
    return p, ""

def _pendente(item: dict) -> bool:
    """Mesma regra do planner: `revisado`, `herdado` e `estrutural` não voltam para a fila."""
    if item.get("tier") == "deterministico": return item.get("estado") == "reclassificado-pendente"
    return item.get("estado") not in ESTADOS_RESOLVIDOS

@ferramenta()
@guard
def harness_simbolo_plano(simbolo: str, raiz: Optional[str] = None) -> str:
    """O que o plano de mapeamento sabe de UM símbolo: tier e o piso técnico que o governa, estado/procedência,
    eixos (classe, risco, ambiguidade, impacto), resumo, evidências com arquivo:linha, domínio, saúde de parse,
    métricas AST e vizinhos com direção e peso. Use para decidir leitura, entender por que caiu num tier, ou conferir
    uma afirmação sem abrir o arquivo."""
    h = H(raiz); plano, erro = _plano(h)
    if erro: return erro
    itens = plano.get("itens") or []
    it = next((i for i in itens if i.get("simbolo") == simbolo), None) \
        or next((i for i in itens if str(i.get("simbolo", "")).endswith("." + simbolo)), None)
    if not it:
        cands = [i["simbolo"] for i in itens if simbolo.lower() in str(i.get("simbolo", "")).lower()][:8]
        return "não está no plano" + (f"; parecidos: {', '.join(cands)}" if cands else "")
    L = [f"`{it['simbolo']}` · {it.get('arquivo')}:{it.get('linha')} · hash {it.get('hash')}",
         f"tier {it.get('tier')} (piso técnico {it.get('piso_tier')}) — {it.get('motivo_piso_tecnico')}",
         f"estado {it.get('estado')} · classe {it.get('classe')} · risco {it.get('risco')} · ambiguidade {it.get('ambiguidade')} · impacto {it.get('impacto')} · confiança {it.get('confianca')}",
         f"pendente na fila: {'sim' if _pendente(it) else 'não'} · pontuação {it.get('pontuacao')} · domínio {it.get('dominio')}"]
    if it.get("herdado_de"): L.append(f"herdado de: {it['herdado_de']}")
    if it.get("resumo"): L.append(f"resumo: {it['resumo']}")
    for e in (it.get("evidencias") or [])[:6]: L.append(f"  evidência: {e}")
    sp = it.get("saude_parse")
    if sp: L.append(f"saúde de parse: {json.dumps(sp, ensure_ascii=False)}")
    for campo, rotulo in (("metricas_ast_local", "métricas AST (local)"), ("metricas_ast_filhos", "métricas AST (filhos)")):
        if it.get(campo): L.append(f"{rotulo}: {json.dumps(it[campo], ensure_ascii=False)}")
    ctx = it.get("contexto_relacionado") or []
    if ctx:
        L.append(f"vizinhos ({len(ctx)}):")
        for c in ctx[:10]:
            L.append(f"  {c.get('direcao')} {c.get('tipo_aresta')} peso {c.get('peso')} → `{c.get('simbolo')}`"
                     + (f" — {c['resumo_vizinho']}" if c.get("resumo_vizinho") else ""))
    return cortar("\n".join(L))

@ferramenta()
@guard
def harness_fila(tier: str = "", dominio: str = "", limite: int = 20, raiz: Optional[str] = None) -> str:
    """O que ainda falta mapear, por tier e domínio, do mais relevante para o menos (pontuação do plano).
    `tier`: forte|medio|economico|deterministico (vazio = todos). `dominio`: filtro parcial, sem distinguir maiúsculas.
    Use para decidir por onde começar, em vez de abrir plano-mapeamento.md."""
    h = H(raiz); plano, erro = _plano(h)
    if erro: return erro
    filas = plano.get("filas") or {}
    resumo = " · ".join(f"{t}={filas[t].get('total')}" for t in filas if isinstance(filas.get(t), dict))
    itens = [i for i in (plano.get("itens") or []) if _pendente(i)]
    if tier.strip(): itens = [i for i in itens if i.get("tier") == tier.strip()]
    if dominio.strip(): itens = [i for i in itens if dominio.strip().lower() in str(i.get("dominio", "")).lower()]
    if not itens: return f"fila vazia para esse filtro · pendentes por tier: {resumo}"
    itens.sort(key=lambda i: (-(i.get("pontuacao") or 0), str(i.get("simbolo"))))
    L = [f"{len(itens)} pendente(s) no filtro (mostrando {min(limite, len(itens))}) · pendentes por tier: {resumo}"]
    for i in itens[:limite]:
        L.append(f"- `{i['simbolo']}` [{i.get('tier')}/{i.get('classe')}] {i.get('arquivo')}:{i.get('linha')} · hash {i.get('hash')}"
                 f" · risco {i.get('risco')} · impacto {i.get('impacto')} · domínio {i.get('dominio')}")
    return cortar("\n".join(L))

@ferramenta()
@guard
def harness_cobertura(raiz: Optional[str] = None) -> str:
    """Quanto do mapa afirma o quê, por procedência, e se o marco de suficiência foi atingido.
    Buckets exaustivos e exclusivos: só `lido` é leitura de corpo; `herdado` afirma comportamento sem contexto;
    `estrutural` afirma forma, não comportamento. Use antes de prometer varredura completa."""
    h = H(raiz); plano, erro = _plano(h)
    if erro: return erro
    c = plano.get("cobertura_semantica") or {}
    if not c: return "plano sem cobertura_semantica — gerado por pipeline antigo"
    total = c.get("total") or 0
    L = [f"total {total} · resolvido {c.get('resolvido')} ({c.get('percentual_resolvido')}%) · lido {c.get('percentual_lido')}%"]
    for nome, qtd in (c.get("buckets") or {}).items():
        L.append(f"- {nome}: {qtd} ({100 * qtd // total if total else 0}%)")
    s = c.get("suficiencia") or {}
    if s:
        L.append(f"marco de suficiência: {'ATINGIDO' if s.get('atingido') else 'não atingido'}"
                 f" — {s.get('resolvidas')}/{s.get('total')} ({s.get('percentual')}%) · pendentes {s.get('pendentes')}")
        L.append(f"critério: {s.get('criterio')}")
    for tier, d in (c.get("por_tier") or {}).items():
        L.append(f"- {tier}: {d.get('resolvido')}/{d.get('total')} resolvidos ({d.get('percentual_resolvido')}%) · pendente {d.get('pendente')}")
    return cortar("\n".join(L))

@ferramenta()
@guard
def harness_taxonomia(raiz: Optional[str] = None) -> str:
    """Valores válidos dos eixos de classificação, lidos do plano vigente: classe, tier, nível e confiança.
    Use antes de emitir evento de mapeamento: valor fora destas listas faz o planner rejeitar o envelope inteiro."""
    h = H(raiz); plano, erro = _plano(h)
    if erro: return erro
    t = plano.get("taxonomia") or {}
    if not t: return "plano sem taxonomia — gerado por pipeline antigo"
    L = [f"taxonomia `{t.get('id')}` (do plano vigente; não copie estas listas para prompt, consulte aqui)"]
    for campo, rotulo in (("classes", "classe"), ("tiers", "tier"), ("niveis", "risco/ambiguidade/impacto"), ("confiancas", "confianca")):
        if t.get(campo): L.append(f"- {rotulo}: {', '.join(t[campo])}")
    return cortar("\n".join(L))

_PLANNERS: dict = {}


def _planner(pasta: Path):
    """O `planejar_mapeamento.py` que vive NESTA `.harness/`, carregado por caminho.

    Por caminho, e não por `import planejar_mapeamento`, por duas razões. A
    primeira é robustez: o import por nome depende de `sys.path` conter a pasta
    do script, o que vale quando o servidor sobe como `python .harness/...` e
    deixa de valer sob qualquer outro loader. A segunda é a que importa mais —
    com `raiz` apontando para outro repositório, o import por nome renderizaria
    o handoff DELE com o planner DAQUI, que é precisamente o skew de schema que
    a cópia por repositório existe para impedir. Cada handoff é renderizado pelo
    planner da mesma geração que o publicou.

    Carregamento tardio e com cache: são centenas de KB que só interessam
    durante `/mapear`, então quem só pergunta sobre o mapa não paga o parse."""
    import importlib.util
    alvo = pasta / "planejar_mapeamento.py"
    if not alvo.exists():
        raise ValueError(f"{alvo} não existe — o pipeline não foi instalado neste repo")
    chave = str(alvo)
    guardado = _PLANNERS.get(chave)
    assinatura = alvo.stat().st_mtime_ns
    if guardado and guardado[0] == assinatura:
        return guardado[1]
    spec = importlib.util.spec_from_file_location(f"_planner_{abs(hash(chave))}", alvo)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    _PLANNERS[chave] = (assinatura, modulo)
    return modulo


def _render_campanha(raiz: Optional[str]):
    """Handoff da onda corrente, pelas funções do próprio planner.

    Reusar `render_*` em vez de reimplementar não é economia de linha: o recorte
    é contrato — provenance verbatim, cabeçalho exato do envelope, domínio dos
    eixos. Duas implementações divergem, e divergir aqui derruba envelope."""
    pasta = H(raiz)
    pm = _planner(pasta)
    cabecalho, unidades = pm.carregar_handoff_campanha(pasta)
    return pm, pasta, cabecalho, unidades

@ferramenta()
@guard
def harness_onda(raiz: Optional[str] = None) -> str:
    """Resumo da onda corrente de /mapear: tier, modelo, paralelismo, partições com custo e envelope, orçamentos e checkpoint.
    É a primeira chamada de cada onda e substitui abrir `campanha-atual.jsonl`, cuja leitura é negada — a linha 1 embute
    os ids de unidade de cada partição e o índice de linhas, então nunca foi cabeçalho enxuto. Depois use harness_particao."""
    pm, _pasta, cabecalho, _unidades = _render_campanha(raiz)
    return pm.render_cabecalho_onda(cabecalho)

@ferramenta()
@guard
def harness_particao(indice: int, raiz: Optional[str] = None) -> str:
    """O recorte de UMA partição, pronto para colar no prompt do analista: unidades, símbolos com hash, arquivo:linha,
    piso técnico, domínio dos eixos, orçamentos, caminho do envelope e o cabeçalho exato que ele deve gravar.
    Índices vêm de harness_onda e começam em 1. Cole a saída sem reescrever: o planner compara provenance por igualdade exata."""
    pm, pasta, cabecalho, unidades = _render_campanha(raiz)
    # Sem `cortar`: truncar aqui removeria símbolos do fim da partição em
    # silêncio, e o analista devolveria um envelope incompleto que o planner
    # aceita — os símbolos cortados ficariam para sempre como lidos-e-ausentes.
    # Partição grande é cara de transportar; partição truncada é dado errado.
    return pm.render_prompt_particao(cabecalho, unidades, indice, pasta)

@ferramenta()
@guard
def harness_validar_envelope(envelope: str, raiz: Optional[str] = None) -> str:
    """Valida o envelope de uma partição de /mapear SEM aplicar e SEM escrever: lista TODOS os erros de uma vez, com a
    linha de cada um, e as normalizações que o planner fará sozinho (sinônimo, acento, campo constante). É a mesma
    validação do `--aplicar-eventos`. O analista chama antes de entregar, corrige todas as linhas listadas e chama de
    novo até `0 erro(s)`. `envelope` é o caminho publicado no recorte (.harness/eventos-...jsonl)."""
    base = raiz_de(raiz)
    pasta = base / ".harness"
    caminho = Path(envelope).expanduser()
    caminho = (caminho if caminho.is_absolute() else base / caminho).resolve()
    if caminho.parent != pasta.resolve() or not caminho.name.startswith("eventos-"):
        return f"recusado: {caminho} não é um envelope de partição em {pasta} (eventos-*.jsonl)"
    if not caminho.exists():
        return f"envelope ainda não existe: {caminho}"
    pm = _planner(pasta)
    resumo = pm.aplicar_eventos_transacional(pasta, caminho, base, somente_validar=True)
    return cortar(pm.render_resultado_envelope(resumo, somente_validar=True), 20000)


# ---------------------------------------------------------------- gravação estruturada de eventos
# Os valores permitidos vão no SCHEMA da ferramenta: o modelo vê as opções ao
# montar a chamada, e valor fora delas é recusado antes de chegar aqui. Isto
# duplica as tuplas CLASSES/NIVEIS/CONFIANCAS/TIERS do planner de propósito —
# o schema precisa existir quando o servidor sobe, antes de saber qual repo —,
# e testar_envelope.py falha se as duas listas divergirem.
from typing import Annotated, List, Literal
from pydantic import BaseModel, Field

# Teto do lote de harness_gravar_eventos: o contrato pede lotes de ~25; o schema publica maxItems,
# então o modelo vê o limite antes de chamar, e lote maior volta como erro de validação.
LOTE_MAXIMO = 30

NivelMapa = Literal["alto", "medio", "baixo"]


class EventoMapa(BaseModel):
    """Um evento de classificação, só com o que o analista julga ou copia do recorte."""
    unidade_id: str = Field(description="copiado do recorte, caractere por caractere")
    simbolo: str = Field(description="copiado do recorte, caractere por caractere")
    hash: str = Field(description="copiado do recorte, caractere por caractere")
    classe: Literal["regra", "orquestracao", "integracao", "transformacao", "estado",
                    "estrutura", "auxiliar", "ruido", "desconhecido"]
    risco: NivelMapa
    ambiguidade: NivelMapa
    impacto: NivelMapa
    confianca: Literal["deterministico", "lido", "humano"]
    tier: Literal["forte", "medio", "economico", "deterministico"]
    evidencias: List[str] = Field(min_length=1, max_length=5,
                                  description="3 a 5 itens; revisado=true exige ao menos um arquivo:linha (ex.: Pedido.cs:42)")
    resumo: str = Field(max_length=240, description="português do Brasil; responsabilidade local do símbolo")
    revisado: bool = Field(description="true só para corpo lido e concluído")
    escalonado_por_modelo: Optional[str] = Field(default=None, description="só no excepcional: claude-sonnet-5")
    motivo_escalonamento: Optional[str] = Field(default=None, description="só no excepcional, copiado do recorte")


def _gravar_atomico(caminho: Path, conteudo: str) -> None:
    temporario = caminho.with_name(f".{caminho.name}.{os.getpid()}.tmp")
    temporario.write_text(conteudo, encoding="utf-8", newline="\n")
    os.replace(temporario, caminho)


@ferramenta(ESCRITA_IDEMPOTENTE)
@guard
def harness_gravar_eventos(envelope: str, agente: str, modelo: str,
                           eventos: Annotated[List[EventoMapa], Field(max_length=LOTE_MAXIMO)],
                           raiz: Optional[str] = None) -> str:
    """Grava eventos de /mapear no envelope da partição, validando CADA um na hora (mesma validação do --aplicar-eventos).
    Só entram os válidos; os recusados voltam com o motivo, para você corrigir e mandar de novo só eles. Use em vez de
    escrever o JSONL à mão: não existe JSON quebrado, campo com nome errado nem valor fora do domínio.
    `envelope` é o caminho publicado no recorte; `agente`/`modelo` são os seus (vão para o cabeçalho, criado na primeira
    chamada). Mande em lotes de até ~25 eventos. Escreve só em .harness/eventos-*.jsonl; símbolo que já está no
    envelope é recusado — linha gravada errada se corrige com Edit no próprio envelope."""
    base = raiz_de(raiz)
    pasta = (base / ".harness").resolve()
    caminho = Path(envelope).expanduser()
    caminho = (caminho if caminho.is_absolute() else base / caminho).resolve()
    if caminho.parent != pasta or not caminho.name.startswith("eventos-") or caminho.suffix != ".jsonl":
        return f"recusado: {caminho} não é um envelope de partição em {pasta} (eventos-*.jsonl)"
    pm = _planner(pasta)
    campanha, _ = pm.carregar_handoff_campanha(pasta)
    cabecalho_esperado = {
        "schema_version": pm.SCHEMA,
        "geracao_catalogo": (campanha.get("geracao_catalogo") or {}).get("id"),
        "campanha_id": campanha.get("campanha_id"),
        "agente": agente, "modelo": modelo,
    }
    vistos: set = set()
    if caminho.exists():
        cabecalho, linha_cabecalho, entradas = pm.ler_envelope_linhas(caminho)
        for chave in ("geracao_catalogo", "campanha_id"):
            if cabecalho.get(chave) != cabecalho_esperado[chave]:
                return (f"recusado: o envelope existente é de outra {chave} ({cabecalho.get(chave)!r}; a campanha atual é "
                        f"{cabecalho_esperado[chave]!r}). Não misture: devolva `replanejar` ao orquestrador.")
        conteudo = "\n".join([linha_cabecalho] + [e["texto"] for e in entradas]) + "\n"
        for e in entradas:
            if isinstance(e["objeto"], dict):
                vistos.add((e["objeto"].get("simbolo"), e["objeto"].get("hash")))
    else:
        cabecalho = pm.validar_cabecalho_envelope(cabecalho_esperado)
        conteudo = json.dumps(cabecalho, ensure_ascii=False, separators=(",", ":")) + "\n"
    ctx = pm._contexto_aplicacao(pasta, base, cabecalho)
    dominio = pm.carregar_dominio(pasta)
    aceitos, recusados, avisos = [], [], []
    for indice, modelo_evento in enumerate(eventos, 1):
        bruto = modelo_evento.model_dump(exclude_none=True) if hasattr(modelo_evento, "model_dump") else dict(modelo_evento)
        try:
            # Rótulo "lote": a mensagem sai "lote linha 3: ...", o item 3 desta chamada.
            evento, avisos_evento = pm._validar_evento_envelope(bruto, indice, ctx, cabecalho, dominio, "lote")
            chave = (evento["simbolo"], evento["hash"])
            if chave in vistos:
                raise pm.ErroPlanejamento(f"lote linha {indice}: {chave[0]}@{chave[1]} já está no envelope")
            vistos.add(chave)
        except pm.ErroPlanejamento as exc:
            recusados.append(str(exc))
            continue
        avisos.extend(f"lote linha {indice}: {a}" for a in avisos_evento)
        # O que o cabeçalho já diz não se repete por evento.
        aceitos.append({k: v for k, v in evento.items() if k not in ("campanha_id", "geracao_catalogo")})
    if aceitos:
        conteudo += "".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in aceitos)
        _gravar_atomico(caminho, conteudo)
    L = [f"gravados: {len(aceitos)} · recusados: {len(recusados)} · envelope {caminho.name}"]
    return _render_gravacao(L, recusados, avisos)


def _render_gravacao(L: list, recusados: list, avisos: list) -> str:
    if recusados:
        L.append("recusados — corrija e mande de novo SÓ estes:")
        L.extend(f"  - {r}" for r in recusados)
    if avisos:
        L.append("normalizações (já aplicadas):")
        L.extend(f"  - {a}" for a in avisos[:30])
    return "\n".join(L)


# ---------------------------------------------------------------- curadoria de fluxo
def _curadoria(raiz: Optional[str]):
    """O `curar_fluxo.py` DESTE repo, carregado por caminho, como o planner."""
    import importlib.util
    base = raiz_de(raiz)
    alvo = base / ".harness" / "curar_fluxo.py"
    if not alvo.exists():
        raise ValueError(f"{alvo} não existe — reinstale o harness neste repo")
    spec = importlib.util.spec_from_file_location(f"_curar_{abs(hash(str(alvo)))}", alvo)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo, base / ".harness"


@ferramenta(ESCRITA)
@guard
def harness_curar_aresta(de: str, para: str, tipo: str, evidencia: str, autor: str, raiz: Optional[str] = None) -> str:
    """Fecha uma lacuna de fluxo que você ACHOU e PROVOU lendo o código: liga `de` → `para` (ids exatos do catálogo).
    `tipo`: chama | trata-casada | injeta | http-casada | publica-em | consome-de. `evidencia` cita arquivo:linha.
    `autor`: 'agente:<quem>' (lacuna mecânica, evidência inequívoca) ou 'humano:<nome>' (resposta a uma pergunta).
    Dúvida de intenção (dois destinos possíveis, reflexão sem prova) NÃO se cura aqui: pergunte ao humano antes.
    Vale na hora para harness_fluxo/harness_impacto; se o código de uma ponta mudar, a ligação volta como suspeita."""
    cf, pasta = _curadoria(raiz)
    try:
        item = cf.curar(pasta, de, para, tipo, evidencia, autor)
    except cf.Recusa as exc:
        return f"recusado: {exc}"
    return f"ligação curada: {item['de']} --{item['tipo']}--> {item['para']} · já vale para harness_fluxo e harness_impacto"


@ferramenta()
@guard
def harness_sugerir_padroes(raiz: Optional[str] = None) -> str:
    """Lacuna que se REPETE: mensagens despachadas sem handler ligado cujos handlers herdam da mesma base genérica.
    Cada candidato é um padrão que corrigiria todas de uma vez. Só leitura. Aprovar é decisão HUMANA:
    mostre os candidatos, pergunte, e só depois do sim explícito chame harness_aprovar_padrao."""
    cf, pasta = _curadoria(raiz)
    candidatos = cf.sugerir_padroes(pasta)
    if not candidatos:
        return "nenhum padrão candidato: não há lacuna de handler que se repita"
    return "\n".join(f"- base {c['base']} · argumento {c['trata_argumento']} · {c['handlers']} handler(s) · ex.: "
                     f"{', '.join(c['exemplos'])}" for c in candidatos)


@ferramenta(SUBSTITUI)
@guard
def harness_aprovar_padrao(base: str, trata_argumento: int, aprovado_por: str, raiz: Optional[str] = None) -> str:
    """Grava um padrão de fluxo ('classes que herdam de <base> tratam o argumento genérico N') — muda TODOS os fluxos.
    Só chame depois de o humano responder SIM explicitamente; `aprovado_por` é o nome dele, nunca um agente.
    Vale a partir da próxima extração (`python .harness/extrair.py`)."""
    cf, pasta = _curadoria(raiz)
    try:
        p = cf.aprovar_padrao(pasta, base, int(trata_argumento), aprovado_por)
    except cf.Recusa as exc:
        return f"recusado: {exc}"
    return f"padrão gravado: base {p['base']} trata o argumento {p['trata_argumento']} · rode a extração para aplicar"

@ferramenta()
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

@ferramenta()
@guard
def harness_impacto(simbolo: str, raiz: Optional[str] = None, profundidade: int = 2) -> str:
    """Quem depende de um símbolo, por peso (1.0 contrato casado, 0.9 injeção/herança, 0.4 nome de método, 0.3 http não casado), profundidade limitada.
    Leia como 'o que EU SEI que quebra'; termina declarando o que o grafo não vê. Use antes de mudar assinatura, rota, tópico ou transversal.
    A saída vem separada por salto: o salto 1 é o contexto para editar; o salto 2+ dimensiona risco e não deve ser aberto como contexto
    (no RepoGraph, 2 saltos colados como contexto pioraram o resultado). Para montar contexto de edição, profundidade=1 basta."""
    r = raiz_de(raiz)
    return cortar(rodar(r, "extrair.py", "--impacto", simbolo, "--profundidade", str(profundidade)))

SUFIXOS_RADICAL = ("IntegrationEventHandler", "DomainEventHandler", "NotificationHandler", "CommandHandler", "QueryHandler",
                   "EventHandler", "IntegrationEvent", "DomainEvent", "Notification", "Controller", "Endpoints", "Endpoint",
                   "Repository", "Repositorio", "Consumer", "Producer", "Publisher", "Validator", "Behavior", "Behaviour",
                   "Middleware", "Service", "Servico", "Handler", "Command", "Comando", "Query", "Consulta", "Worker", "Job",
                   "Client", "Cliente", "Gateway", "Adapter", "Component", "Hub", "Event", "Options", "Mapper", "Profile",
                   "Saga", "ProcessManager", "Orchestrator", "Orquestrador", "StateMachine", "Supervisor")


def _radical(nome: str) -> tuple[str, str]:
    sufixo = next((s for s in sorted(SUFIXOS_RADICAL, key=len, reverse=True) if nome.endswith(s) and nome != s), "")
    return nome[:len(nome) - len(sufixo)], sufixo


def _formas(radical: str) -> list[str]:
    """PascalCase, camelCase e kebab-case: o mesmo radical no tipo, no campo e no arquivo Angular."""
    kebab = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", radical).lower()
    return [radical, radical[:1].lower() + radical[1:], kebab]


def _trocar_radical(texto: str, velho: str, novo: str) -> str:
    """Troca o radical só onde ele é palavra inteira do identificador: `Order` troca em `IOrderRepository`,
    `OrderId` e `_order`, e não em `OrderingContext`, `Orders` nem `CreateOrder`."""
    for a, b in zip(_formas(velho), _formas(novo)):
        if a:
            texto = re.sub(r"(?<![a-z\-])" + re.escape(a) + r"(?![a-z])", lambda _m, b=b: b, texto)
    return texto


def _contratos_ratificados(h: Path) -> list[dict]:
    regras = ((js(h / "decisoes-arquitetura.json") or {}).get("regras") or {}).values()
    return [r for r in regras if r.get("detector") == "contrato-papel" and r.get("ativa", True)]


def _descrever_contrato(c: dict, nome: str) -> str:
    partes = []
    if c.get("bases"):
        partes.append("implementa " + " ou ".join(f"`{b.replace('{Nome}', nome)}`" for b in c["bases"]))
    if c.get("sealed"):
        partes.append("`sealed`")
    if c.get("record"):
        partes.append("`record`")
    return ", ".join(partes)


def _esqueleto_com_nome(bloco: str, nome: str, h: Path) -> list:
    m = re.search(r"^- exemplar: `([^`]+)` · id `[^`]+` — ([^\n]+?):(\d+)", bloco, re.M)
    if not m:
        return ["", "esqueleto com nome: a receita não tem exemplar — não há forma para copiar; pergunte ao time."]
    nome_ex, arquivo_ex = m.group(1), m.group(2)
    radical_ex, sufixo = _radical(nome_ex)
    radical_novo, _ = _radical(nome.strip())
    completo = radical_novo + sufixo
    L = ["", f"## Esqueleto para `{completo}` (forma do exemplar `{nome_ex}`)"]
    if not radical_ex or radical_ex == radical_novo:
        L.append(f"- radical do exemplar `{radical_ex or nome_ex}` não serve para troca: copie a forma à mão.")
    pasta_ex, _, arquivo_nome = arquivo_ex.rpartition("/")
    alvo = _trocar_radical(arquivo_ex, radical_ex, radical_novo) if radical_ex else arquivo_ex
    if alvo == arquivo_ex or not alvo.rpartition("/")[2].startswith((completo, _formas(radical_novo)[2])):
        extensao = arquivo_nome[arquivo_nome.find("."):] if "." in arquivo_nome else ".cs"
        alvo = (alvo.rpartition("/")[0] or pasta_ex) + "/" + completo + extensao
    L.append(f"- arquivo: `{alvo}` (um tipo por arquivo, nome do arquivo = nome do tipo — §12)")
    fonte = txt(h.parent / arquivo_ex)
    tipos_no_arquivo = re.findall(r"^\s*(?:public|internal)\s+(?:[a-z]+\s+)*(?:class|record|interface|struct|enum)\s+(\w+)", fonte, re.M)
    if len(tipos_no_arquivo) > 1:
        L.append(f"- o exemplar junta {len(tipos_no_arquivo)} tipos em `{arquivo_nome}` ({', '.join(tipos_no_arquivo[:4])}): "
                 "copie a forma, não o agrupamento — cada tipo novo no seu arquivo")
    ns = arquivo_ex.endswith(".cs") and (re.search(r"^\s*namespace\s+([\w.]+)", fonte, re.M)
                                         or re.search(r"namespace: `([^`]+)`", bloco))
    if ns:
        L.append(f"- namespace: `{_trocar_radical(ns.group(1), radical_ex, radical_novo) if radical_ex else ns.group(1)}`")
    contratos = [c for c in _contratos_ratificados(h) if any(completo.endswith(s) for s in c.get("sufixos") or [])]
    contrato = max(contratos, key=lambda x: max(len(s) for s in x.get("sufixos") or [""])) if contratos else None
    sk = re.search(r"- esqueleto \(assinaturas do exemplar\):\n\s*```\n(.*?)\n\s*```", bloco, re.S)
    if sk:
        linhas = [x[2:] if x.startswith("  ") else x for x in sk.group(1).splitlines()]
        if contrato and contrato.get("sealed"):
            linhas = [re.sub(r"\b(?<!sealed )(?<!static )(?<!abstract )class\b", "sealed class", x, count=1)
                      if i == 0 and "sealed" not in x else x for i, x in enumerate(linhas)]
        corpo = "\n".join(linhas)
        if radical_ex:
            corpo = _trocar_radical(corpo, radical_ex, radical_novo)
        L += ["- assinaturas (troca do radical `" + radical_ex + "` → `" + radical_novo + "`; dependência que não se aplica ao novo, troque):",
              "```", corpo, "```"]
    if contrato:
        L.append(f"- contrato ratificado `{contrato['id']}` ({contrato.get('quem', '?')} {contrato.get('data', '?')}): "
                 f"{_descrever_contrato(contrato, completo)} — a régua reprova sem isso")
    elif sufixo:
        L.append(f"- sem contrato ratificado para `*{sufixo}`: siga o exemplar; a proposta está em harness_arquitetura seção 9")
    existentes = [n for n in ((js(h / "catalogo.json") or {}).get("nos") or [])
                  if (n.get("nome") or str(n.get("id", "")).split(".")[-1]) == completo]
    for n in existentes[:3]:
        L.append(f"- **já existe** `{completo}` em {n.get('arquivo')}:{n.get('linha')} — é reuso, não criação")
    L.append(f"- forma de referência do papel: harness_exemplo `{_exemplo_do_sufixo(sufixo) or 'índice'}`")
    return L


@ferramenta()
@guard
def harness_receita(papel_ou_intencao: str, raiz: Optional[str] = None, tecnologia: str = "", nome: str = "") -> str:
    """'Como se cria um X aqui?': devolve a receita de arquitetura.md para um papel (endpoint, handler-comando, handler-query, consumer, job,
    repositorio, cliente-http, servico, mapper, enum, funcao-pura, angular-service, angular-component) ou uma intenção (criar, consultar, mensagem, background, persistir, externo, tela).
    Inclui exemplar real (arquivo:linha), esqueleto de assinaturas, pasta/sufixo/registro, checklist, variantes por tecnologia e a decisão humana (canônico/preferida) se houver.
    `nome` (ex.: CancelarPedido ou CancelarPedidoCommandHandler): acrescenta o esqueleto do NOVO tipo a partir do exemplar — arquivo e namespace
    com o radical trocado, assinaturas com o nome novo, contrato ratificado do papel e aviso se o tipo já existe."""
    r = raiz_de(raiz); h = r / ".harness"; arq = txt(h / "arquitetura.md")
    if not arq: return "arquitetura.md ausente — rode `python .harness/arquitetura.py`"
    mapa_int = {"criar": "handler-comando", "alterar": "handler-comando", "remover": "handler-comando", "consultar": "handler-query", "listar": "handler-query",
                "mensagem": "consumer", "fila": "consumer", "topico": "consumer", "tópico": "consumer", "background": "job", "agendado": "job",
                "worker": "job", "persistir": "repositorio", "banco": "repositorio", "externo": "cliente-http", "terceiro": "cliente-http",
                "tela": "angular-component", "front": "angular-service"}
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
                      "\n\nSeção 6 (intenção → receita):\n" + sec6.strip() + "\n\nPapel sem receita: pergunte ao time / veja outros repos (topologia); não invente o padrão."
                      f"\nForma de referência fora do repo: harness_exemplo `{_papel_exemplo(papel) or papel}` — vale só com o sim do humano para introduzir o papel.")
    if tecnologia:
        extra.append(f"(filtro tecnologia={tecnologia}: veja a linha '**{tecnologia}**' dentro da receita; se não existir, o repo não usa essa tecnologia neste papel — introduzir exige confirmação humana)")
    if nome.strip():
        extra += _esqueleto_com_nome(bloco, nome, h)
    return cortar("### " + bloco.strip() + ("\n\n" + "\n".join(extra) if extra else ""))


APELIDOS_EXEMPLO = {
    "marcador": "marcadores", "icommand": "marcadores", "iquery": "marcadores", "icommandhandler": "marcadores", "iqueryhandler": "marcadores",
    "comando": "command", "consulta": "query", "commandhandler": "handler-comando", "handler-command": "handler-comando",
    "handler": "handler-comando", "queryhandler": "handler-query", "result": "resultado", "validador": "validator",
    "validacao": "validator", "pipelinemediatr": "behavior", "behaviour": "behavior", "pipelinebehavior": "behavior",
    "entity": "entidade", "agregado": "entidade", "aggregate": "entidade", "raiz-de-agregado": "entidade",
    "value-object": "objeto-de-valor", "valueobject": "objeto-de-valor", "vo": "objeto-de-valor",
    "domain-event": "evento-de-dominio", "domainevent": "evento-de-dominio", "evento": "evento-de-dominio",
    "event-handler": "handler-evento", "eventhandler": "handler-evento", "notification-handler": "handler-evento",
    "notificationhandler": "handler-evento", "domaineventhandler": "handler-evento", "domain-service": "servico-de-dominio",
    "servico": "servico-de-dominio", "service": "servico-de-dominio", "repository": "repositorio", "irepository": "repositorio",
    "unit-of-work": "unidade-de-trabalho", "unitofwork": "unidade-de-trabalho", "iunitofwork": "unidade-de-trabalho", "uow": "unidade-de-trabalho",
    "configuration": "configuracao-ef", "entitytypeconfiguration": "configuracao-ef", "ef": "configuracao-ef", "dbcontext": "configuracao-ef",
    "leitura": "consultas", "read-model": "consultas", "integration-event": "evento-de-integracao", "integrationevent": "evento-de-integracao",
    "iproducer": "producer", "publisher": "producer", "publicador": "producer", "ipublisher": "producer",
    "outbox": "outbox-e-inbox", "inbox": "outbox-e-inbox", "idempotente": "outbox-e-inbox", "idempotencia": "outbox-e-inbox",
    "escrita-dupla": "outbox-e-inbox", "cancellationtoken": "cancelamento", "token": "cancelamento",
    "cancelamento-e-commit": "cancelamento", "sql": "consulta-sql-bruta", "sql-bruto": "consulta-sql-bruta",
    "fromsql": "consulta-sql-bruta", "sqlquery": "consulta-sql-bruta", "dapper": "consulta-sql-bruta",
    "n+1": "teste-contagem-consultas", "n-mais-um": "teste-contagem-consultas", "contagem": "teste-contagem-consultas",
    "interceptor": "teste-contagem-consultas", "erro": "resultado", "problemdetails": "resultado",
    "contrato-de-erro": "resultado",
    "concorrencia": "concorrencia-otimista", "concurrency": "concorrencia-otimista", "rowversion": "concorrencia-otimista",
    "optimistic-concurrency": "concorrencia-otimista", "dbupdateconcurrencyexception": "concorrencia-otimista",
    "etag": "concorrencia-otimista", "ifmatch": "concorrencia-otimista", "xmin": "concorrencia-otimista",
    "conflito": "concorrencia-otimista", "409": "concorrencia-otimista", "lost-update": "concorrencia-otimista",
    "atualizacao-perdida": "concorrencia-otimista", "paginacao": "paginacao-por-chave", "pagination": "paginacao-por-chave",
    "keyset": "paginacao-por-chave", "keyset-pagination": "paginacao-por-chave", "cursor": "paginacao-por-chave",
    "seek": "paginacao-por-chave", "rolagem-infinita": "paginacao-por-chave", "infinite-scroll": "paginacao-por-chave",
    "iconsumer": "consumer", "listener": "consumer", "subscriber": "consumer", "integrationeventhandler": "consumer",
    "iworker": "worker", "backgroundservice": "worker", "hostedservice": "worker", "ihostedservice": "worker", "background": "worker",
    "ijob": "job", "quartz": "job", "hangfire": "job", "agendado": "job", "scheduled": "job",
    "api": "controller", "minimal-api": "endpoint", "endpoints": "endpoint", "iendpointfilter": "filtro-endpoint", "filter": "filtro-endpoint",
    "imiddleware": "middleware", "exception-handler": "tratador-de-excecao", "iexceptionhandler": "tratador-de-excecao",
    "http-client": "cliente-http", "httpclient": "cliente-http", "client": "cliente-http", "gateway": "cliente-http",
    "adapter": "cliente-http", "externo": "cliente-http", "settings": "options", "opcoes": "options", "ioptions": "options",
    "healthcheck": "health-check", "ihealthcheck": "health-check", "authorization": "autorizacao", "policy": "autorizacao",
    "requirement": "autorizacao", "signalr": "hub", "mapper": "mapeamento", "mapping": "mapeamento", "profile": "mapeamento",
    "automapper": "mapeamento", "current-user": "usuario-atual", "icurrentuser": "usuario-atual", "iusuarioatual": "usuario-atual",
    "clock": "relogio", "timeprovider": "relogio", "datetime": "relogio", "di": "registro-di", "dependency-injection": "registro-di",
    "program": "registro-di", "registro": "registro-di", "teste": "teste-unitario", "unit-test": "teste-unitario",
    "integration-test": "teste-integracao", "component": "angular-component", "angular": "angular-component",
    "saga": "gerenciador-de-processo", "process-manager": "gerenciador-de-processo", "processmanager": "gerenciador-de-processo",
    "orquestrador": "gerenciador-de-processo", "orchestrator": "gerenciador-de-processo", "orquestracao": "gerenciador-de-processo",
    "supervisor": "gerenciador-de-processo", "scheduler-agent-supervisor": "gerenciador-de-processo",
    "maquina-de-estados": "gerenciador-de-processo", "state-machine": "gerenciador-de-processo",
    "statemachine": "gerenciador-de-processo", "estado-do-processo": "gerenciador-de-processo",
    "processo": "gerenciador-de-processo", "fila-duravel": "gerenciador-de-processo", "fila-de-trabalho": "gerenciador-de-processo",
    "202": "requisicao-assincrona", "accepted": "requisicao-assincrona", "polling": "requisicao-assincrona",
    "long-running": "requisicao-assincrona", "async-request-reply": "requisicao-assincrona",
    "request-reply": "requisicao-assincrona", "303": "requisicao-assincrona", "operacao-longa": "requisicao-assincrona",
    "processamento-assincrono": "requisicao-assincrona", "status-da-operacao": "requisicao-assincrona",
    "upsert": "escrita-atomica", "merge": "escrita-atomica", "on-conflict": "escrita-atomica", "onconflict": "escrita-atomica",
    "insert-or-update": "escrita-atomica", "get-or-create": "escrita-atomica", "skip-locked": "escrita-atomica",
    "skiplocked": "escrita-atomica", "fila-em-tabela": "escrita-atomica", "executeupdate": "escrita-atomica",
    "execute-update": "escrita-atomica", "condicao-de-corrida": "escrita-atomica", "race-condition": "escrita-atomica",
    "corrida": "escrita-atomica", "atomico": "escrita-atomica", "verificar-e-gravar": "escrita-atomica",
    "check-then-act": "escrita-atomica", "chave-de-idempotencia": "escrita-atomica", "idempotency-key": "escrita-atomica",
    "advisory-lock": "escrita-atomica", "reserva": "escrita-atomica",
    "bulk": "consulta-sql-bruta", "carga-em-massa": "consulta-sql-bruta", "sqlbulkcopy": "consulta-sql-bruta",
    "ordemdopipeline": "pipeline", "middlewareorder": "pipeline", "ordemdosmiddlewares": "pipeline", "userouting": "pipeline",
    "useauthentication": "pipeline", "useauthorization": "pipeline", "usecors": "pipeline", "cors": "pipeline", "hsts": "pipeline",
    "forwardedheaders": "pipeline", "useforwardedheaders": "pipeline", "xforwardedfor": "pipeline", "proxy": "pipeline",
    "balanceador": "pipeline", "loadbalancer": "pipeline",
    "ratelimit": "limite-de-taxa", "ratelimiting": "limite-de-taxa", "ratelimiter": "limite-de-taxa",
    "addratelimiter": "limite-de-taxa", "throttling": "limite-de-taxa", "throttle": "limite-de-taxa", "429": "limite-de-taxa",
    "toomanyrequests": "limite-de-taxa", "retryafter": "limite-de-taxa", "tokenbucket": "limite-de-taxa",
    "slidingwindow": "limite-de-taxa", "fixedwindow": "limite-de-taxa", "limitador": "limite-de-taxa",
    "timeout": "tempo-limite", "timeouts": "tempo-limite", "requesttimeout": "tempo-limite", "requesttimeouts": "tempo-limite",
    "withrequesttimeout": "tempo-limite", "504": "tempo-limite", "tempomaximo": "tempo-limite",
    "outputcache": "cache-de-saida", "outputcaching": "cache-de-saida", "cacheoutput": "cache-de-saida",
    "responsecache": "cache-de-saida", "responsecaching": "cache-de-saida", "cachehttp": "cache-de-saida",
    "evictbytag": "cache-de-saida", "cache": "cache-de-dados", "hybridcache": "cache-de-dados", "redis": "cache-de-dados",
    "distributedcache": "cache-de-dados", "idistributedcache": "cache-de-dados", "memorycache": "cache-de-dados",
    "imemorycache": "cache-de-dados", "cachedistribuido": "cache-de-dados", "stampede": "cache-de-dados",
    "getorcreateasync": "cache-de-dados", "opentelemetry": "observabilidade", "otel": "observabilidade",
    "otlp": "observabilidade", "telemetria": "observabilidade", "telemetry": "observabilidade",
    "observability": "observabilidade", "tracing": "observabilidade", "trace": "observabilidade", "traces": "observabilidade",
    "tracos": "observabilidade", "rastreamento": "observabilidade", "metricas": "observabilidade", "metrica": "observabilidade",
    "metrics": "observabilidade", "meter": "observabilidade", "imeterfactory": "observabilidade",
    "activitysource": "observabilidade", "activity": "observabilidade", "loggermessage": "observabilidade",
    "logforjado": "observabilidade", "loginjection": "observabilidade", "jsonconsole": "observabilidade", "log": "observabilidade", "logs": "observabilidade", "logging": "observabilidade", "ilogger": "observabilidade",
    "instrumentacao": "observabilidade", "instrumentation": "observabilidade", "aspire": "observabilidade",
    "aot": "api-aot", "nativeaot": "api-aot", "publishaot": "api-aot", "isaotcompatible": "api-aot", "trimming": "api-aot",
    "trim": "api-aot", "publishtrimmed": "api-aot", "jsonserializercontext": "api-aot", "sourcegenerator": "api-aot",
    "createslimbuilder": "api-aot", "il2026": "api-aot", "il3050": "api-aot", "invariantglobalization": "api-aot",
    "template": "template-seguro", "templates": "template-seguro", "ssti": "template-seguro", "razor": "template-seguro",
    "scriban": "template-seguro", "handlebars": "template-seguro", "dotliquid": "template-seguro", "fluid": "template-seguro",
    "htmlrenderer": "template-seguro", "email": "template-seguro", "htmlparapdf": "template-seguro", "autenticacao": "autorizacao-padrao",
    "authentication": "autorizacao-padrao", "login": "autorizacao-padrao", "jwt": "autorizacao-padrao", "jwtbearer": "autorizacao-padrao",
    "bearer": "autorizacao-padrao", "fallbackpolicy": "autorizacao-padrao", "allowanonymous": "autorizacao-padrao",
    "addauthentication": "autorizacao-padrao", "idor": "autorizacao", "bola": "autorizacao", "dono": "autorizacao", "dono-do-recurso": "autorizacao",
    "iauthorizationservice": "autorizacao", "sessao": "sessao-no-navegador", "session": "sessao-no-navegador", "cookie": "sessao-no-navegador",
    "cookies": "sessao-no-navegador", "csrf": "sessao-no-navegador", "xsrf": "sessao-no-navegador", "antiforgery": "sessao-no-navegador",
    "localstorage": "sessao-no-navegador", "sessionstorage": "sessao-no-navegador", "bff": "sessao-no-navegador",
    "cabecalhos": "cabecalhos-de-seguranca", "headers": "cabecalhos-de-seguranca", "securityheaders": "cabecalhos-de-seguranca",
    "csp": "cabecalhos-de-seguranca", "contentsecuritypolicy": "cabecalhos-de-seguranca", "xss": "cabecalhos-de-seguranca",
    "clickjacking": "cabecalhos-de-seguranca", "frameancestors": "cabecalhos-de-seguranca", "trustedtypes": "cabecalhos-de-seguranca",
    "sri": "cabecalhos-de-seguranca", "innerhtml": "cabecalhos-de-seguranca", "nginx": "cabecalhos-de-seguranca", "processstart": "comando-seguro",
    "processstartinfo": "comando-seguro", "shell": "comando-seguro", "cmd": "comando-seguro", "bash": "comando-seguro",
    "comandodosistema": "comando-seguro", "arquivo": "arquivo-seguro", "upload": "arquivo-seguro", "download": "arquivo-seguro",
    "iformfile": "arquivo-seguro", "filestream": "arquivo-seguro", "zip": "arquivo-seguro", "zipfile": "arquivo-seguro",
    "pathtraversal": "arquivo-seguro", "s3": "arquivo-seguro", "ssrf": "http-de-saida", "antissrf": "http-de-saida", "imds": "http-de-saida",
    "imdsv2": "http-de-saida", "urldefora": "http-de-saida", "webhook": "webhook-assinado", "webhooks": "webhook-assinado",
    "hmac": "webhook-assinado", "assinatura": "webhook-assinado", "signature": "webhook-assinado", "callback": "webhook-assinado",
    "pix": "webhook-pix", "mtls": "webhook-pix", "certificado": "webhook-pix", "certificadodecliente": "webhook-pix", "clientcertificate": "webhook-pix", "psp": "webhook-pix",
    "conciliacao": "caixa-de-avisos", "reconciliacao": "caixa-de-avisos", "deadletter": "caixa-de-avisos", "dlq": "caixa-de-avisos", "avisodepagamento": "caixa-de-avisos",
    "confirmarpagamento": "caixa-de-avisos", "csv": "exportar-planilha", "planilha": "exportar-planilha", "excel": "exportar-planilha", "xlsx": "exportar-planilha",
    "exportacao": "exportar-planilha", "exportar": "exportar-planilha", "csvhelper": "exportar-planilha", "closedxml": "exportar-planilha", "formula": "exportar-planilha",
    "pacote": "pacotes", "package": "pacotes", "nuget": "pacotes", "npm": "pacotes", "npmrc": "pacotes", "nugetconfig": "pacotes", "dependencia": "pacotes", "dependencias": "pacotes",
    "packagesourcemapping": "pacotes", "minreleaseage": "pacotes", "segredo": "segredos", "secret": "segredos",
    "secrets": "segredos", "usersecrets": "segredos", "secretsmanager": "segredos", "parameterstore": "segredos", "dataprotection": "segredos",
    "connectionstring": "segredos", "credencial": "segredos", "cripto": "criptografia", "hash": "criptografia", "senha": "criptografia",
    "password": "criptografia", "passwordhasher": "criptografia", "aes": "criptografia", "cifra": "criptografia", "random": "criptografia",
    "argon2": "criptografia", "bcrypt": "criptografia", "pbkdf2": "criptografia", "desserializacao": "desserializacao-segura",
    "deserializacao": "desserializacao-segura", "deserialization": "desserializacao-segura", "json": "desserializacao-segura",
    "jsonpolymorphic": "desserializacao-segura", "newtonsoft": "desserializacao-segura", "binaryformatter": "desserializacao-segura",
    "xml": "desserializacao-segura", "xxe": "desserializacao-segura", "xmlreader": "desserializacao-segura",
}
SUFIXO_EXEMPLO = {
    "IntegrationEventHandler": "consumer", "DomainEventHandler": "handler-evento", "NotificationHandler": "handler-evento",
    "EventHandler": "handler-evento", "CommandHandler": "handler-comando", "QueryHandler": "handler-query", "Handler": "handler-comando",
    "IntegrationEvent": "evento-de-integracao", "DomainEvent": "evento-de-dominio", "Event": "evento-de-dominio",
    "Notification": "evento-de-dominio", "Command": "command", "Comando": "command", "Query": "query", "Consulta": "query",
    "Validator": "validator", "Behavior": "behavior", "Behaviour": "behavior", "Repository": "repositorio",
    "Repositorio": "repositorio", "Service": "servico-de-dominio", "Servico": "servico-de-dominio", "Consumer": "consumer",
    "Producer": "producer", "Publisher": "producer", "Worker": "worker", "Job": "job", "Controller": "controller",
    "Endpoints": "endpoint", "Endpoint": "endpoint", "Middleware": "middleware", "Client": "cliente-http",
    "Cliente": "cliente-http", "Gateway": "cliente-http", "Adapter": "cliente-http", "Options": "options",
    "Hub": "hub", "Mapper": "mapeamento", "Profile": "mapeamento", "Component": "angular-component",
    "Saga": "gerenciador-de-processo", "ProcessManager": "gerenciador-de-processo", "Orchestrator": "gerenciador-de-processo",
    "Orquestrador": "gerenciador-de-processo", "StateMachine": "gerenciador-de-processo", "Supervisor": "gerenciador-de-processo",
}
PAPEL_RECEITA_EXEMPLO = {"servico": "servico-de-dominio"}


def _exemplo_do_sufixo(sufixo: str) -> str:
    return SUFIXO_EXEMPLO.get(sufixo, "")


def _papel_exemplo(papel: str) -> str:
    return PAPEL_RECEITA_EXEMPLO.get(papel, papel)


def _arquivo_exemplos(raiz: Optional[str]) -> Optional[Path]:
    candidatos = []
    try:
        candidatos.append(H(raiz) / "exemplos-padrao.md")
    except ValueError:
        pass
    candidatos.append(Path(__file__).resolve().parent / "exemplos-padrao.md")
    return next((c for c in candidatos if c.exists()), None)


def _secoes_exemplos(texto: str) -> dict:
    secoes = {}
    for m in re.finditer(r"^## (\S+)[^\n]*\n(.*?)(?=^## |\Z)", texto, flags=re.M | re.S):
        secoes[m.group(1).lower()] = m.group(0).strip()
    return secoes


def _resolver_papel_exemplo(pedido: str, secoes: dict) -> Optional[str]:
    bruto = "".join(c for c in unicodedata.normalize("NFKD", pedido.strip()) if not unicodedata.combining(c))
    chave = re.sub(r"[\s_]+", "-", bruto.lower())
    kebab = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", bruto).lower()
    for candidata in (chave, kebab):
        if candidata in secoes:
            return candidata
    if chave in APELIDOS_EXEMPLO:
        return APELIDOS_EXEMPLO[chave]
    if (junta := re.sub(r"[-.]", "", chave)) in APELIDOS_EXEMPLO:  # `on conflict`, `.npmrc`, `nuget.config`
        return APELIDOS_EXEMPLO[junta]
    _, sufixo = _radical(bruto[:1].upper() + bruto[1:])
    if sufixo in SUFIXO_EXEMPLO:
        return SUFIXO_EXEMPLO[sufixo]
    return next((s for s in secoes if s.startswith(chave) or chave.startswith(s)), None)


@ferramenta()
@guard
def harness_exemplo(papel: str = "", raiz: Optional[str] = None) -> str:
    """Forma de referência (few-shot) de UM papel: código curto e correto + 'Não faça', de exemplos-padrao.md.
    Aceita o papel (handler-comando, worker, producer, consumer, job, entidade, objeto-de-valor, repositorio, options...), um apelido
    (IWorker, IProducer, BackgroundService, Quartz, Profile...) ou um nome de tipo (CancelarPedidoCommandHandler → handler-comando).
    Sem papel: o índice. Autoridade: o exemplar canônico do repo (harness_receita) e o contrato ratificado vêm antes deste exemplo."""
    arquivo = _arquivo_exemplos(raiz)
    if not arquivo:
        return "exemplos-padrao.md ausente — reinstale o harness (vem com o núcleo)"
    texto = txt(arquivo)
    secoes = _secoes_exemplos(texto)
    if not papel.strip():
        return cortar(texto.split("\n## ")[0].strip())
    alvo = _resolver_papel_exemplo(papel, secoes)
    if not alvo or alvo not in secoes:
        return f"sem exemplo para '{papel}'. Papéis: " + ", ".join(secoes)
    return cortar(secoes[alvo] + "\n\n(se o repositório já tem o papel, a forma dele vence: harness_receita "
                  + "<papel> nome=<Novo>; contrato ratificado: harness_arquitetura seção 8)", MAX_EXEMPLO)

@ferramenta()
@guard
def harness_seguranca(assunto: str = "", raiz: Optional[str] = None) -> str:
    """Segurança, pela base local (OSV, CISA KEV, CWE, OWASP, W3C): consulte ANTES de escrever endpoint, upload, e-mail, template, webhook, login,
    chamada HTTP, SQL, criptografia, ou de acrescentar pacote. `assunto`: um tema em palavras ("upload", "webhook", "redirecionamento"), uma regra
    (template-de-entrada), um CWE (CWE-918), um pacote (npm/zod, NuGet/CsvHelper@33.1.0) ou uma folha da OWASP (folha File_Upload). Pacote é conferido também no
    registro público (existe? desde quando? alguém usa? é o nome certo?): pergunte antes de acrescentar, e com "não instale" ou "uma pessoa decide", pare e pergunte.
    Sem assunto: a situação da base e a lista de regras. Para varrer o código: `python .harness/seguranca.py`."""
    r = raiz_de(raiz); seguranca = _modulo_da_harness(r / ".harness", "seguranca")
    if not assunto.strip():
        return cortar("\n".join(seguranca.base.resumo_do_estado()) + "\n\nRegras: " + "; ".join(f"{nome} ({x.titulo})" for nome, x in seguranca.REGRAS.items()))
    return cortar(seguranca.explicar(assunto)[1])

@ferramenta()
@guard
def harness_arquitetura(raiz: Optional[str] = None, secoes: str = "0,1,3,4,7,8,9") -> str:
    """Resumo de arquitetura.md por seções: 0 identidade · 1 idioma dos identificadores · 2 projetos · 3 DI · 4 patterns com evidência · 6 intenção→receita · 7 perguntas abertas/respondidas · 8 regras de arquitetura e contratos ratificados (com o conserto) · 9 contratos por papel propostos pela convenção dominante do repo.
    Padrão 0,1,3,4,7,8,9. Use no início de /explicar, /reuso e /implementar em vez de reler o arquivo."""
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

SQL_LISTAR_INDICES = (
    "SQL Server — índices: SELECT t.name tabela, i.name indice, i.is_unique, i.is_primary_key, c.name coluna, "
    "ic.key_ordinal FROM sys.indexes i JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id "
    "JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id JOIN sys.tables t ON t.object_id = "
    "i.object_id WHERE t.name = '<Tabela>' ORDER BY i.name, ic.key_ordinal;\n"
    "SQL Server — FKs: SELECT fk.name, c.name coluna, OBJECT_NAME(fk.referenced_object_id) para FROM sys.foreign_keys fk "
    "JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id JOIN sys.columns c ON c.object_id = "
    "fkc.parent_object_id AND c.column_id = fkc.parent_column_id WHERE OBJECT_NAME(fk.parent_object_id) = '<Tabela>';\n"
    "PostgreSQL: SELECT indexname, indexdef FROM pg_indexes WHERE tablename = '<tabela>'; e SELECT conname, "
    "pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = '<tabela>'::regclass;")


def _modulo_da_harness(pasta: Path, nome: str):
    """Módulo do núcleo que vive NESTA `.harness/`, carregado por caminho (mesma geração; mesma razão do _planner)."""
    import importlib.util
    alvo = pasta / f"{nome}.py"
    if not alvo.exists():
        alvo = Path(__file__).resolve().parent / f"{nome}.py"
    if not alvo.exists():
        raise ValueError(f"{nome}.py ausente — reinstale o harness (núcleo 2.12+)")
    chave = f"{nome}:{alvo}"
    guardado = _PLANNERS.get(chave)
    if guardado and guardado[0] == alvo.stat().st_mtime_ns:
        return guardado[1]
    if str(alvo.parent) not in sys.path:
        sys.path.insert(0, str(alvo.parent))
    spec = importlib.util.spec_from_file_location(f"_{nome}_{abs(hash(chave))}", alvo)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo  # sem o registro, `@dataclass` não acha o próprio módulo
    try:
        spec.loader.exec_module(modulo)
    except BaseException:
        del sys.modules[spec.name]
        raise
    _PLANNERS[chave] = (alvo.stat().st_mtime_ns, modulo)
    return modulo


def _descrever_indices(entidade: str, info: dict, cc) -> list[str]:
    L = [f"## {entidade}" + (f" (tabela {info['tabela']})" if info.get("tabela") else "") + f" — fontes: {', '.join(info.get('fontes') or ['?'])}"]
    if info.get("chave"):
        L.append(f"- chave: {', '.join(info['chave'])}")
    if info.get("indices"):
        L.append("- índices: " + " · ".join(", ".join(i["colunas"]) + (" (único)" if i.get("unico") else "")
                                           + (f" [filtro: {i['filtro']}]" if i.get("filtro") else "") for i in info["indices"]))
    for filtro in info.get("filtros_globais") or []:
        nome = (f" `{filtro['nome']}`" + ("" if filtro.get("nome_literal", True) else " (constante)")) if filtro.get("nome") else ""
        L.append(f"- filtro global{nome} (HasQueryFilter, vale em toda leitura sem IgnoreQueryFilters): `{filtro['condicao']}` "
                 f"({filtro['arquivo']}:{filtro['linha']})")
    if info.get("uks"):
        L.append("- UK: " + " · ".join(", ".join(u["colunas"]) for u in info["uks"]))
    if info.get("fks"):
        L.append("- FK: " + " · ".join(f"{', '.join(f['colunas'])} → {f.get('para') or '?'} "
                                       f"({'com índice' if f.get('indexado') else 'FK sozinha não é índice'})" for f in info["fks"]))
    L.append(f"- colunas que abrem índice (o banco busca pela primeira coluna): {', '.join(cc.lideres(entidade, info))}")
    if not cc.confiavel(info):
        L.append("- só o MODELO descreve estes índices (configuração/atributo), não o banco: confirme com o humano antes de "
                 "afirmar que falta índice")
    return L


@ferramenta()
@guard
def harness_indices(entidade: str = "", raiz: Optional[str] = None) -> str:
    """Índices conhecidos de uma entidade — chave, índices, UK e FK — e de onde vêm: snapshot do EF, migração, .sql do
    repositório, configuração/atributo (descreve o modelo, não prova o banco) ou o que o humano informou em
    `.harness/indices-informados.json`. Sem `entidade`: o resumo e as entidades com DbSet sem nenhuma informação.
    Entidade desconhecida numa consulta a tunar: PERGUNTE ao humano (FK, UK, índices) — a resposta traz o SQL que os lista
    no banco — e grave o que ele informar em indices-informados.json; nunca presuma."""
    h = H(raiz)
    cc = _modulo_da_harness(h, "consultas_codigo")
    catalogo = js(h / "catalogo.json") or {}
    if "indices" not in catalogo:
        return "catalogo.json sem o catálogo de índices: rode `python .harness/extrair.py` (núcleo 2.12+)"
    conhecidos = cc.indices_conhecidos(catalogo, h)
    dbsets = catalogo.get("dbsets") or {}
    if entidade.strip():
        alvo = entidade.strip()
        chave = next((e for e in conhecidos if e.lower() == alvo.lower()), None) or \
            next((dbsets[d] for d in dbsets if d.lower() == alvo.lower() and dbsets[d] in conhecidos), None)
        if chave is None:
            return cortar(f"{alvo}: índices DESCONHECIDOS (nem snapshot, nem migração, nem .sql, nem informado). Antes de "
                          "tunar: pergunte ao humano FK, UK e índices dessa tabela — uma pergunta, e encerre o turno — e grave "
                          f"a resposta em .harness/{cc.ARQUIVO_INFORMADOS} no formato "
                          '{"Entidade": {"tabela": "...", "chave": ["Id"], "indices": [{"colunas": ["A", "B"], "unico": false}], '
                          '"uks": [{"colunas": ["X"]}], "fks": [{"colunas": ["ClienteId"], "para": "Cliente", "indexado": true}], '
                          '"filtros_globais": [{"condicao": "x => x.Ativo && acesso", "colunas": ["Ativo", "EmpresaId"]}], '
                          '"fonte": "quem e quando"}} (índice parcial: "filtro" no item do índice; filtro nomeado do EF Core '
                          '10: "nome" no item do filtro).\n'
                          'Para o humano obter os índices no banco:\n' + SQL_LISTAR_INDICES)
        return cortar("\n".join(_descrever_indices(chave, conhecidos[chave], cc)))
    L = [f"{len(conhecidos)} entidade(s) com índice conhecido"]
    for nome in sorted(conhecidos):
        info = conhecidos[nome]
        L.append(f"- {nome}" + (f" ({info['tabela']})" if info.get("tabela") else "") +
                 f": {len(info.get('indices') or [])} índice(s), chave {', '.join(info.get('chave') or ['?'])} · "
                 f"{', '.join(info.get('fontes') or [])}" + ("" if cc.confiavel(info) else " · só o modelo")
                 + (" · com filtro global (HasQueryFilter)" if info.get("filtros_globais") else ""))
    sem = sorted({e for e in dbsets.values() if e not in conhecidos})
    if sem:
        L.append(f"sem nenhuma informação de índice ({len(sem)}): {', '.join(sem[:30])} — pergunte antes de tunar consulta nelas")
    return cortar("\n".join(L))


@ferramenta()
@guard
def harness_regras_arquitetura(raiz: Optional[str] = None, inventario: bool = False) -> str:
    """Regras de arquitetura decididas pelo humano (decisoes-arquitetura.json → regras): id, título, detector, escopo e conserto.
    `inventario=true`: por regra, os arquivos de produção que a violam HOJE (só relatório, não reprova nada) — para
    dimensionar reforma. Registrar regra é decisão humana: `python .harness/arquitetura.py --regra ... --quem <nome>`."""
    r = raiz_de(raiz)
    if inventario:
        return cortar(rodar(r, "estrutura_codigo.py", "--regras", "--inventario", timeout=600))
    regras = [x for x in ((js(r / ".harness" / "decisoes-arquitetura.json") or {}).get("regras") or {}).values()
              if x.get("ativa", True)]
    if not regras:
        return "nenhuma regra de arquitetura registrada"
    return "\n".join(f"- {x['id']}: {x['titulo']} · {('detector ' + x['detector']) if x.get('detector') else 'cobrada no plano (sem medição)'} · escopo {x.get('escopo', '**/*.cs')} · "
                     f"{x.get('quem', '?')} {x.get('data', '?')}\n  conserto: {x['conserto']}" for x in regras)

@ferramenta()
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

@ferramenta()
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

@ferramenta()
@guard
def harness_transversais(raiz: Optional[str] = None) -> str:
    """transversais.md: middleware, filtros, behaviors, handlers de exceção, jobs, hubs — com registro, escopo, ordem e anotação. Anotar uma vez; nunca abrir ao trabalhar em quem os atravessa."""
    r = raiz_de(raiz); return cortar(txt(r / ".harness" / "transversais.md") or "transversais.md ausente — rode extrair.py")

@ferramenta()
@guard
def harness_topologia(chave: str = "", raiz: Optional[str] = None) -> str:
    """Quem fala com quem entre os repositórios (topologia-repos.md do --federar). Passe um tópico/fila ou rota para achar o OUTRO lado; vazio devolve o resumo."""
    r = raiz_de(raiz); t = txt(r / ".harness" / "topologia-repos.md")
    if not t: return "topologia-repos.md ausente neste repo — rode `python .harness/extrair.py --federar <repo1> <repo2> ...`"
    if not chave: return cortar(t[:4000])
    linhas = [l for l in t.splitlines() if chave.lower() in l.lower()]
    return cortar("\n".join(linhas) or f"`{chave}` não aparece na topologia: o outro lado está fora dos repos mapeados — pergunta para o time")

def _repos_registrados() -> list:
    """Caminhos de repos com harness nesta máquina (repos.txt), sem duplicar."""
    vistos, saida = set(), []
    for linha in txt(REGISTRO).splitlines():
        alvo = linha.strip()
        if not alvo or alvo in vistos:
            continue
        vistos.add(alvo)
        caminho = Path(alvo).expanduser()
        if (caminho / ".harness" / "catalogo.json").exists():
            saida.append(caminho)
    return saida


def _geracao_de(repo: Path) -> str:
    cat = js(repo / ".harness" / "catalogo.json") or {}
    return str((cat.get("geracao") or {}).get("id", "?"))[:12]


def _frescura_federacao(local: Path, remotos: list) -> list:
    """A topologia é um par (JSON+MD) congelado no momento do --federar. Se qualquer
    catálogo envolvido é mais novo que ela, a relação entre repos não pode ser afirmada."""
    topo = local / ".harness" / "topologia-repos.md"
    if not topo.exists():
        return ["topologia ausente"]
    quando = topo.stat().st_mtime
    velhos = [r.name for r in [local] + remotos
              if (r / ".harness" / "catalogo.json").exists()
              and (r / ".harness" / "catalogo.json").stat().st_mtime > quando]
    return velhos


@ferramenta()
@guard
def harness_impacto_federado(chave: str, simbolo: str = "", profundidade: int = 2, raiz: Optional[str] = None) -> str:
    """Travessia entre repositórios numa chamada: dado um tópico, fila ou rota (`chave`), diz quem está do outro lado
    E calcula o impacto lá, em vez de obrigar a encadear harness_topologia → harness_usar → harness_impacto trocando a raiz da sessão.
    Passe `simbolo` para calcular o impacto também no repo local. O cabeçalho declara a geração de cada repo e avisa quando o par
    topológico está velho — nesse caso nenhuma relação entre repos deve ser afirmada até refederar."""
    local = raiz_de(raiz)
    t = txt(local / ".harness" / "topologia-repos.md")
    if not t:
        return "topologia-repos.md ausente neste repo — rode `python .harness/extrair.py --federar <repo1> <repo2> ...`"
    linhas = [l for l in t.splitlines() if chave.lower() in l.lower()]
    if not linhas:
        return (f"`{chave}` não aparece na topologia: o outro lado está fora dos repos mapeados — pergunta para o time. "
                "O mapa afirma presença, nunca ausência.")
    remotos = [r for r in _repos_registrados()
               if r.resolve() != local.resolve() and any(r.name.lower() in l.lower() for l in linhas)]
    velhos = _frescura_federacao(local, remotos)
    cab = [f"chave `{chave}` · local {local.name} (geração {_geracao_de(local)})"]
    cab += [f"outro lado: {r.name} (geração {_geracao_de(r)})" for r in remotos]
    if velhos:
        cab.append("PAR TOPOLÓGICO VELHO — catálogo mais novo que a topologia em: " + ", ".join(velhos)
                   + ". Não afirme relação entre repos até rodar --federar de novo.")
    if not remotos:
        cab.append("nenhum repo registrado casa com as linhas abaixo — veja harness_repos e registre o outro lado")
    partes = ["\n".join(cab), "## topologia\n" + "\n".join(linhas[:40])]
    if simbolo:
        partes.append(f"## impacto local ({local.name})\n"
                      + rodar(local, "extrair.py", "--impacto", simbolo, "--profundidade", str(profundidade)).strip())
        for r in remotos:
            partes.append(f"## impacto em {r.name}\n"
                          + rodar(r, "extrair.py", "--impacto", simbolo, "--profundidade", str(profundidade)).strip())
    else:
        partes.append("(sem `simbolo`: só a topologia. Passe o símbolo para calcular o impacto dos dois lados.)")
    return cortar("\n\n".join(partes))


@ferramenta()
@guard
def harness_regras(termo: str, raiz: Optional[str] = None) -> str:
    """Regras de negócio (regras.md) cujo símbolo ou texto casa com o termo — validação, cálculo, decisão, invariante, com a condição literal. `[inferido]` = hipótese, não confirmada."""
    r = raiz_de(raiz); b = blocos(txt(r / ".harness" / "regras.md"))
    ts = expandir(r / ".harness", re.split(r"[,\s]+", termo))
    hits = [(k, corpo) for k, (hdr, corpo) in b.items() if any(t in (k + corpo).lower() for t in ts)]
    if not hits: return f"nenhuma regra mapeada para {ts} — pode ser encanamento, ou regra ainda não mapeada (/mapear). Não é ausência de regra no código."
    return cortar("\n\n".join(f"## {k}\n{corpo[:1200]}" for k, corpo in hits[:8]))

@ferramenta()
@guard
def harness_trabalhos(slug: str = "", raiz: Optional[str] = None, secao: str = "") -> str:
    """Tarefas do harness (trabalhos/*.md). Sem slug: a lista com veredito, e a árvore do /reuso-granular (raiz, partes,
    onda, ordem, sessão, decisões abertas e as partes de outro repositório). Com slug: o conteúdo (bastão entre sessões), cortado em 7.000 caracteres — o corte lista os
    títulos. Com slug e `secao` (parte do título, sem acento ou caixa): só aquela seção, com as subseções."""
    r = raiz_de(raiz); h = r / ".harness"; d = h / "trabalhos"
    if slug:
        p = d / (slug if slug.endswith(".md") else slug + ".md"); t = txt(p)
        if not t: return f"{p.name} não existe"
        if secao:
            return cortar(_secao_md(t, secao) or f"seção '{secao}' não existe em {p.name}. Títulos: " + "; ".join(_titulos_md(t)))
        if len(t) > MAX:
            return cortar(t) + "\nTítulos (leia o resto com secao=<título>): " + "; ".join(_titulos_md(t))
        return t
    arvore = _modulo_arvore(h)
    if arvore is not None:
        return _lista_em_arvore(h, arvore)
    out = []
    for p in sorted(d.glob("*.md")):
        if p.name == "README.md": continue
        t = txt(p); v = re.search(r"^veredito:\s*(.*)$", t, re.M)
        out.append(f"- {p.stem} · veredito: {v.group(1).strip() if v else '?'}")
    return "\n".join(out) or "nenhum trabalho"

def _normal(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower().strip(" #*")

def _titulos_md(texto: str) -> list:
    return [l.strip() for l in texto.splitlines() if re.match(r"^#{1,6}\s+\S", l)]

def _secao_md(texto: str, nome: str) -> Optional[str]:
    """De um título que contém `nome` até o próximo título de nível igual ou maior."""
    alvo, linhas = _normal(nome), texto.splitlines()
    for i, linha in enumerate(linhas):
        m = re.match(r"^(#{1,6})\s+(.*)$", linha)
        if not m or alvo not in _normal(m.group(2)): continue
        fim = next((j for j in range(i + 1, len(linhas))
                    if (n := re.match(r"^(#{1,6})\s", linhas[j])) and len(n.group(1)) <= len(m.group(1))), len(linhas))
        return "\n".join(linhas[i:fim])
    return None

def _lista_em_arvore(h: Path, arvore) -> str:
    todos = arvore.trabalhos(h)
    def linha(t, repositorio: Optional[Path] = None) -> str:
        campos = [f"{t.slug} · veredito: {t.veredito or '?'}"]
        if t.papel == "raiz" and t.pausado: campos.append(f"PAUSADO ({t.pausado})")
        if t.papel == "parte":
            campos += [f"onda {t.onda}" if t.onda else "", f"ordem {t.ordem}" if t.ordem else ""]
            if repositorio is not None and repositorio.resolve() != h.resolve().parent: campos.append(f"em {repositorio.name}")
            sessao = arvore.sessao_da_parte((repositorio or h.parent) / ".harness", t.slug)
            campos.append(f"sessão {sessao[:8]}…" if sessao else "sem sessão")
        abertas = len(arvore.RE_DECISAO_ABERTA.findall(t.texto))
        if abertas: campos.append(f"{abertas} decisão(ões) aberta(s)")
        return " · ".join(c for c in campos if c)
    out, vistos = [], set()
    for t in todos.values():
        if t.papel != "raiz": continue
        vistos.add(t.slug)
        out.append(f"- {linha(t)} · raiz de {len(t.filhos)} parte(s)")
        _, partes = arvore.arvore_completa(h, t.slug)
        for s, repositorio, parte in partes:
            vistos.add(s)
            if parte is None:
                out.append(f"  - {s} · não encontrada: liste o repositório dela em `repositorios:` do raiz")
            else:
                out.append(f"  - {linha(parte, repositorio)}")
    for t in todos.values():
        if t.slug in vistos: continue
        sufixo = ""
        if t.papel == "parte":
            sufixo = (f" · parte de {t.pai}, fora de `filhos:` do raiz" if t.pai in todos
                      else f" · parte de {t.pai or '?'} (raiz fora deste repositório)")
        out.append(f"- {linha(t)}{sufixo}")
    return "\n".join(out) or "nenhum trabalho"

@ferramenta()
@guard
def harness_vocabulario(termo: str = "", raiz: Optional[str] = None) -> str:
    """Expande um termo de negócio pelos sinônimos do vocabulário (ou lista os eixos). Use antes de buscar por texto no código."""
    r = raiz_de(raiz); h = r / ".harness"
    if termo: return f"{termo} → {expandir(h, [termo])}"
    return cortar(txt(h / "vocabulario.md")[:3000] or "vocabulario.md ausente")

if __name__ == "__main__":
    srv.run(transport="stdio")
