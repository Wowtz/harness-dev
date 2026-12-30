#!/usr/bin/env python3
"""Preflight como mecanismo, não como instrução (hook SessionStart).

O protocolo manda conferir geração, HEAD, dirty e pendências antes de agir. Instrução
em prosa depende do modelo lembrar; este hook põe o estado no contexto antes da primeira
palavra. Também grava a fotografia do que já estava sujo, que o hook de detecção usa
depois para saber o que ESTA sessão mexeu.

Silencioso quando não há `.harness/`: repositório sem harness não recebe ruído.
Nunca bloqueia: erro aqui vira aviso, não parede — quem barra escrita é o portão.
"""
from __future__ import annotations

import json
import os
import time
import re
import subprocess
import sys
from pathlib import Path

BASELINE = ".harness/.sessao-baseline.json"
INICIO, PRAZO = time.monotonic(), 17  # o settings.json corta o hook aos 20 s, e cortado ele não mostra nada


DIAS_DA_FOTOGRAFIA = 7


def arquivo_baseline(raiz: Path, sessao: str | None = None) -> Path:
    """A fotografia é da sessão: no /reuso-granular várias sessões rodam no mesmo checkout, e com um arquivo só a
    que abrisse depois gravaria por cima da fotografia das outras."""
    chave = re.sub(r"[^\w-]", "", str(sessao or ""))[:36]
    return raiz / ".harness" / (f".sessao-baseline-{chave}.json" if chave else ".sessao-baseline.json")


def podar_fotografias(h: Path) -> None:
    limite = time.time() - DIAS_DA_FOTOGRAFIA * 86400
    for velha in h.glob(".sessao-baseline-*.json"):
        try:
            if velha.stat().st_mtime < limite:
                velha.unlink()
        except OSError:
            pass

# O preflight tem acento e `·`; no Windows o locale e cp1252 e o texto sairia
# em bytes que nao sao UTF-8 valido.
for _fluxo in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


class GitIndisponivel(Exception):
    pass


def fotografia_vale(baseline: Path, origem: str, sessao: str | None) -> bool:
    """Compactação e retomada continuam a MESMA sessão: a fotografia dela continua valendo.

    O SessionStart roda também depois de compactar (`source: "compact"`) e ao retomar
    (`"resume"`). Regravar a fotografia ali absorvia no "já estava sujo" tudo o que a sessão
    tinha alterado antes, e a detecção pós-escrita deixava de ver justamente isso. Fotografia
    de outra sessão (ou sem sessão gravada) não vale: refaz.
    """
    if origem not in ("compact", "resume") or not sessao:
        return False
    try:
        return json.loads(baseline.read_text(encoding="utf-8")).get("sessao") == sessao
    except (OSError, ValueError):
        return False


def git(raiz: Path, *args: str, cru: bool = False) -> str:
    """Saida do git, ou `GitIndisponivel` — nunca vazio disfarcado de sucesso.

    Devolver "" no erro fazia `dirty_agora` virar False numa arvore suja, e o
    preflight entao AFIRMAVA o contrario do real justamente no campo que a
    secao 0 do contrato manda conferir. Preflight que falha precisa dizer que
    falhou; silencio aqui e pior que ausencia.
    """
    try:
        processo = subprocess.run(
            ["git", *args], cwd=raiz, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=15,
        )
    except Exception as erro:
        raise GitIndisponivel(erro.__class__.__name__) from erro
    if processo.returncode != 0:
        raise GitIndisponivel((processo.stderr or "").strip()[:80] or "codigo != 0")
    return (processo.stdout or "") if cru else (processo.stdout or "").strip()


def sujos(raiz: Path) -> list[str]:
    """Caminhos sujos, do jeito que o git os grava. Fonte única das duas metades (fotografia e detecção).

    `-z` e `core.quotepath=off`: sem eles, o `strip` da saída inteira cortava a 1ª letra do
    primeiro caminho quando a linha começava com espaço (` M src/a.cs` virava `rc/a.cs`), o que
    fazia a detecção acusar — e mandar reverter — arquivo que o humano já tinha alterado; nome com
    acento saía entre aspas com octal; e renomeação vinha como o texto literal `a -> b`.
    """
    # --untracked-files=all: sem ele, pasta nova vira UM item (`?? src/vencimentos/`) que nunca casa
    # com os arquivos da lista autorizada, e a detecção acusava todos os arquivos novos de uma vez.
    itens = git(raiz, "-c", "core.quotepath=off", "status", "--porcelain=v1", "--untracked-files=all", "-z",
                cru=True).split("\0")
    caminhos, i = [], 0
    while i < len(itens):
        entrada, i = itens[i], i + 1
        if len(entrada) < 4:
            continue
        caminhos.append(entrada[3:])
        if "R" in entrada[:2] or "C" in entrada[:2]:
            i += 1  # com -z, renomeação/cópia traz o caminho de origem no item seguinte
    return sorted(caminhos)


def trabalhos(raiz: Path) -> tuple[list[str], list[str]]:
    pasta = raiz / ".harness" / "trabalhos"
    aprovados, abertos = [], []
    if not pasta.is_dir():
        return aprovados, abertos
    for arquivo in sorted(pasta.glob("*.md")):
        texto = arquivo.read_text(encoding="utf-8", errors="replace")
        achado = re.search(r"^\s*veredito:\s*(\w+)\s*$", texto, flags=re.MULTILINE)
        estado = achado.group(1) if achado else "?"
        if estado == "aprovado":
            aprovados.append(arquivo.stem)
        elif estado in {"elaboracao", "pendente"}:
            abertos.append(f"{arquivo.stem} ({estado})")
    return aprovados, abertos


def falhas_exploradas(raiz: Path) -> str:
    """A falha que entrou em ataque no meio do mês e atinge repositório desta máquina; vazio quando não há o que contar."""
    if not (raiz / ".harness" / "exploradas.py").is_file():
        return ""
    processo = subprocess.run(
        [sys.executable, str(raiz / ".harness" / "seguranca.py"), "--exploradas", "--breve"], cwd=raiz, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=max(1.0, PRAZO - (time.monotonic() - INICIO)),
    )
    if processo.returncode != 0:
        raise RuntimeError(((processo.stderr or "").strip().splitlines() or [f"código {processo.returncode}"])[-1][:160])
    return processo.stdout.strip()


def main() -> int:
    try:
        entrada = json.load(sys.stdin) if not sys.stdin.isatty() else {}
    except Exception:
        entrada = {}
    raiz = Path(entrada.get("cwd") or ".").resolve()
    h = raiz / ".harness"
    if not (h / "catalogo.json").exists():
        return 0
    origem, sessao = entrada.get("source") or "startup", entrada.get("session_id")

    linhas = ["## preflight do harness (injetado pelo hook, não é afirmação do modelo)"
              + (" — reinjetado depois da compactação" if origem == "compact" else "")]
    try:
        catalogo = json.loads((h / "catalogo.json").read_text(encoding="utf-8-sig"))
        geracao = catalogo.get("geracao") or {}
    except Exception as erro:
        catalogo, geracao = None, {}
        linhas.append(f"- catálogo ilegível ({erro.__class__.__name__}); trate o mapa como ausente")

    if catalogo is not None:
        try:
            head_atual = git(raiz, "rev-parse", "--short", "HEAD")
            dirty_agora = bool(sujos(raiz))
        except GitIndisponivel as erro:
            linhas.append(
                f"- HEAD E DIRTY NÃO VERIFICADOS: git não respondeu ({erro}). "
                "A seção 0 exige conferir os dois; não afirme que o catálogo está atual."
            )
            head_atual, dirty_agora = None, None
        linhas.append(
            f"- geração {str(geracao.get('id', '?'))[:12]} · catálogo gravado em HEAD "
            f"{str(geracao.get('head', '?'))[:7]} (dirty={geracao.get('dirty')}) · HEAD agora "
            f"{head_atual or '?'} (dirty={'?' if dirty_agora is None else dirty_agora})"
        )
        if head_atual and str(geracao.get("head", ""))[:7] not in ("", head_atual[:7]):
            linhas.append("- CATÁLOGO OBSOLETO: o HEAD mudou desde a extração. Rode /topo antes de afirmar qualquer coisa do mapa.")

    # Vazio é rastro de partição abortada antes do primeiro byte: não é leitura pendente.
    pendentes = sorted(
        p.name for p in h.glob("eventos-*.jsonl")
        if p.stat().st_size > 0 and p.read_text(encoding="utf-8-sig", errors="replace").strip()
    )
    if pendentes:
        linhas.append(f"- ENVELOPE PENDENTE: {', '.join(pendentes[:6])} — aplique pelo planner antes de abrir nova onda")

    aprovados, abertos = trabalhos(raiz)
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from portao_escrita import carregar_arvore, trabalhos_aprovados
        liberados = {p.stem for p in trabalhos_aprovados(raiz, sessao)}
        aprovados = [a for a in aprovados if a in liberados]
        arvore = carregar_arvore(raiz)
        ligado = arvore.vinculo(h, sessao) if arvore is not None else None
        if ligado:
            linhas.append(f"- /reuso-granular: esta sessão é {ligado.get('papel')} {ligado.get('slug') or ''}".rstrip()
                          + (" — só os arquivos dela são liberados" if ligado.get("papel") == "parte" else ""))
    except Exception as erro:
        linhas.append(f"- árvore do /reuso-granular não lida ({erro.__class__.__name__}): confie no portão, não nesta lista")
    if aprovados:
        linhas.append(f"- trabalho aprovado (autoriza escrita): {', '.join(aprovados)}")
    if abertos:
        linhas.append(f"- trabalhos em aberto: {', '.join(abertos[:6])}")
    if not aprovados:
        linhas.append("- nenhum trabalho aprovado: o portão vai recusar escrita em código até /reuso fechar um plano")

    try:
        from portao_escrita import pedido_do_mes
        if pedido := pedido_do_mes(raiz):
            linhas.append(f"- {pedido} Até lá o portão recusa escrita em código.")
    except Exception as erro:
        linhas.append(f"- LISTA DE FRAGILIDADES E CVEs NÃO CONFERIDA ({erro.__class__.__name__}: {erro}): reinstale o harness")

    topo = h / "topologia-repos.md"
    if topo.exists() and (h / "catalogo.json").stat().st_mtime > topo.stat().st_mtime:
        linhas.append("- par topológico velho: não afirme relação entre repositórios até refederar")

    try:
        podar_fotografias(h)
        baseline = arquivo_baseline(raiz, sessao)
        if not fotografia_vale(baseline, origem, sessao):
            baseline.write_text(
                json.dumps({"sessao": sessao, "sujos": sujos(raiz)}, ensure_ascii=False), encoding="utf-8"
            )
    except (GitIndisponivel, Exception):
        # Sem fotografia a deteccao pos-escrita nao roda, e ela e a metade
        # "detecta o que o portao nao previne". Dizer isso e obrigatorio.
        linhas.append("- SEM FOTOGRAFIA INICIAL: a detecção pós-escrita fica cega nesta sessão; só o portão protege")

    # Por último, porque pode ir à rede: o que vem antes não depende dela. No texto vai na frente.
    exploradas = ""
    try:
        if exploradas := falhas_exploradas(raiz):
            linhas.insert(1, f"- {exploradas}\n  Comece a primeira resposta contando isto ao humano, com o conserto. Não trava a escrita.")
    except Exception as erro:
        linhas.append(f"- FALHAS EXPLORADAS NÃO CONFERIDAS ({erro.__class__.__name__}: {erro}): rode `python .harness/seguranca.py --exploradas`")

    texto = "\n".join(linhas)
    if exploradas:  # `systemMessage` aparece para a pessoa; o texto comum só chega ao modelo
        texto = json.dumps({"systemMessage": exploradas, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": texto}}, ensure_ascii=False)
    print(texto)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as erro:  # preflight nunca derruba a sessão
        print(f"preflight do harness falhou ({erro.__class__.__name__}: {erro})", file=sys.stderr)
        raise SystemExit(0)
