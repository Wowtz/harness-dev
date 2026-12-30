#!/usr/bin/env python3
"""Segurança das aplicações: varre repositórios, avisa o que é crucial e mantém a base de fragilidades e CVEs em dia.

    python .harness/seguranca.py                       este repositório
    python .harness/seguranca.py --pasta C:\\Repos      todos os repositórios raiz da pasta (worktree e segundo clone ficam de fora)
    python .harness/seguranca.py --atualizar           baixa OSV, CISA KEV, EPSS, CWE, OWASP, W3C, .NET, Node e fim de suporte
    python .harness/seguranca.py --estado              data da base e o que falta nela
    python .harness/seguranca.py --exploradas          o que entrou na lista de falhas usadas em ataque e atinge estes repositórios
    python .harness/seguranca.py --adiar --quem "Ana"  deixa o pedido do mês para amanhã
    python .harness/seguranca.py --explicar CWE-1336   uma regra, um CWE ou um pacote (npm/lodash@4.17.15)
    python .harness/seguranca.py --pacote npm/zod      antes de instalar: existe? desde quando? alguém usa? tem falha conhecida?
    python .harness/seguranca.py --confirmar CHAVE --motivo "…" [--gravidade critica]     candidato que, lido o código, é falha
    python .harness/seguranca.py --descartar CHAVE --motivo "…"                            candidato que, lido o código, não é
    python .harness/seguranca.py --aceitar CHAVE --quem "Ana" --motivo "…" [--ate 2027-03-31]   falha que uma pessoa decidiu manter
    python .harness/seguranca.py --registrar falha-de-negocio --onde src/X.cs:42 --gravidade alta --motivo "…"

A varredura só lê: nada é gravado no repositório lido e nada sai da máquina. O relatório fica na pasta pessoal do harness, com
acesso só do dono. A rede é usada para baixar arquivo público (--atualizar, uma vez por mês, e a lista de falhas exploradas, que
baixa sozinha a cada algumas horas de uso) e na conferência de um pacote novo, que pergunta ao registro público (nuget.org, npm,
PyPI) pelo nome dele. `HARNESS_SEM_REGISTRO=1` desliga o que vai à rede sozinho: a lista e essa pergunta.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

import base_seguranca as base
import exploradas
import pacote_novo
import relatorio_seguranca as relatorio
import varredura
from fragilidades import CANDIDATO, GRAVIDADES, PROVADO, REGRAS, ROTULO, Achado, dar_chaves, ordem, redigir
from varredura import Repositorio, Resultado

PASTA_DO_SCRIPT = Path(__file__).resolve().parent


# ---------------------------------------------------------------- arquivos da máquina
_guardar, _ler_json = base.guardar, base.ler_json


def _arquivo_de_decisoes() -> Path:
    return base.pasta_base() / "decisoes.json"


def _arquivo_de_lidos() -> Path:
    return base.pasta_base() / "lidos.json"


def _ultima(identidade: str) -> Path:
    return base.pasta_base() / "ultimas" / f"{hashlib.sha256(identidade.encode()).hexdigest()[:16]}.json"


def _comparar(v: relatorio.Varredura) -> None:
    """Novos e corrigidos contra a última varredura do mesmo repositório, e guarda esta como a última."""
    for r in v.resultados:
        antes, agora = _ler_json(_ultima(r.identidade)), {a.chave: {"regra": a.regra, "arquivo": a.arquivo, "linha": a.linha, "gravidade": a.gravidade, "certeza": a.certeza} for a in r.achados}
        if antes.get("achados") and not r.erro:
            v.comparada[r.identidade] = "/".join(reversed(antes["quando"][:10].split("-")))
            v.novos[r.identidade] = set(agora) - set(antes["achados"])
            # o que veio do histórico do git só conta como corrigido quando o histórico foi lido de novo
            v.corrigidos[r.identidade] = [x for chave, x in antes["achados"].items() if chave not in agora and not (antes.get("historico") and not v.historico)]
        if not r.erro:
            _guardar(_ultima(r.identidade), json.dumps({"identidade": r.identidade, "nome": r.nome, "quando": f"{v.quando:%Y-%m-%d %H:%M}", "historico": v.historico, "achados": agora}, ensure_ascii=False))


# ---------------------------------------------------------------- aviso na tela
_BALAO = ("Add-Type -AssemblyName System.Windows.Forms, System.Drawing; $n = New-Object System.Windows.Forms.NotifyIcon; $n.Icon = [System.Drawing.SystemIcons]::Warning; $n.Visible = $true; "
          "$n.ShowBalloonTip(10000, $env:HARNESS_TITULO, $env:HARNESS_TEXTO, [System.Windows.Forms.ToolTipIcon]::Warning); Start-Sleep -Seconds 11; $n.Dispose()")


def notificar(titulo: str, texto: str) -> bool:
    """Aviso do sistema operacional, sem esperar por ele. Leva o nome do repositório e o tipo da falha, nunca o trecho."""
    ambiente = {**os.environ, "HARNESS_TITULO": titulo[:60], "HARNESS_TEXTO": texto[:200]}
    if os.name == "nt":
        comando, extra = ["powershell", "-NoProfile", "-NonInteractive", "-Command", _BALAO], {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    elif sys.platform == "darwin":
        comando, extra = ["osascript", "-e", 'display notification (system attribute "HARNESS_TEXTO") with title (system attribute "HARNESS_TITULO")'], {"start_new_session": True}
    else:
        comando, extra = ["notify-send", "--urgency=critical", titulo[:60], texto[:200]], {"start_new_session": True}
    try:
        subprocess.Popen(comando, env=ambiente, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **extra)
        return True
    except (OSError, ValueError):  # sem o programa de aviso, ou texto que o sistema não codifica: a varredura não pode parar por isso
        return False


# ---------------------------------------------------------------- varrer
def _um(repo: Repositorio, com_base: bool, prazo: float, arquivos: list[str] | None = None) -> Resultado:
    """Roda no processo filho: cada um abre a própria conexão com a base."""
    if not com_base:
        return varredura.varrer(repo, None, prazo, arquivos=arquivos)
    with closing(base.abrir()) as con:
        return varredura.varrer(repo, con, prazo, arquivos=arquivos)


def _varrer_todos(repos: list[Repositorio], com_base: bool, prazo: float, paralelos: int):
    if len(repos) == 1 or paralelos == 1:
        yield from (_um(r, com_base, prazo) for r in repos)
        return
    with ProcessPoolExecutor(max_workers=min(paralelos, len(repos))) as filhos:
        tarefas = {filhos.submit(_um, r, com_base, prazo): r for r in repos}
        for tarefa in as_completed(tarefas):
            repo = tarefas[tarefa]
            try:
                yield tarefa.result()
            except Exception as erro:  # processo morto por falta de memória, por exemplo: os outros continuam
                yield Resultado(repo.nome, str(repo.raiz), repo.remoto, erro=f"{erro.__class__.__name__}: {erro}")


def _base_disponivel() -> tuple[bool, str, list[str]]:
    """(dá para usar?, frase do relatório, lacunas)."""
    estado = base.ler_estado()
    if not base.arquivo_base().is_file():
        return False, "Base de CVEs nunca baixada nesta máquina: os pacotes não foram conferidos.", [f"nunca foi baixada; rode `{base.COMANDO_ATUALIZAR}` e varra de novo"]
    data = "/".join(reversed(str(estado.get("atualizado_em") or "")[:10].split("-")))
    faltam = [f"{nome} não foi baixada ({info.get('erro')})" for nome, info in sorted((estado.get("fontes") or {}).items()) if not info.get("itens")]
    vencida = " e está vencida" if base.vencida(estado) else ""
    lista = _ler_json(base.arquivo_exploradas())
    em_dia = base.ha_menos_de(lista.get("em"), timedelta(days=2), datetime.now())
    if vencida:
        faltam.append(f"está vencida desde o dia 1; rode `{base.COMANDO_ATUALIZAR}`")
    elif data and (dias := (date.today() - date.fromisoformat(str(estado["atualizado_em"])[:10])).days) > 7:
        faltam.append(f"é de {dias} dias atrás: falha publicada depois disso {'só aparece se já estiver sendo explorada' if em_dia else 'não aparece'}; rode `{base.COMANDO_ATUALIZAR}` e varra de novo")
    if lista.get("erro"):
        faltam.append(f"a lista de falhas exploradas não baixou agora ({lista['erro']}): vale a que já havia")
    return True, f"Base de fragilidades de {data or 'data desconhecida'}{vencida}." + (f" Falhas exploradas conferidas em {'/'.join(reversed(lista['em'][:10].split('-')))}." if em_dia else ""), faltam


def _mostrar(r: Resultado, feitos: int, total: int, v: relatorio.Varredura) -> None:
    achados = v.abertos(r)
    print(f"[{feitos}/{total}] {r.nome}: {r.arquivos} arquivos em {max(1, r.segundos):.0f} s · provados: {relatorio.placar([a for a in achados if a.certeza == PROVADO])} · "
          f"portas sem login: {len(relatorio.portas_abertas(r))} de {len(r.portas)}" + (f" · parte não lida: {r.erro}" if r.erro else ""), flush=True)
    so_este = relatorio.Varredura(v.pasta, v.quando, [r], decisoes=v.decisoes)
    grupos = [g for _, g in relatorio.para_hoje(so_este)]
    for grupo in grupos[:8]:
        a = grupo[0]
        print(f"    CRÍTICA: {REGRAS[a.regra].titulo} · {relatorio.onde(a, '')}" + (f" (e mais {len(grupo) - 1})" if len(grupo) > 1 else "") + (f" · {' → '.join(a.caminho)}" if a.caminho else ""), flush=True)
    if len(grupos) > 8:
        print(f"    … e mais {len(grupos) - 8} no relatório", flush=True)
    if grupos:
        titulos = list(dict.fromkeys(REGRAS[g[0].regra].titulo for g in grupos))
        notificar(f"Falha crítica em {r.nome}", f"{titulos[0]}" + (f" e mais {len(titulos) - 1} tipo(s)" if len(titulos) > 1 else "") + ". A varredura continua.")


def varrer(opcoes: argparse.Namespace) -> int:
    if opcoes.pasta:
        pasta = Path(opcoes.pasta).expanduser().resolve()
        repos, fora = varredura.repositorios(pasta, opcoes.profundidade)
        if not repos:
            print(f"Nenhum repositório raiz em {pasta} (procurei até {opcoes.profundidade} níveis; worktree e o próprio harness não contam).")
            return 1
    else:
        pasta = _raiz_deste()
        repos, fora = [varredura.repositorio(pasta)], []
    base.atualizar_exploradas()
    com_base, frase, lacunas = _base_disponivel()
    prazo = 0 if opcoes.sem_historico else opcoes.historico_segundos
    v, lidos = relatorio.Varredura(str(pasta), datetime.now(), [], fora, frase, lacunas, decisoes=_ler_json(_arquivo_de_decisoes()), historico=bool(prazo)), _ler_json(_arquivo_de_lidos())
    print(f"{len(repos)} repositório(s) em {pasta}. {frase}", flush=True)
    for feitos, r in enumerate(_varrer_todos(repos, com_base, prazo, opcoes.paralelos), 1):
        _juntar_conclusoes(r, v.decisoes.get(r.identidade, {}), lidos.get(r.identidade, {}))
        v.resultados.append(r)
        _mostrar(r, feitos, len(repos), v)
    v.resultados.sort(key=lambda r: r.nome.lower())
    _comparar(v)
    exploradas.relatar(v.resultados, v.quando)
    destino = Path(opcoes.saida).expanduser().resolve() if opcoes.saida else base.pasta_base() / "relatorios"
    nome = f"{v.quando:%Y-%m-%d-%H%M}-{re.sub(r'[^A-Za-z0-9._-]+', '-', pasta.name) or 'raiz'}"
    texto = relatorio.escrever(v)
    escrito = _guardar(destino / f"{nome}.md", texto)
    _guardar(destino / f"{nome}.json", json.dumps(relatorio.anexo(v), ensure_ascii=False, indent=1))
    if not opcoes.pasta and (pasta / ".harness").is_dir():
        _guardar_no_harness(pasta, texto)
    print(f"\nRelatório: {escrito}\nAnexo com tudo: {escrito.with_suffix('.json')}")
    print(f"Para resolver hoje: {len(relatorio.para_hoje(v))}. Caminhos de ataque: {len(relatorio.cadeias(v))}. O que não foi lido está na seção 7.")
    return 0


def _guardar_no_harness(raiz: Path, texto: str) -> None:
    """Cópia ao lado do agente. `.harness/` não entra no git (o instalador cuida do exclude)."""
    copia = raiz / ".harness" / "seguranca.md"
    copia.write_text(texto, encoding="utf-8")
    if os.name == "posix":
        os.chmod(copia, 0o600)


def _raiz_deste() -> Path:
    if PASTA_DO_SCRIPT.name == ".harness":
        return PASTA_DO_SCRIPT.parent
    atual = Path.cwd().resolve()
    return next((p for p in (atual, *atual.parents) if (p / ".git").exists()), atual)


# ---------------------------------------------------------------- a mudança em curso (validador)
@dataclass
class Conferencia:
    novos: list[Achado] = field(default_factory=list)        # provados que o HEAD não tinha, ou que a mudança agravou: reprovam
    herdados: list[Achado] = field(default_factory=list)     # provados altos ou críticos que já estavam no arquivo tocado
    a_confirmar: list[Achado] = field(default_factory=list)  # candidatos novos: alguém responde o que o código não mostra
    menores: list[Achado] = field(default_factory=list)      # novos de gravidade baixa ou pacote que veio de carona
    notas: list[str] = field(default_factory=list)


def _achados_do_head(raiz: Path, com_base: bool) -> dict[str, list]:
    """{chave: [gravidade, certeza]} do que o último commit já tinha, guardado por commit: a segunda conferência do mesmo
    trabalho não relê."""
    commit = (varredura._git(raiz, "rev-parse", "HEAD") or "").strip()
    if not commit:
        return {}
    repo = varredura.repositorio(raiz)
    regras = max(p.stat().st_mtime_ns for p in PASTA_DO_SCRIPT.glob("*.py"))  # regra nova num harness novo pede leitura nova do mesmo commit
    marca = f"{repo.remoto or raiz}|{commit}|{com_base}|{base.marca_da_base()}|{PASTA_DO_SCRIPT}|{regras}"  # falha que a lista trouxe hoje já estava no commit
    guardado = base.pasta_base() / "commits" / f"{hashlib.sha256(marca.encode()).hexdigest()[:20]}.json"
    if (dados := _ler_json(guardado)).get("achados") is not None:
        return dados["achados"]
    with tempfile.TemporaryDirectory(prefix="harness-seguranca-") as pasta:
        arquivos = varredura.fotografia(raiz, Path(pasta))
        antes = _um(Repositorio(Path(pasta), repo.nome, repo.remoto), com_base, 0, arquivos or [])
    achados = {f"{a.regra}|{a.trecho}" if a.regra in relatorio.DEPENDENCIAS else a.chave: [a.gravidade, a.certeza] for a in antes.achados}
    for velho in sorted(guardado.parent.glob("*.json"), key=lambda p: p.stat().st_mtime)[:-20] if guardado.parent.is_dir() else ():
        velho.unlink(missing_ok=True)
    _guardar(guardado, json.dumps({"achados": achados}))
    return achados


def _pacotes_da_mudanca(raiz: Path, tocados: set[str]) -> list[Achado]:
    """Pacote que a mudança trouxe e o registro público desabona. O que a base já acusa sai pela comparação com o último commit."""
    return dar_chaves([Achado("pacote-suspeito", arquivo, linha, f"{p.eco}/{p.nome}@{p.versao}", f"{p}.", PROVADO if p.nivel == pacote_novo.RECUSA else CANDIDATO, REGRAS["pacote-suspeito"].gravidade)
                       for p, arquivo, linha in pacote_novo.da_mudanca(raiz, tocados)])


def conferir_mudanca(raiz: Path, tocados: set[str]) -> Conferencia:
    """Compara a árvore de trabalho com o último commit. O repositório inteiro é lido nas duas, porque a falha nasce da
    combinação: o trecho perigoso já existia e a porta nova é que o abriu."""
    com_base, frase, _ = _base_disponivel()
    # sem a senha do endereço do remoto: ela é da configuração desta máquina, não da mudança, e quem a acusa é a varredura
    agora, c = _um(replace(varredura.repositorio(raiz), credencial=""), com_base, 0), Conferencia()
    if agora.erro:
        c.notas.append(f"segurança: uma parte da leitura não terminou ({agora.erro})")
    if nao_lidos := [x for x in dict.fromkeys(agora.falhou_ler) if x.split(" (")[0] in tocados]:
        c.notas.append(f"segurança: {len(nao_lidos)} arquivo(s) tocado(s) que o leitor não entendeu, e que ninguém conferiu: {'; '.join(nao_lidos[:3])}")
    antes = _achados_do_head(raiz, com_base)
    todas, lidos = _ler_json(_arquivo_de_decisoes()), _ler_json(_arquivo_de_lidos()).get(agora.identidade, {})
    decisoes = todas.get(agora.identidade, {})
    _juntar_conclusoes(agora, decisoes, lidos)
    resolvidas = relatorio.Varredura(str(raiz), datetime.now(), [agora], decisoes=todas)
    for a in resolvidas.abertos(agora):
        pacote = a.regra in relatorio.DEPENDENCIAS
        era = antes.get(f"{a.regra}|{a.trecho}" if pacote else a.chave)
        if a.chave in lidos or (era and a.chave in decisoes):
            era = [a.gravidade, a.certeza]  # o que mudou foi a leitura, não o código
        piorou = bool(era) and not pacote and (GRAVIDADES.index(a.gravidade) < GRAVIDADES.index(era[0]) or (a.certeza == PROVADO and era[1] != PROVADO))
        if piorou:
            a.detalhe += " O trecho é antigo, mas esta mudança o expôs."
        if not era or piorou:
            de_carona = pacote and "Chega por" in a.detalhe
            (c.menores if a.gravidade == "baixa" or de_carona else c.novos if a.certeza == PROVADO else c.a_confirmar).append(a)
        elif a.arquivo in tocados and not pacote and a.certeza == PROVADO and a.gravidade in ("critica", "alta"):
            c.herdados.append(a)
    for a in _pacotes_da_mudanca(raiz, tocados):
        if a.chave not in decisoes:
            (c.novos if a.certeza == PROVADO else c.a_confirmar).append(a)
    c.notas.append(f"segurança: {agora.arquivos} arquivos lidos, {len(c.novos)} falha(s) nova(s), {len(c.herdados)} antiga(s) em arquivo tocado, {len(c.a_confirmar)} a confirmar. {frase}")
    return c


# ---------------------------------------------------------------- outras ações
def aviso_do_dia(raiz: Path) -> str:
    """Falha que entrou em ataque no meio do mês e atinge algum repositório desta máquina; vazio quando não há o que contar."""
    return exploradas.aviso(raiz, notificar)


def atualizar(opcoes: argparse.Namespace) -> int:
    resultado = base.atualizar(origem=Path(opcoes.origem).resolve() if opcoes.origem else None, avisar=lambda texto: print(texto, flush=True))
    if not resultado:
        print(f"Nada para carregar em {opcoes.origem}: cada fonte fica numa pasta com o nome dela, como osv-NuGet/all.zip e kev/kev.json.")
        return 1
    falhas = {nome for nome, info in resultado.items() if info.get("situacao") != "ok"}
    print("\n".join(base.resumo_do_estado()))
    if base.vencida(base.ler_estado()):
        fontes = base.ler_estado().get("fontes") or {}
        faltam = [f for f in base.fontes() if f.nome in base.essenciais() and (fontes.get(f.nome) or {}).get("situacao") != "ok"]
        print("\nIncompleta: falta o essencial. O que já havia na base foi mantido e o pedido continua. Se a rede bloqueia o endereço, baixe noutra máquina, ponha cada arquivo no lugar abaixo e rode "
              f"`{base.COMANDO_ATUALIZAR} --origem <pasta>`:\n" + "\n".join(f"  <pasta>/{f.nome}/{arquivo}  ←  {url}" for f in faltam for arquivo, url in f.urls.items()))
        return 1
    print("\nBase em dia até o fim do mês." + (f" Sem estas fontes, que são complementares: {', '.join(sorted(falhas))}." if falhas else ""))
    return 0


def decidir(opcoes: argparse.Namespace) -> int:
    """Registra a conclusão sobre achados da última varredura. Descartar e confirmar vêm da leitura do código e só valem para
    candidato; aceitar uma falha é decisão de uma pessoa. A chave sai do texto do trecho: mudou o código, a pergunta volta.
    Descartar também desfaz o que a própria leitura afirmou, ao confirmar ou ao registrar."""
    tipo, chaves = next((t, c) for t, c in (("aceito", opcoes.aceitar), ("descartado", opcoes.descartar), ("confirmado", opcoes.confirmar)) if c)
    motivo, quem = (opcoes.motivo or "").strip(), (opcoes.quem or "").strip()
    if tipo == "aceito" and not quem:
        print("Aceitar uma falha é decisão de uma pessoa: diga --quem (o relatório mostra o nome).")
        return 2
    if len(motivo) < 15:
        print("Diga em --motivo o que prova a conclusão, com arquivo e linha quando for o caso (o relatório mostra).")
        return 2
    if opcoes.ate and not re.fullmatch(r"\d{4}-\d\d-\d\d", opcoes.ate):
        print("--ate é uma data no formato AAAA-MM-DD.")
        return 2
    pasta = base.pasta_base() / "ultimas"
    vistos = {chave: (ultima, a) for arquivo in (pasta.glob("*.json") if pasta.is_dir() else ()) if (ultima := _ler_json(arquivo)).get("identidade") for chave, a in ultima.get("achados", {}).items()}
    decisoes, lidos, erros = _ler_json(_arquivo_de_decisoes()), _ler_json(_arquivo_de_lidos()), 0
    for chave in dict.fromkeys(chaves):
        if chave not in vistos:
            print(f"{chave}: não está nas últimas varreduras desta máquina.")
            erros += 1
            continue
        repo, a = vistos[chave]
        titulo, onde = REGRAS[a["regra"]].titulo, f"{a['arquivo']}:{a['linha']}"
        if tipo == "descartado" and lidos.get(repo["identidade"], {}).pop(chave, None):
            _guardar(_arquivo_de_lidos(), json.dumps(lidos, ensure_ascii=False, indent=1))
            print(f"{chave}: registro por leitura retirado · {titulo} em {repo['nome']} · {onde}.")
            continue
        if tipo == "descartado" and a["certeza"] == PROVADO and decisoes.get(repo["identidade"], {}).get(chave, {}).get("tipo") != "confirmado":
            print(f"{chave}: {titulo} em {onde} está provado no código. Conserte, ou uma pessoa o aceita com --aceitar e --quem.")
            erros += 1
            continue
        decisoes.setdefault(repo["identidade"], {})[chave] = {"tipo": tipo, "quem": quem, "motivo": motivo, "ate": opcoes.ate or "", "em": f"{date.today():%Y-%m-%d}", "regra": a["regra"], "onde": onde,
                                                             **({"gravidade": opcoes.gravidade} if tipo == "confirmado" and opcoes.gravidade else {})}
        print(f"{chave}: {tipo} · {titulo} em {repo['nome']} · {onde}.")
        if tipo == "confirmado" and (opcoes.gravidade or a["gravidade"]) == "critica":
            notificar(f"Falha crítica em {repo['nome']}", f"{titulo}. Confirmada por leitura.")
    _guardar(_arquivo_de_decisoes(), json.dumps(decisoes, ensure_ascii=False, indent=1))
    return 1 if erros else 0


def guardar_conclusoes(raiz: Path, conclusoes: dict[str, dict]) -> int:
    """O que um trabalho fechado concluiu sobre os candidatos vale também na varredura: {chave: {regra, onde, motivo}}."""
    todas = _ler_json(_arquivo_de_decisoes())
    do_repo = todas.setdefault(varredura.repositorio(raiz).identidade, {})
    novas = {chave: x for chave, x in conclusoes.items() if do_repo.get(chave, {}).get("motivo") != x["motivo"]}
    for chave, x in novas.items():
        do_repo[chave] = {"tipo": "descartado", "quem": "", "ate": "", "em": f"{date.today():%Y-%m-%d}", **x}
    if novas:
        _guardar(_arquivo_de_decisoes(), json.dumps(todas, ensure_ascii=False, indent=1))
    return len(novas)


def _marca_da_linha(texto: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", "", texto).encode()).hexdigest()[:16]


def registrar(opcoes: argparse.Namespace) -> int:
    """Falha que só a leitura mostra: regra de negócio, permissão, sequência de chamadas. Fica presa ao texto da linha e sai do
    relatório quando ela mudar."""
    caminho, _, linha = (opcoes.onde or "").rpartition(":")
    if opcoes.registrar not in REGRAS or not caminho or not linha.isdigit() or not opcoes.gravidade or len((opcoes.motivo or "").strip()) < 15:
        print("Use --registrar <regra> --onde <arquivo>:<linha> --gravidade critica|alta|media|baixa --motivo \"<como se explora e o que prova>\".\n"
              f"Regras: {', '.join(sorted(REGRAS))}.")
        return 2
    arquivo = Path(caminho) if Path(caminho).is_absolute() else _raiz_deste() / caminho
    raiz = next((p for p in arquivo.resolve().parents if (p / ".git").exists()), None)
    linhas = arquivo.read_text(encoding="utf-8", errors="replace").splitlines() if arquivo.is_file() else []
    if raiz is None or not 0 < int(linha) <= len(linhas) or not linhas[int(linha) - 1].strip():
        print(f"{opcoes.onde}: não é uma linha com código de um arquivo que esteja num repositório git.")
        return 2
    texto, relativo = linhas[int(linha) - 1], arquivo.resolve().relative_to(raiz).as_posix()
    repo = varredura.repositorio(raiz)
    identidade, chave = repo.identidade, hashlib.sha256(f"lido|{opcoes.registrar}|{relativo}|{_marca_da_linha(texto)}".encode()).hexdigest()[:10]
    lidos = _ler_json(_arquivo_de_lidos())
    lidos.setdefault(identidade, {})[chave] = {"regra": opcoes.registrar, "arquivo": relativo, "linha": _marca_da_linha(texto), "gravidade": opcoes.gravidade, "motivo": opcoes.motivo.strip(),
                                               "quem": (opcoes.quem or "").strip(), "em": f"{date.today():%Y-%m-%d}"}
    _guardar(_arquivo_de_lidos(), json.dumps(lidos, ensure_ascii=False, indent=1))
    print(f"{chave}: registrado · {REGRAS[opcoes.registrar].titulo} em {repo.nome} · {relativo}:{linha}. Entra na próxima varredura.")
    if opcoes.gravidade == "critica":
        notificar(f"Falha crítica em {repo.nome}", f"{REGRAS[opcoes.registrar].titulo}. Achada por leitura.")
    return 0


def _juntar_conclusoes(r: Resultado, decisoes: dict, lidos: dict) -> None:
    """Candidato confirmado por leitura vira provado, e a falha registrada entra enquanto a linha dela existir."""
    dia = lambda x: "/".join(reversed(x["em"].split("-")))
    for a in r.achados:
        d = decisoes.get(a.chave)
        if d and d["tipo"] == "confirmado":
            a.certeza, a.gravidade = PROVADO, d.get("gravidade") or a.gravidade
            a.detalhe = redigir(f"{a.detalhe} Confirmado por leitura em {dia(d)}: {d['motivo']}".strip())
    for chave, x in lidos.items():
        arquivo = Path(r.raiz) / x["arquivo"]
        linhas = arquivo.read_text(encoding="utf-8", errors="replace").splitlines() if arquivo.is_file() else []
        if onde := next((n for n, texto in enumerate(linhas, 1) if _marca_da_linha(texto) == x["linha"]), 0):
            r.achados.append(Achado(x["regra"], x["arquivo"], onde, linhas[onde - 1], f"Achado por leitura em {dia(x)}: {x['motivo']}", PROVADO, x["gravidade"], chave=chave))
    r.achados.sort(key=ordem)


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


def _uma_regra(nome: str) -> str:
    r = REGRAS[nome]
    return "\n".join([f"{r.titulo} · {nome} · {ROTULO[r.gravidade]} · {r.cwe} · {r.owasp}", f"Ataque: {r.ataque}", f"Conserto: {r.conserto}"] +
                     ([f"Exemplo pronto: harness_exemplo {r.exemplo} (seção de exemplos-padrao.md)"] if r.exemplo else []) + ([f"Guia completo, na base: folha {r.folha}"] if r.folha else []))


def _por_tema(assunto: str) -> list[str]:
    """Regras que falam do tema, as que mais falam primeiro: título e id pesam mais que a explicação."""
    palavras = [r"(?<![a-z0-9])" + re.escape(p[:max(4, len(p) - 2)]) for p in re.findall(r"[a-z0-9-]{3,}", _sem_acento(assunto))]
    notas = {nome: sum(4 * len(re.findall(p, _sem_acento(f"{nome} {r.titulo} {r.exemplo}"))) + len(re.findall(p, _sem_acento(f"{r.ataque} {r.conserto}"))) for p in palavras) for nome, r in REGRAS.items()}
    return [nome for nome, nota in sorted(notas.items(), key=lambda x: -x[1]) if nota][:6]


RE_PACOTE = re.compile(r"(?i)(nuget|npm|pypi)[/:](@?[^@\s]+)(?:@([^\s@]+))?")


def conferir_pacotes(pedidos: list[str], raiz: Path) -> tuple[int, str]:
    """(0 pode instalar, 1 não instale, 3 uma pessoa decide; o parecer de cada um)."""
    lidos = [RE_PACOTE.fullmatch(p.strip()) for p in pedidos]
    if not all(lidos):
        return 2, "Escreva o ecossistema e o nome, com ou sem versão: npm/zod, NuGet/CsvHelper@33.1.0, PyPI/httpx."
    nomes = {e.lower(): e for e in pacote_novo.REGISTROS}
    pareceres = pacote_novo.conferir_todos([(nomes[m.group(1).lower()], m.group(2), m.group(3) or "") for m in lidos], raiz, "nada")
    titulo = {pacote_novo.BOM: "PODE INSTALAR", pacote_novo.DUVIDA: "UMA PESSOA DECIDE", pacote_novo.RECUSA: "NÃO INSTALE"}
    niveis = {p.nivel for p in pareceres}
    return (1 if pacote_novo.RECUSA in niveis else 3 if pacote_novo.DUVIDA in niveis else 0,
            "\n".join(f"{titulo[p.nivel]} · {p}" + (f" ({p.fatos})" if p.fatos else "") for p in pareceres))


def explicar(assunto: str) -> tuple[int, str]:
    """Uma regra da varredura, um CWE, uma folha da OWASP ou um tema, pela base local; `ecossistema/pacote`, também pelo registro público."""
    assunto = assunto.strip()
    if assunto in REGRAS:
        return 0, _uma_regra(assunto)
    if (pacote := RE_PACOTE.fullmatch(assunto)) and not pacote.group(3):
        return 0, conferir_pacotes([assunto], _raiz_deste())[1]
    de_base = re.fullmatch(r"(?i)(?:cwe-?)?\d+|folha\s+\S.*|\S+@[^\s@]+", assunto)
    if not de_base:
        nomes = _por_tema(assunto)
        return (0, "\n\n".join(_uma_regra(n) for n in nomes)) if nomes else (2, "Diga um tema (upload, webhook, login), uma regra (template-de-entrada), um CWE (CWE-918), um pacote com versão "
                                                                                "(NuGet/Newtonsoft.Json@12.0.1) ou uma folha da OWASP (folha File_Upload).")
    if not base.arquivo_base().is_file():
        return 1, f"A base nunca foi baixada nesta máquina: rode `{base.COMANDO_ATUALIZAR}`."
    with closing(base.abrir()) as con:
        if assunto.lower().startswith("folha"):
            nome = re.sub(r"\W+", "_", assunto[5:].strip()).removesuffix("_Cheat_Sheet")
            achada = con.execute("SELECT titulo, texto FROM folha WHERE nome LIKE ? ORDER BY length(nome) LIMIT 1", (f"%{nome}%",)).fetchone()
            return (0, f"{achada[0]} (OWASP Cheat Sheet Series)\n\n{achada[1]}") if achada else (1, f"Nenhuma folha da OWASP com `{nome}` na base.")
        if numero := re.fullmatch(r"(?i)(?:cwe-?)?(\d+)", assunto):
            cwe = base.descrever_cwe(con, int(numero.group(1)))
            daqui = [f"- {r.titulo} (`{nome}`)" for nome, r in REGRAS.items() if r.cwe == f"CWE-{numero.group(1)}"]
            texto = [f"CWE-{numero.group(1)}" + (f": {cwe['nome']}\n{cwe['descricao']}" if cwe else ": sem descrição na base (número que não existe, ou a fonte do MITRE não foi baixada).")]
            if cwe and cwe["top25"]:
                texto.append(f"Entre as 25 mais perigosas do MITRE: posição {cwe['top25']}.")
            if cwe and cwe["mitigacoes"]:
                texto.append("Como evitar, segundo o MITRE:\n" + "\n".join(f"- {m}" for m in cwe["mitigacoes"].splitlines()))
            if categorias := base.categorias_do_cwe(con, int(numero.group(1))):
                texto.append("OWASP: " + ", ".join(categorias))
            return 0, "\n".join(texto + (["Regras do harness:", *daqui] if daqui else []))
        if pacote := re.fullmatch(r"(?i)(?:(nuget|npm|pypi|github actions)[/:])?(@?[^@\s]+)@([^\s@]+)", assunto):
            ecos = [e for e in base.ECOSSISTEMAS_PADRAO if e.lower() == (pacote.group(1) or "").lower()] or list(base.ECOSSISTEMAS_PADRAO)
            linhas = []
            for eco in ecos:
                falhas = base.vulnerabilidades(con, eco, pacote.group(2), pacote.group(3))
                linhas += [f"{eco} · {pacote.group(2)} {pacote.group(3)}: {len(falhas)} falha(s). Corrige em: {base.maior_correcao(eco, falhas) or 'sem versão que corrija todas'}"] if falhas else []
                linhas += [f"- {f['cve'] or f['id']} · {ROTULO.get(f['severidade'], f['severidade'] or 'sem nota')}{' · explorada em ataques reais' if f['kev'] else ''} · {f['resumo'][:160]}" for f in falhas[:15]]
            if RE_PACOTE.fullmatch(assunto):
                linhas.insert(0, conferir_pacotes([assunto], _raiz_deste())[1])
            return 0, "\n".join(linhas) or f"Nenhuma falha conhecida de {pacote.group(2)} {pacote.group(3)} na base de {base.ler_estado().get('atualizado_em', 'data desconhecida')}."
    return 2, f"Não entendi `{assunto}`: pacote se escreve com o ecossistema, como NuGet/Newtonsoft.Json@12.0.1."


def main(argumentos: list[str] | None = None) -> int:
    for fluxo in (sys.stdout, sys.stderr):
        if hasattr(fluxo, "reconfigure"):
            fluxo.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Varre repositórios atrás de falha de segurança e mantém a base de CVEs em dia.")
    acao = p.add_mutually_exclusive_group()
    acao.add_argument("--pasta", help="varre todo repositório raiz desta pasta, em vez deste repositório")
    acao.add_argument("--atualizar", action="store_true", help="baixa as listas públicas de CVEs e fragilidades")
    acao.add_argument("--estado", action="store_true", help="data da base e o que falta nela")
    acao.add_argument("--exploradas", action="store_true", help="confere agora a lista da CISA e diz o que dela atinge os repositórios desta máquina")
    acao.add_argument("--adiar", action="store_true", help="deixa o pedido de atualização para amanhã (exige --quem)")
    acao.add_argument("--explicar", metavar="ASSUNTO", help="tema, regra, CWE, pacote@versão ou folha da OWASP")
    acao.add_argument("--pacote", metavar="ECOSSISTEMA/NOME", nargs="+", help="confere no registro público e na base, antes de instalar: npm/zod, NuGet/CsvHelper@33.1.0")
    acao.add_argument("--confirmar", metavar="CHAVE", nargs="+", help="candidato que a leitura do código mostrou ser falha, com --motivo")
    acao.add_argument("--descartar", metavar="CHAVE", nargs="+", help="candidato que a leitura do código mostrou não ser falha, com --motivo")
    acao.add_argument("--aceitar", metavar="CHAVE", nargs="+", help="falha que uma pessoa decidiu manter, com --quem e --motivo")
    acao.add_argument("--registrar", metavar="REGRA", help="falha achada por leitura, com --onde, --gravidade e --motivo")
    p.add_argument("--quem"), p.add_argument("--motivo"), p.add_argument("--ate", help="validade do aceite, AAAA-MM-DD")
    p.add_argument("--onde", metavar="ARQUIVO:LINHA", help="com --registrar: onde está a falha")
    p.add_argument("--gravidade", choices=GRAVIDADES, help="com --registrar ou --confirmar")
    p.add_argument("--origem", help="com --atualizar: lê os arquivos desta pasta em vez de baixar")
    p.add_argument("--breve", action="store_true", help="com --exploradas: só fala se houver o que contar, e não baixa de novo o que acabou de baixar (abertura da sessão)")
    p.add_argument("--saida", help="pasta do relatório (padrão: a pasta pessoal do harness)")
    p.add_argument("--profundidade", type=int, default=4, help="níveis abaixo da pasta onde procurar repositório")
    p.add_argument("--paralelos", type=int, default=max(1, min(3, (os.cpu_count() or 2) - 1)))
    p.add_argument("--sem-historico", action="store_true", help="não procura credencial no histórico do git")
    p.add_argument("--historico-segundos", type=float, default=60, help="tempo máximo no histórico de cada repositório")
    opcoes = p.parse_args(argumentos)
    if opcoes.atualizar:
        return atualizar(opcoes)
    if opcoes.estado:
        print("\n".join(base.resumo_do_estado()))
        return 0
    if opcoes.exploradas:
        if texto := exploradas.aviso(_raiz_deste(), notificar, breve=opcoes.breve):
            print(texto)
        return 0
    if opcoes.adiar:
        try:
            base.adiar(opcoes.quem or "", opcoes.motivo or "")
        except ValueError as erro:
            print(erro)
            return 2
        print(f"Adiado para amanhã por {opcoes.quem}.")
        return 0
    if opcoes.explicar:
        codigo, texto = explicar(opcoes.explicar)
        print(texto)
        return codigo
    if opcoes.pacote:
        codigo, texto = conferir_pacotes(opcoes.pacote, _raiz_deste())
        print(texto)
        return codigo
    if opcoes.registrar:
        return registrar(opcoes)
    return decidir(opcoes) if opcoes.aceitar or opcoes.descartar or opcoes.confirmar else varrer(opcoes)


if __name__ == "__main__":
    sys.exit(main())
