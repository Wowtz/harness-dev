#!/usr/bin/env python3
"""Falha explorada não espera o mês virar.

A base de CVEs é mensal, e a falha que entra em ataque no dia 9 só apareceria no mês seguinte. Por isso a primeira sessão do
dia baixa sozinha a lista da CISA do que está sendo usado em ataque (`base_seguranca.atualizar_exploradas`) e cruza com o que
cada repositório desta máquina usa: pacote e versão, .NET Framework no IIS e runtime do .NET. O que o último relatório do
repositório ainda não trazia vira aviso na abertura da sessão, no preflight e no validador.

O que cada repositório usa fica numa ficha, na pasta pessoal do harness. A varredura grava a de todos; abrir a sessão refaz a
do repositório aberto e a de todo o que tiver aviso. Nada disso sai da máquina. O aviso acaba quando o pacote é corrigido ou
quando a varredura põe a falha no relatório, que é onde alguém conserta, aceita ou descarta.
"""
from __future__ import annotations

import hashlib
import json
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import base_seguranca as base
import dependencias_codigo
import varredura
from varredura import Repositorio, Resultado

TITULO = "FALHA EXPLORADA EM ATAQUES REAIS, fora do último relatório de segurança"
COMANDO = "python .harness/seguranca.py --exploradas"
FICHA_VALE, FICHA_COM_AVISO_VALE = timedelta(hours=12), timedelta(minutes=2)  # com aviso relê logo: o pacote pode ter sido trocado agora
PRAZO_DA_RELEITURA = 3        # segundos, somando os outros repositórios: o que não couber sai com a data da leitura
LISTA_VALE = timedelta(days=2)  # rede fora do ar por um dia não vira aviso; lista parada, vira


@dataclass
class Uso:
    repositorio: str
    lido: str      # data da ficha
    identidade: str
    o_que: str     # `next 14.1.0 em web/package-lock.json`
    conserto: str


@dataclass
class Novidade:
    falha: dict    # linha da lista da CISA: cve, nome, incluido, resgate
    usos: list[Uso] = field(default_factory=list)


# ---------------------------------------------------------------- a ficha de cada repositório
def _arquivo(identidade: str) -> Path:
    return base.pasta_base() / "fichas" / f"{hashlib.sha256(identidade.encode()).hexdigest()[:16]}.json"


def _gravar(repo: Repositorio, usa: dict, agora: datetime, relatadas: set[str] | None = None) -> dict:
    """`relatadas`: as exploradas que o relatório acabou de trazer; sem ela, valem as do último. Num worktree, a pasta que já
    estava anotada fica: ele some amanhã."""
    antes = base.ler_json(_arquivo(repo.identidade))
    raiz = antes["raiz"] if (repo.raiz / ".git").is_file() and antes.get("raiz") and Path(antes["raiz"]).is_dir() else str(repo.raiz)
    ficha = {"nome": repo.nome, "identidade": repo.identidade, "raiz": raiz, "em": agora.isoformat(timespec="seconds"),
             "relatadas": antes.get("relatadas", []) if relatadas is None else sorted(relatadas), **usa}
    base.guardar(_arquivo(repo.identidade), json.dumps(ficha, ensure_ascii=False))
    return ficha


def _todas() -> list[dict]:
    """As fichas dos repositórios que ainda estão no disco."""
    pasta = base.pasta_base() / "fichas"
    fichas = [base.ler_json(a) for a in sorted(pasta.glob("*.json"))] if pasta.is_dir() else []
    return [f for f in fichas if f.get("raiz") and Path(f["raiz"]).is_dir()]


def _lista(hoje: date) -> tuple[dict, dict[str, list[dict]]]:
    """(falhas por pacote, falhas por plataforma)."""
    with closing(base.abrir()) as con:
        return base.exploradas_por_pacote(con), {qual: base.exploradas_na_plataforma(con, qual, hoje) for qual in dependencias_codigo.PLATAFORMAS}


def _em_uso(ficha: dict, por_pacote: dict, por_plataforma: dict[str, list[dict]]) -> dict[str, tuple[dict, list[Uso]]]:
    """CVE → (falha, onde este repositório a usa)."""
    achadas: dict[str, tuple[dict, list[Uso]]] = {}
    uso = lambda o_que, conserto: Uso(ficha["nome"], ficha["em"][:10], ficha["identidade"], " ".join(o_que.split())[:160], conserto)  # vai para o contexto do agente: uma linha
    for eco, nome, versao, arquivo, dev, exata in ficha.get("pacotes", ()):
        correcoes: dict[str, tuple[dict, str]] = {}
        for falha in por_pacote.get((eco, base.nome_pacote(eco, nome)), ()):
            afetada, corrige = base.avaliar_afetado(eco, versao, falha["intervalos"], falha["versoes"])
            if afetada:  # o mesmo CVE pode vir em dois avisos, e só um dizer a versão que corrige
                correcoes[falha["cve"]] = (falha, corrige or correcoes.get(falha["cve"], ({}, ""))[1])
        for cve, (falha, corrige) in correcoes.items():
            conserto = (f"corrige em {corrige}" if corrige else "ainda sem versão que corrija") + (", só em desenvolvimento" if dev else "") + ("" if exata else ", versão mínima da faixa")
            achadas.setdefault(cve, (falha, []))[1].append(uso(f"{nome} {versao} em {arquivo}", conserto))
    for qual, falhas in por_plataforma.items():
        if nomes := ficha.get(qual):
            quais = f"{', '.join(nomes[:4])}{f' e mais {len(nomes) - 4}' if len(nomes) > 4 else ''}"
            for falha in falhas:
                achadas.setdefault(falha["cve"], (falha, []))[1].append(uso(f"{dependencias_codigo.PLATAFORMAS[qual][0]} em {quais}", "a correção é do servidor, não do código"))
    return achadas


def relatar(resultados: list[Resultado], agora: datetime) -> None:
    """A varredura pôs no relatório tudo o que a lista acusa hoje: a ficha de cada repositório anota, e o aviso se cala sobre isso."""
    lidos = [r for r in resultados if r.usa and not r.erro]
    if not lidos:
        return
    lista = _lista(agora.date())
    for r in lidos:
        em_uso = _em_uso({"nome": r.nome, "identidade": r.identidade, "em": agora.isoformat(), **r.usa}, *lista)
        _gravar(Repositorio(Path(r.raiz), r.nome, r.remoto), r.usa, agora, set(em_uso))


# ---------------------------------------------------------------- o que há de novo
def _novidades(raiz: Path, agora: datetime) -> tuple[list[Novidade], list[dict], str]:
    """(o que está na lista, em uso e fora do último relatório: primeiro o que atinge este repositório, depois a mais recente; as
    fichas cruzadas; a identidade deste repositório, vazia fora de um)."""
    lista, repo = _lista(agora.date()), None

    def fora_do_relatorio(ficha: dict) -> dict[str, tuple[dict, list[Uso]]]:
        return {cve: x for cve, x in _em_uso(ficha, *lista).items() if cve not in ficha.get("relatadas", ())}

    fichas = {f["identidade"]: f for f in _todas()}
    if (raiz / ".git").exists():
        repo = varredura.repositorio(raiz)
        esta = fichas.pop(repo.identidade, None)
        if esta is None or not base.ha_menos_de(esta["em"], FICHA_COM_AVISO_VALE if fora_do_relatorio(esta) else FICHA_VALE, agora):
            esta = _gravar(repo, varredura.o_que_usa(raiz), agora)
        fichas = {repo.identidade: esta, **fichas}
    ate = time.monotonic() + PRAZO_DA_RELEITURA
    for chave, ficha in sorted(fichas.items(), key=lambda x: x[1]["em"]):  # a mais antiga primeiro: em duas ou três sessões todas passam
        if time.monotonic() < ate and not base.ha_menos_de(ficha["em"], FICHA_COM_AVISO_VALE, agora) and fora_do_relatorio(ficha):
            pasta = Path(ficha["raiz"])
            fichas[chave] = _gravar(varredura.repositorio(pasta), varredura.o_que_usa(pasta), agora)
    novas: dict[str, Novidade] = {}
    for ficha in fichas.values():
        for cve, (falha, usos) in fora_do_relatorio(ficha).items():
            novas.setdefault(cve, Novidade(falha)).usos.extend(usos)
    identidade = repo.identidade if repo else ""
    ordem = lambda n: (any(u.identidade == identidade for u in n.usos), n.falha["incluido"], n.falha["cve"])
    return sorted(novas.values(), key=ordem, reverse=True), list(fichas.values()), identidade


def _na_tela(itens: list[Novidade], notificar) -> None:
    """Cada falha vira aviso do sistema uma vez por repositório: quem não está olhando a conversa também precisa saber."""
    estado = base.ler_json(base.arquivo_exploradas())
    ditas = set(estado.get("avisadas", ()))
    novas = [(n.falha["cve"], nomes) for n in itens if (nomes := list(dict.fromkeys(u.repositorio for u in n.usos if f"{n.falha['cve']}|{u.identidade}" not in ditas)))]
    if novas:
        cve, nomes = novas[0]
        notificar("Falha explorada em ataques reais", f"{cve} atinge {nomes[0]}{f' e mais {len(nomes) - 1}' if len(nomes) > 1 else ''}."
                  + (f" Há mais {len(novas) - 1} falha(s) assim." if len(novas) > 1 else "") + " Peça o detalhe ao agente.")
        ditas |= {f"{n.falha['cve']}|{u.identidade}" for n in itens for u in n.usos}
        base.guardar(base.arquivo_exploradas(), json.dumps(estado | {"avisadas": sorted(ditas)}, ensure_ascii=False))


# ---------------------------------------------------------------- o texto
def _dia(iso: str) -> str:
    return "/".join(reversed(iso[:10].split("-")))


def _linha(n: Novidade, esta: str, limite: int, hoje: str) -> str:
    def onde(usos: list[Uso], daqui: bool) -> str:
        ditos = [u.o_que if daqui else f"{u.repositorio}: {u.o_que}" for u in usos[:limite]]
        leitura = ["" if daqui or u.lido == hoje else f", lido em {_dia(u.lido)}" for u in usos]
        return "; ".join(f"{dito} ({u.conserto}{lido})" for dito, u, lido in zip(ditos, usos, leitura)) + (f"; e mais {len(usos) - limite}" if len(usos) > limite else "") + "."
    daqui, dos_outros = [u for u in n.usos if u.identidade == esta], [u for u in n.usos if u.identidade != esta]
    partes = [f"- {n.falha['cve']} · {n.falha['nome'][:110]} · na lista da CISA desde {_dia(n.falha['incluido'])}{', com uso em ransomware' if n.falha['resgate'] == 'Known' else ''}."]
    partes += [f"Neste repositório: {onde(daqui, True)}"] if daqui else []
    partes += [f"{'Também em' if daqui else 'Em'}: {onde(dos_outros, False)}"] if dos_outros else []
    return " ".join(partes)


def _so_a_infraestrutura_sabe(hoje: date) -> list[str]:
    """Entrou na lista na última semana e não é pacote nem .NET: o código não mostra se a empresa usa."""
    cruzadas = {f["cve"] for por in _lista(hoje) for falhas in por.values() for f in falhas}
    with closing(base.abrir()) as con:
        recentes = con.execute("SELECT * FROM kev WHERE incluido >= ? ORDER BY incluido DESC, cve DESC", (f"{hoje - timedelta(days=7)}",)).fetchall()
    return [f"- {_dia(r['incluido'])} · {r['cve']} · {r['nome'][:110]}" for r in recentes if r["cve"] not in cruzadas]


def aviso(raiz: Path, notificar, breve: bool = True, agora: datetime | None = None) -> str:
    """O texto para a pessoa. `breve` é o da abertura da sessão: vazio quando não há o que contar."""
    agora = agora or datetime.now()
    if not base.arquivo_base().is_file():  # sem a base do mês não há o que cruzar, e o pedido dela já aparece
        return "" if breve else f"A base nunca foi baixada nesta máquina: rode `{base.COMANDO_ATUALIZAR}`."
    estado = base.atualizar_exploradas(forcar=not breve, agora=agora)
    itens, fichas, esta = _novidades(raiz, agora)
    _na_tela(itens, notificar)
    hoje, lista_de = f"{agora.date()}", max(str(estado.get("em") or ""), base.ler_estado().get("atualizado_em") or "")[:10]
    linhas = []
    if estado.get("erro") and not (breve and base.ha_menos_de(lista_de, LISTA_VALE, agora)):
        linhas.append(f"LISTA DE FALHAS EXPLORADAS NÃO BAIXOU ({estado['erro']}): vale a de {_dia(lista_de) or 'data desconhecida'}.")
    if not breve:
        linhas += [f"Lista da CISA conferida em {_dia(estado['em'])} às {estado['em'][11:16]}."] if estado.get("em") and not estado.get("erro") else []
        lidos = ", ".join(f"{f['nome']} (lido em {_dia(f['em'])})" for f in fichas)
        linhas.append(f"Cruzada com {len(fichas)} repositório(s): {lidos or 'nenhum'}. Entram o desta pasta e os que a varredura já leu.")
    if itens:
        limite, mostrar = (3, 4) if breve else (99, 99)
        linhas += [f"{TITULO}:", *(_linha(n, esta, limite, hoje) for n in itens[:mostrar])]
        linhas += [f"- e mais {len(itens) - mostrar} falha(s)."] if len(itens) > mostrar else []
        linhas.append(f"Detalhe: `{COMANDO}`. Some quando o pacote for corrigido ou quando a varredura puser a falha no relatório." if breve else
                      "O aviso some quando o pacote for corrigido, ou quando a varredura (`python .harness/seguranca.py`, com `--pasta <pasta>` para todos) puser a falha no relatório. "
                      "Falha de servidor: o passo a passo está em `python .harness/seguranca.py --explicar servidor-com-falha-explorada`.")
    elif not breve:
        linhas.append("Nada novo: nenhuma falha da lista atinge esses repositórios além do que o último relatório já traz.")
    if not breve and (infra := _so_a_infraestrutura_sabe(agora.date())):
        linhas += ["Entraram na lista nos últimos 7 dias e o código não mostra se vocês usam; confira com a infraestrutura:", *infra]
    return "\n".join(linhas)
