#!/usr/bin/env python3
"""Build, testes e cobertura numa cascata só, com saída enxuta — para o /implementar.

O laço caro era granular: compilar depois de cada fatia, ler o console inteiro
do `dotnet`/`ng`, corrigir um erro, compilar de novo. Aqui é uma rodada:

  build ──falhou──► relatório com TODOS os erros de compilação e para
    │ ok
  testes ──falhou──► relatório com TODOS os testes que falharam e para
    │ ok
  cobertura ──abaixo──► só os arquivos AUTORIZADOS do trabalho abaixo da meta

Cada erro sai como `arquivo:linha` seguido do trecho de código em volta, para o
agente corrigir sem reabrir o arquivo inteiro. O console bruto nunca é impresso
quando o formato é reconhecido; só quando não é, e aí só a cauda.

Rodadas: com `--trabalho`, conta quantas vezes a unidade já foi validada. Passou
do teto (3 por padrão), recusa rodar e manda perguntar ao humano. `--nova-unidade`
zera o contador — só no início de uma unidade nova, nunca para fugir do teto.

Uso:
  python .harness/validar_entrega.py --trabalho <slug> --unidade <arquivo ou símbolo> --nova-unidade
  python .harness/validar_entrega.py --trabalho <slug> --unidade <mesma>
  python .harness/validar_entrega.py --sem-cobertura            # só build + testes

Pilhas reconhecidas: .NET (`dotnet build`/`dotnet test` com coverlet.collector),
Jest e Nx/Jest. Comandos podem ser fixados em `.harness/validacao.json` (dono humano):
  {"solucao": "src/App.sln", "projeto_nx": "portal", "tsconfig": "tsconfig.json",
   "meta_cobertura": 90, "teto_rodadas": 3}

Tempo: cada comando tem o limite de `timeout_segundos` (validacao.json, ou --timeout; padrão 1800). Estourar
o limite sai 5 e a rodada NÃO conta no teto: o código não chegou a ser avaliado.

Testes que não são da unidade: falha por falta de infraestrutura (banco, broker, contêiner — por sinal na
mensagem ou por nome em `exige_infraestrutura.testes` do validacao.json, ou na seção "Testes que exigem
infraestrutura" do trabalho com `decisão`) vira "NÃO EXECUTADO" e não reprova; falha que já estava no HEAD
de origem entra na seção "Vermelho alheio" do trabalho, uma linha por teste, com a evidência e a decisão:
  - `Ns.Classe.Teste` — falha idêntica no HEAD <sha>: "trecho da mensagem" — decisão: <quem> <data>
Só a MESMA falha é alheia (o trecho precisa estar na mensagem de hoje).

Cascata: build → estrutura (Clean Architecture, SOLID, Clean Code, YAGNI e DRY medidos pelo
estrutura_codigo.py) → consultas → segurança → estilo → testes direcionados → bateria completa → cobertura.

Segurança: o repositório é comparado com o último commit. Falha nova, ou trecho antigo que a mudança expôs, reprova
(saída 6); falha alta ou crítica que já estava no arquivo tocado, também. Candidato novo pede uma linha em `## Segurança`
do trabalho (`- <chave>: <conclusão e o que a prova>`) antes do fechamento (saída 8). `"seguranca": false` em
validacao.json desliga. A lista de fragilidades e CVEs vence no dia 1 de cada mês: vencida, sai 5 com o comando. Falha que
entrou em ataque no meio do mês e já estava no repositório sai como nota, para contar ao humano: não reprova.

Testes direcionados: antes da bateria completa, roda só os testes dos arquivos de teste da lista
autorizada (.NET: o projeto de teste de cada um, filtrado pelas classes do arquivo; Jest: os
caminhos). Falhou ali, a rodada para em segundos, sem pagar a solução inteira com cobertura —
é o caso de toda rodada de correção e do teste de regressão do bugfix. Passou, a bateria completa
roda como sempre: é ela que acha dependente quebrado e mede a cobertura. Nx fica só com a bateria
completa (a opção de filtro do executor muda de nome entre versões); `"testes_direcionados": false`
em validacao.json desliga.

Estrutura: arquivo novo e arquivo TOCADO (diferente do HEAD) cumprem a régua inteira — tocar é
reformar. A única saída é decisão humana registrada no trabalho, na seção "Exceções estruturais",
uma linha por arquivo com a palavra `decisão` (quem e quando):
  - `src/X/Legado.cs` — reforma-adiada — <motivo> — decisão: <quem> <data>
  - `src/X/Outro.cs` — dry-coincidente — <motivo> — decisão: <quem> <data>
`reforma-adiada` volta o arquivo ao regime "não piora"; `dry-coincidente` dispensa o DRY dele;
`regra-adiada:<id>` deixa a regra de arquitetura <id> (decisoes-arquitetura.json → regras) só sem
piorar naquele arquivo. As regras ativas são medidas na mesma etapa (saída 6), no arquivo inteiro.

Lista de arquivos autorizados: cada entrada é resolvida uma vez, e estrutura e cobertura usam o
resultado. Caminho exato no disco vale; entrada abreviada (só o nome, `…/X.cs`, parte final do
caminho) vale quando casa com UM arquivo do repositório, e o relatório pede o caminho completo;
removida (no HEAD, fora do disco) e ainda inexistente (unidade seguinte) não têm o que medir.
Entrada ambígua para tudo (saída 5). `--fechamento` exige que toda entrada exista ou tenha sido
removida. Arquivo sem código executável (interface, enum, contrato) e sem dado de cobertura não
conta como falta de teste.

Saída: 0 tudo verde · 1 build quebrado · 2 teste falhando · 3 cobertura abaixo da
meta · 4 teto de rodadas atingido · 5 não foi possível validar (ambiente/config) ·
6 estrutura, consulta, segurança ou estilo fora do padrão ·
7 escopo: arquivo alterado fora da lista de todo trabalho aprovado ·
8 rastreio: no --fechamento, critério de aceite (C1, C2…) sem teste autorizado que o cite, ou plano
  que toca porta HTTP/validação de entrada sem a seção "Contrato de erro" (formato, campo, código, status, front),
  ou item de segurança a confirmar sem resposta em "Segurança".

Estilo: quando o repositório tem a configuração do time (`.editorconfig` para .NET; config de eslint ou
prettier para JS/TS), os arquivos criados ou tocados passam por `dotnet format --verify-no-changes
--include <arquivos>` ou por `eslint --max-warnings=0` e `prettier --check` — a régua é a do time,
aplicada só ao que a unidade tocou (saída 6). Sem configuração, só uma nota: adotá-la é decisão do
time, porque muda o repositório. `"estilo": false` em validacao.json desliga.

Rastreio: os critérios da seção "Critérios de aceite" do trabalho têm id (`C1`, `C2`…) e são
escritos em EARS ("QUANDO … O SISTEMA DEVE …"). No fechamento, cada id precisa aparecer num texto
entre aspas de um arquivo de teste autorizado — `[Trait("Criterio", "C1")]` (xUnit),
`[Category("C1")]` (NUnit), `[TestCategory("C1")]` (MSTest), `it("C1: …")` (Jest). A spec fica presa
ao teste que a prova, e critério sem teste não fecha.

Escopo: com --trabalho, todo arquivo alterado no repositório (git status, inclusive novo e
removido) precisa estar na lista de algum trabalho aprovado, ou declarado pelo humano na seção
"Alterações alheias" do trabalho (mudança dele, de antes, que não faz parte do plano). É o freio
mecânico de quem escreve sem perguntar a cada arquivo — no Kiro a permissão de escrita não sabe
ler a lista; no Claude o portão já recusa, e isto pega o que passou por outro canal.

Árvore do /reuso-granular (arvore_trabalhos.py): as partes rodam em paralelo no mesmo checkout, cada
uma dona dos seus arquivos, e a validação completa é no fim. `papel: parte` valida só a ESTRUTURA dos
arquivos dela (o build e os testes veriam as irmãs pela metade, e dois builds no mesmo checkout
disputam obj/ e bin/); o escopo dela soma as listas das irmãs, que estão escrevendo ao mesmo tempo. O
`--fechamento` verde de uma parte grava trabalhos/<slug>.entrega.json. `papel: raiz` é a integração:
a união das listas das partes locais (`filhos:`), com as exceções, alterações alheias, vermelho alheio
e infraestrutura declarados nelas, passa por build, estrutura, estilo, testes, cobertura, critérios e
escopo; arquivo de parte que mudou depois da entrega dela é escopo, e o `--fechamento` do raiz exige
toda parte local `concluido`. Arquivo listado por duas partes para tudo (saída 5).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

SAIDA_OK, SAIDA_BUILD, SAIDA_TESTE, SAIDA_COBERTURA, SAIDA_TETO, SAIDA_AMBIENTE, SAIDA_ESTRUTURA = 0, 1, 2, 3, 4, 5, 6
SAIDA_ESCOPO = 7
SAIDA_RASTREIO = 8
MAX_ERROS = 30
CONTEXTO = 3
TIMEOUT = 1800
# Arquivo de teste: pasta de teste, projeto .NET *.Tests/, *.spec.ts/*.test.ts ou *Tests.cs.
# Comparado com o caminho já com barras normais.
# `Tests?\.cs` diferencia maiúsculas: com IGNORECASE, `Latest.cs` e `Contest.cs` viravam teste e
# saíam da estrutura e da cobertura (falso verde).
RE_TESTE = re.compile(r"(^|/)(tests?|__tests__|specs?)/|(^|/)[^/]*\.Tests?/|\.(spec|test)\.[jt]sx?$|(?-i:Tests?\.cs)$",
                      re.IGNORECASE)


class TempoEsgotado(Exception):
    """O comando passou do limite: problema do ambiente, não do código, e a rodada não conta no teto."""


class Ambiente(Exception):
    """Não dá para validar: ferramenta ausente, configuração ambígua, formato desconhecido."""


def _arvore():
    try:
        import arvore_trabalhos
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import arvore_trabalhos
    return arvore_trabalhos


# ---------------------------------------------------------------- trabalho e configuração
RE_TITULO_ARQUIVOS = re.compile(r"^(?P<recuo>[ \t]*)(?P<marca>#*)[\s>*-]*\**\s*Arquivos\s+autorizados\b", re.IGNORECASE)
RE_TITULO_MD = re.compile(r"^\s*(#+)\s")
RE_ROTULO_BULLET = re.compile(r"^(?P<recuo>[ \t]*)[-*]\s+\*\*")


def secao_arquivos(texto: str) -> str | None:
    """Corpo da secao `Arquivos autorizados`, com subtitulos, grupos e caminhos na linha do titulo.

    Vai do resto da linha do titulo ate o proximo titulo `#` de nivel igual ou maior (titulo em
    `#`) ou ate o proximo `- **Rotulo**` com recuo menor ou igual (titulo em bullet). Parar no
    primeiro subtitulo ou bullet em negrito, como antes, lia vazia a lista "dividida por
    responsabilidade" (`### Producao` / `### Testes`). MESMA FUNCAO em portao_escrita.py e em
    validar_entrega.py: o portao e o validador precisam ler a mesma lista (teste garante).
    """
    linhas = texto.splitlines()
    for i, linha in enumerate(linhas):
        titulo = RE_TITULO_ARQUIVOS.match(linha)
        if titulo:
            break
    else:
        return None
    nivel, recuo = len(titulo["marca"]), len(titulo["recuo"].expandtabs(4))
    corpo = [linha[titulo.end():]]
    for linha in linhas[i + 1:]:
        cabecalho = RE_TITULO_MD.match(linha)
        if cabecalho and (not nivel or len(cabecalho[1]) <= nivel):
            break
        rotulo = RE_ROTULO_BULLET.match(linha)
        if not nivel and rotulo and len(rotulo["recuo"].expandtabs(4)) <= recuo:
            break
        corpo.append(linha)
    return "\n".join(corpo)
RE_CAMINHO = re.compile(r"`([^`\s]+\.[A-Za-z0-9]{1,8})`|(?:^|\s)((?:[\w.\-]+[\\/])+[\w.\-]+\.[A-Za-z0-9]{1,8})")
SECAO_EXCECOES = re.compile(r"^[#\s>*-]*\**\s*Exce[cç][õo]es\s+estruturais\b.*?$(.*?)(?=^\s*#|\Z)",
                            re.MULTILINE | re.DOTALL | re.IGNORECASE)
EXCECOES = ("reforma-adiada", "dry-coincidente", "consulta-aceita")
# regra de arquitetura adiada para um arquivo: `regra-adiada:<id>` → nesse arquivo, a regra só não piora
RE_REGRA_ADIADA = re.compile(r"regra-adiada:([a-z0-9][a-z0-9-]*)", re.IGNORECASE)


def requisitos_de_estado(pasta: Path, slug: str) -> list[str]:
    """Bugfix sem `## Causa raiz` com `símbolo@hash` e sem `porta:` não se implementa (o portão já não o deixa ser
    aprovado; aqui vale para quem aprovou à mão ou antes da regra, e para o Kiro, que não tem o portão)."""
    caminho = pasta / "trabalhos" / f"{slug}.md"
    if not caminho.is_file():
        return []
    conferir = getattr(_arvore(), "lacunas_estruturais", None)
    return conferir(caminho.read_text(encoding="utf-8", errors="replace")) if conferir else []


def arquivos_autorizados(pasta: Path, slug: str) -> list[str]:
    """Lista fechada do dossiê, a mesma seção que o portão de escrita usa.

    Raiz do /reuso-granular: a união das listas das partes que moram neste repositório, na ordem de `filhos:`. O raiz
    não guarda cópia, então acréscimo de arquivo novo numa parte vale na validação integrada sem sincronizar nada."""
    caminho = pasta / "trabalhos" / f"{slug}.md"
    if not caminho.exists():
        raise Ambiente(f"trabalho não encontrado: {caminho}")
    arvore = _arvore()
    trabalho = arvore.ler(caminho)
    if trabalho.papel == "raiz":
        partes = arvore.partes_locais(trabalho, arvore.trabalhos(pasta))
        if not partes:
            raise Ambiente(f"o raiz {slug} não tem parte neste repositório (`filhos:` vazio ou só com partes de outro "
                           "repositório): a lista do raiz é a união das listas das partes locais")
        return list(dict.fromkeys(c for parte in partes for c in arquivos_autorizados(pasta, parte.slug)))
    texto = trabalho.texto.replace("\\", "/")
    corpo = secao_arquivos(texto)
    if corpo is None:
        raise Ambiente(f"{caminho.name} não tem a seção 'Arquivos autorizados'")
    vistos = []
    for m in RE_CAMINHO.finditer(corpo):
        valor = (m.group(1) or m.group(2)).strip()
        # `Pedido.Total` entre crases é símbolo citado, não arquivo: sem pasta, só conta extensão de arquivo.
        if valor not in vistos and ("/" in valor or Path(valor).suffix.lower() in EXTENSOES_DE_ARQUIVO):
            vistos.append(valor)
    if not vistos:
        raise Ambiente(f"a seção 'Arquivos autorizados' de {caminho.name} não tem nenhum caminho de arquivo lido: "
                       "escreva um caminho completo por linha, relativo à raiz, entre crases")
    return vistos


RE_ABREVIACAO = re.compile(r"^(?:\.\.\.|…)/*")
EXTENSOES_MEDIDAS = (".cs", ".ts", ".tsx", ".js", ".jsx")
EXTENSOES_DE_ARQUIVO = set(EXTENSOES_MEDIDAS) | {
    ".csproj", ".sln", ".slnx", ".props", ".targets", ".json", ".xml", ".config", ".yml", ".yaml", ".md", ".txt",
    ".sql", ".mjs", ".cjs", ".html", ".htm", ".scss", ".css", ".less", ".razor", ".cshtml", ".resx", ".py", ".ps1",
    ".sh", ".proto", ".graphql", ".http", ".feature", ".snap", ".svg", ".env", ".runsettings", ".editorconfig"}


def _git_lista(raiz: Path, *args: str) -> set[str]:
    try:
        r = subprocess.run(["git", *args, "-z"], cwd=raiz, capture_output=True)
    except OSError as exc:
        raise Ambiente(f"git não encontrado no PATH ({exc})")
    if r.returncode != 0:
        return set()
    return {c.decode("utf-8", errors="replace") for c in r.stdout.split(b"\0") if c}


def classificar_autorizados(raiz: Path, entradas: list[str]) -> list[dict]:
    """Resolve cada entrada da lista UMA vez: {entrada, caminho, estado, abreviada, candidatos}.

    estado: `presente` (no disco), `removido` (no HEAD, fora do disco), `ausente` (ainda não
    existe) ou `ambigua` (a abreviação casa com mais de um arquivo). O portão autoriza pelo nome,
    então entrada abreviada é aceita aqui quando aponta para um arquivo só.
    """
    no_head = _git_lista(raiz, "ls-tree", "-r", "--name-only", "HEAD")
    conhecidos = no_head | _git_lista(raiz, "ls-files", "--cached", "--others", "--exclude-standard")
    itens = []
    for entrada in entradas:
        limpa = RE_ABREVIACAO.sub("", entrada.replace("\\", "/")).removeprefix("./")
        if Path(limpa).is_absolute():  # o portão aceita caminho absoluto; aqui tudo é relativo à raiz
            try:
                limpa = Path(limpa).resolve().relative_to(raiz.resolve()).as_posix()
            except (ValueError, OSError):
                limpa = limpa.lstrip("/")
        candidatos = [limpa] if (raiz / limpa).is_file() or limpa in no_head else (
            sorted(c for c in conhecidos if c.endswith("/" + limpa))
            or sorted(c for c in conhecidos if c.lower().endswith("/" + limpa.lower())))
        caminho = candidatos[0] if len(candidatos) == 1 else None
        if len(candidatos) > 1:
            estado = "ambigua"
        elif caminho and (raiz / caminho).is_file():
            estado = "presente"
        elif caminho and caminho in no_head:
            estado = "removido"
        else:
            estado = "ausente"
        itens.append({"entrada": entrada, "caminho": caminho or limpa, "estado": estado,
                      "abreviada": bool(caminho) and caminho != entrada.replace("\\", "/"),
                      "candidatos": candidatos})
    return itens


def notas_da_lista(itens: list[dict]) -> list[str]:
    """O que a resolução decidiu, para o agente ver e corrigir a forma da lista."""
    notas = []
    abreviadas = [i for i in itens if i["abreviada"] and i["estado"] != "ambigua"]
    if abreviadas:
        notas.append(f"lista: {len(abreviadas)} entrada(s) abreviada(s) resolvida(s) — escreva o caminho completo "
                     "no trabalho: " + "; ".join(f"{i['entrada']} → {i['caminho']}" for i in abreviadas[:10])
                     + (" …" if len(abreviadas) > 10 else ""))
    for i in itens:
        if i["estado"] == "ambigua" and not any(medido(c) for c in i["candidatos"]):
            notas.append(f"lista: {i['entrada']} é ambígua mas não é medida ({', '.join(i['candidatos'][:4])}) — "
                         "escreva o caminho completo")
    for estado, rotulo in (("removido", "removido(s) — nada a medir"),
                           ("ausente", "ainda não existe(m) — medido(s) quando criado(s)")):
        grupo = [i["caminho"] for i in itens if i["estado"] == estado]
        if grupo:
            notas.append(f"lista: {len(grupo)} {rotulo}: " + ", ".join(grupo[:10]) + (" …" if len(grupo) > 10 else ""))
    return notas


def medido(caminho: str) -> bool:
    """Arquivo de produção que estrutura e cobertura medem."""
    return Path(caminho).suffix.lower() in EXTENSOES_MEDIDAS and not RE_TESTE.search(caminho)


def erro_da_lista(itens: list[dict], fechamento: bool) -> str | None:
    """Entrada ambígua que poderia ser código medido impede; no fechamento, entrada que não existe também.

    Ambígua que não é medida (`appsettings.json` em dois projetos) só vira nota."""
    ambiguas = [i for i in itens if i["estado"] == "ambigua" and any(medido(c) for c in i["candidatos"])]
    if ambiguas:
        return ("a lista de arquivos autorizados tem entrada ambígua — escreva o caminho completo, relativo à raiz: "
                + "; ".join(f"{i['entrada']} casa com {', '.join(i['candidatos'][:4])}" for i in ambiguas))
    ausentes = [i["entrada"] for i in itens if i["estado"] == "ausente"]
    if fechamento and ausentes:
        return ("fechamento com arquivo autorizado que não existe nem foi removido: " + ", ".join(ausentes)
                + " — crie, corrija o caminho ou retire da lista por /reuso --continuar")
    return None


RE_VEREDITO_APROVADO = re.compile(r"^\s*veredito:\s*aprovado\s*$", re.MULTILINE)
RE_VEREDITO_VIVO = re.compile(r"^\s*veredito:\s*(?:aprovado|concluido)\s*$", re.MULTILINE)
SECAO_ALHEIAS = re.compile(r"^[#\s>*-]*\**\s*Altera[cç][õo]es\s+alheias\b.*?$(.*?)(?=^\s*#|\Z)",
                           re.MULTILINE | re.DOTALL | re.IGNORECASE)


def alterados_no_repositorio(raiz: Path) -> list[str]:
    """Todo arquivo diferente do HEAD (novo, alterado, removido, renomeado), arquivo por arquivo, fora de .harness/."""
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=off", "status", "--porcelain=v1", "--untracked-files=all",
                            "-z"], cwd=raiz, capture_output=True)
    except OSError as exc:
        raise Ambiente(f"git não encontrado no PATH ({exc})")
    if r.returncode != 0:
        return []
    itens, caminhos, i = r.stdout.decode("utf-8", errors="replace").split("\0"), [], 0
    while i < len(itens):
        entrada, i = itens[i], i + 1
        if len(entrada) < 4:
            continue
        caminhos.append(entrada[3:])
        if "R" in entrada[:2] or "C" in entrada[:2]:
            i += 1  # origem da renomeação: o destino é o que importa
    return sorted(c for c in caminhos if c != ".harness" and not c.startswith(".harness/"))


# Integração num repositório sem o raiz (`--integracao` numa parte): a parte chamada → as partes locais da árvore.
_GRUPO: dict[str, list[str]] = {}


def grupo_local(pasta: Path, slug: str) -> list[str]:
    """A parte e as irmãs vivas que moram neste repositório: o que se integra aqui quando o raiz mora em outro."""
    arvore = _arvore()
    todos = arvore.trabalhos(pasta)
    atual = todos[slug]
    return [slug] + [i.slug for i in arvore.irmas(atual, todos) if i.veredito != "cancelado"]


def slugs_da_validacao(pasta: Path, slug: str | None) -> list[str]:
    """O trabalho e, quando ele é raiz, as partes locais (com `--integracao` numa parte, ela e as irmãs locais).

    As declarações humanas das partes (exceções estruturais, alterações alheias, vermelho alheio, infraestrutura)
    valem na validação integrada do raiz sem cópia nele."""
    if not slug:
        return []
    if slug in _GRUPO:
        return _GRUPO[slug]
    caminho = pasta / "trabalhos" / f"{slug}.md"
    if not caminho.exists():
        return [slug]
    arvore = _arvore()
    trabalho = arvore.ler(caminho)
    if trabalho.papel != "raiz":
        return [slug]
    return [slug] + [parte.slug for parte in arvore.partes_locais(trabalho, arvore.trabalhos(pasta))]


def _caminhos_da_lista(raiz: Path, pasta: Path, slug: str) -> list[str]:
    try:
        return [i["caminho"] for i in classificar_autorizados(raiz, arquivos_autorizados(pasta, slug))]
    except Ambiente:
        return []


def _alheias_declaradas(pasta: Path, slug: str | None) -> set[str]:
    declaradas: set[str] = set()
    for atual in slugs_da_validacao(pasta, slug):
        caminho = pasta / "trabalhos" / f"{atual}.md"
        texto = caminho.read_text(encoding="utf-8", errors="replace").replace("\\", "/") if caminho.exists() else ""
        alheias = SECAO_ALHEIAS.search(texto)
        if alheias:
            declaradas |= {(m.group(1) or m.group(2)).strip() for m in RE_CAMINHO.finditer(alheias.group(1))}
    return declaradas


def fora_do_escopo(raiz: Path, pasta: Path, slug: str, autorizados: list[str]) -> list[str]:
    """Arquivos alterados que nenhum trabalho aprovado ou concluído sem commit autoriza, nem o humano declarou alheios.

    Árvore do /reuso-granular: na parte, as listas das irmãs vivas somam (elas escrevem no mesmo checkout ao mesmo
    tempo). No raiz, arquivo de parte `concluido` precisa ter o conteúdo que ela entregou no `--fechamento`
    (trabalhos/<parte>.entrega.json): mudou depois, alguém escreveu no arquivo de uma parte já fechada."""
    arvore = _arvore()
    todos = arvore.trabalhos(pasta)
    atual = todos.get(slug)
    permitidos = set(autorizados) | _alheias_declaradas(pasta, slug)
    for trabalho in todos.values():
        if trabalho.slug == slug or trabalho.papel == "raiz":
            continue
        irma = (atual is not None and atual.papel == "parte" and trabalho.papel == "parte"
                and trabalho.pai == atual.pai and trabalho.veredito != "cancelado")
        if irma or RE_VEREDITO_VIVO.search(trabalho.texto):
            permitidos |= set(_caminhos_da_lista(raiz, pasta, trabalho.slug))
        if irma:
            permitidos |= _alheias_declaradas(pasta, trabalho.slug)
    if atual is not None and atual.papel == "parte" and atual.pai in todos:
        permitidos |= _alheias_declaradas(pasta, atual.pai)
    mudados: dict[str, str] = {}
    integradas = (arvore.partes_locais(atual, todos) if atual is not None and atual.papel == "raiz"
                  else [todos[s] for s in _GRUPO.get(slug, [])])
    if integradas:
        for parte in integradas:
            if parte.veredito != "concluido":
                continue
            marca = (arvore.entrega(pasta, parte.slug) or {}).get("arquivos") or {}
            for rel in _caminhos_da_lista(raiz, pasta, parte.slug):
                if rel not in marca:
                    mudados[rel] = f"da parte {parte.slug}, concluída sem registro de entrega: o --fechamento dela não passou"
                elif arvore.hash_conteudo(raiz / rel) != marca[rel]:
                    mudados[rel] = f"da parte {parte.slug}, já concluída: o conteúdo mudou depois do fechamento dela"
    fora = [c for c in alterados_no_repositorio(raiz) if c not in permitidos]
    fora += [f"{c} ({motivo})" for c, motivo in sorted(mudados.items())]
    return fora


def particao_cruzada(raiz: Path, pasta: Path, partes: list) -> list[tuple[str, list[str]]]:
    """[(arquivo, partes que o listam)] para todo arquivo com mais de uma dona."""
    donas: dict[str, list[str]] = {}
    for parte in partes:
        for rel in _caminhos_da_lista(raiz, pasta, parte.slug):
            donas.setdefault(rel, [])
            if parte.slug not in donas[rel]:
                donas[rel].append(parte.slug)
    return sorted((rel, slugs) for rel, slugs in donas.items() if len(slugs) > 1)


def e_parte(pasta: Path, slug: str | None) -> bool:
    if not slug or not (pasta / "trabalhos" / f"{slug}.md").exists():
        return False
    return _arvore().ler(pasta / "trabalhos" / f"{slug}.md").papel == "parte"


def checar_arvore(raiz: Path, pasta: Path, slug: str, fechamento: bool = False) -> list[str]:
    """Notas da árvore do /reuso-granular. Ambiente quando o trabalho não vale ou a partição se cruza."""
    arvore = _arvore()
    todos = arvore.trabalhos(pasta)
    trabalho = todos.get(slug)
    if trabalho is None or trabalho.papel not in ("raiz", "parte"):
        return []
    notas = []
    if trabalho.papel == "raiz":
        grupo = arvore.partes_locais(trabalho, todos)
        abertas = [p.slug for p in grupo if p.veredito != "concluido"]
        if fechamento and abertas:
            raise Ambiente(f"integração final de {slug} com parte(s) ainda não concluída(s): {', '.join(abertas)}. "
                           "Toda parte local fecha antes (`/reuso-granular --parte <slug>`)")
        estranhas = [p.slug for p in grupo if p.pai != slug]
        if estranhas:
            raise Ambiente(f"{', '.join(estranhas)} está(ão) em `filhos:` de {slug} com outro `pai:`: corrija o raiz "
                           "ou a parte")
        fora = [s for s in trabalho.filhos if s not in todos]
        if fora:
            notas.append(f"árvore: {len(fora)} parte(s) fora deste repositório, validada(s) na sessão de cada uma: "
                         + ", ".join(fora))
        notas.append(f"árvore: lista do raiz = união das listas de {len(grupo)} parte(s) locais ("
                     + ", ".join(p.slug for p in grupo) + ")")
    else:
        motivo = arvore.motivo_sem_autoridade(trabalho, pasta, todos, arvore.ESTADOS_DO_PAI_PARA_VALIDAR)
        if motivo:
            raise Ambiente(motivo)
        grupo = [trabalho] + [i for i in arvore.irmas(trabalho, todos) if i.veredito != "cancelado"]
        if slug in _GRUPO:
            abertas = [p.slug for p in grupo if p.veredito != "concluido"]
            if fechamento and abertas:
                raise Ambiente(f"integração final com parte(s) deste repositório ainda não concluída(s): "
                               f"{', '.join(abertas)}")
            notas.append(f"árvore: integração das {len(grupo)} parte(s) deste repositório ("
                         + ", ".join(p.slug for p in grupo) + f"), raiz {trabalho.pai} em outro repositório")
    cruzados = particao_cruzada(raiz, pasta, grupo)
    if cruzados:
        raise Ambiente("partição com arquivo em mais de uma parte; cada arquivo tem uma dona só (junte as partes ou "
                       "mova o arquivo no raiz por /reuso-granular --continuar): "
                       + "; ".join(f"{rel} em {', '.join(slugs)}" for rel, slugs in cruzados[:10]))
    return notas


def registrar_entrega(raiz: Path, pasta: Path, slug: str) -> str | None:
    """Depois do --fechamento verde de uma parte: o hash de cada arquivo da lista, que a integração do raiz confere."""
    arvore = _arvore()
    caminho = pasta / "trabalhos" / f"{slug}.md"
    if not caminho.exists() or arvore.ler(caminho).papel != "parte":
        return None
    destino = arvore.gravar_entrega(pasta, slug, raiz, _caminhos_da_lista(raiz, pasta, slug))
    return (f"entrega registrada: trabalhos/{destino.name} — arquivo desta lista que mudar depois disto aparece como "
            "escopo na integração do raiz")


SECAO_CRITERIOS = re.compile(r"^[#\s>*-]*\**\s*Crit[eé]rios\s+de\s+aceita[cç][aã]o\b.*?$(.*?)(?=^\s*#|\Z)|"
                             r"^[#\s>*-]*\**\s*Crit[eé]rios\s+de\s+aceite\b.*?$(.*?)(?=^\s*#|\Z)",
                             re.MULTILINE | re.DOTALL | re.IGNORECASE)
RE_ID_CRITERIO = re.compile(r"^\s*(?:[-*|]\s*)?\**\s*(C\d+)\b\**\s*[:.|—–-]?\s*(.*)$")
RE_EARS = re.compile(r"\b(QUANDO|ENQUANTO|SE|ONDE|O SISTEMA DEVE|WHEN|WHILE|IF|WHERE|SHALL)\b")


def criterios_de_aceite(pasta: Path, slug: str) -> list[tuple[str, str]]:
    """[(id, texto)] da seção "Critérios de aceite" do trabalho."""
    caminho = pasta / "trabalhos" / f"{slug}.md"
    texto = caminho.read_text(encoding="utf-8", errors="replace") if caminho.exists() else ""
    secao = SECAO_CRITERIOS.search(texto)
    corpo = (secao.group(1) or secao.group(2) or "") if secao else ""
    vistos, criterios = set(), []
    for linha in corpo.splitlines():
        m = RE_ID_CRITERIO.match(linha)
        if m and m.group(1).upper() not in vistos:
            vistos.add(m.group(1).upper())
            criterios.append((m.group(1).upper(), m.group(2).strip(" |*")))
    return criterios


def rastreio_criterios(raiz: Path, pasta: Path, slug: str, testes: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """(critérios sem teste autorizado que os cite, notas)."""
    criterios = list({i: (i, t) for atual in _GRUPO.get(slug, [slug])
                      for i, t in criterios_de_aceite(pasta, atual)}.values())
    if not criterios:
        return [], ["rastreio: o trabalho não tem critérios de aceite com id (C1, C2…) — critério → teste não verificado"]
    textos = []
    for rel in testes:
        try:
            textos.append(resolver(rel, raiz).read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
    literais = " ".join(m.group(0) for t in textos for m in re.finditer(r"\"[^\"\n]*\"|'[^'\n]*'|`[^`\n]*`", t))
    sem_teste = [(i, texto) for i, texto in criterios if not re.search(rf"(?<![\w-]){re.escape(i)}(?![\w])", literais)]
    notas = [f"rastreio: {len(criterios) - len(sem_teste)} de {len(criterios)} critério(s) com teste autorizado que o cita"]
    fora_ears = [i for i, texto in criterios if not RE_EARS.search(texto.upper())]
    if fora_ears:
        notas.append(f"rastreio: critério(s) fora do formato EARS (QUANDO … O SISTEMA DEVE …): {', '.join(fora_ears)}")
    return sem_teste, notas


# ---------------------------------------------------------------- bugfix de persistência: banco real ou NÃO EXECUTADO
# Mock não prova índice único, filtro global, transação nem concorrência: o banco é quem decide. Sinal no código que o
# bugfix muda (linhas do diff) ou na causa raiz / nos critérios do trabalho.
RE_PERSISTENCIA_CODIGO = re.compile(
    r"\b(?:DbUpdateException|DbUpdateConcurrencyException|PostgresException|NpgsqlException|SqlException|MySqlException|"
    r"HasQueryFilter|IgnoreQueryFilters|IsUnique|HasAlternateKey|HasFilter|IsConcurrencyToken|IsRowVersion|RowVersion|"
    r"ConcurrencyCheck|BeginTransaction(?:Async)?|TransactionScope|IDbContextTransaction|UseTransaction|"
    r"CreateExecutionStrategy|EnableRetryOnFailure)\b")
RE_PERSISTENCIA_TEXTO = re.compile(
    RE_PERSISTENCIA_CODIGO.pattern + r"|\b(?:23505|23503|23P01|40001|40P01|2601|2627|1205)\b|\b(?:IX|UX|UK|AK)_\w+|"
    r"(?i:[íi]ndices?\s+[úu]nicos?|unique\s+(?:index|constraint|key|violation)|unicidade|filtros?\s+globa(?:l|is)|"
    r"query\s+filter|concorr[êe]ncia|concurrency|deadlock|transa[çc](?:[ãa]o|[õo]es)\s+(?:de|do|no|com\s+o)\s+banco|"
    r"database\s+transaction)")
RE_BANCO_REAL = re.compile(
    r"Testcontainers|\b(?:PostgreSql|MsSql|MySql|MariaDb|Oracle)(?:Container|Builder)\b|"
    r"\.Use(?:Npgsql|SqlServer|MySql|Sqlite|Oracle)\s*\(|\bNpgsqlConnection\b|\bnew\s+SqlConnection\b|\bRespawn(?:er)?\b|"
    r"\b(?:IClassFixture|ICollectionFixture)\s*<\s*\w*(?:Db|Database|Banco|Postgres|Sql|Container|Integra)\w*\s*>|"
    r"\[Collection\(\s*\"[^\"]*(?:Db|Database|Banco|Postgres|Sql|Integra)[^\"]*\"\s*\)\]|"
    r":\s*\w*(?:Integration|Integracao|Database|Banco)\w*(?:Base|Test|Tests|Fixture)\b")
RE_PROVEDOR_EXPLICITO = re.compile(r"Testcontainers|Container\b|\.Use(?:Npgsql|SqlServer|MySql|Sqlite|Oracle)\s*\(")
RE_CAMINHO_INTEGRACAO = re.compile(r"(?i)integra(?:tion|cao|ção)")
RE_NAO_EXECUTADO = re.compile(r"N[ÃA]O\s+EXECUTADO", re.IGNORECASE)


def _linhas_mudadas(anterior: str | None, atual: str) -> str:
    import difflib
    if anterior is None:
        return atual
    return "\n".join(l[1:] for l in difflib.unified_diff(anterior.splitlines(), atual.splitlines(), lineterm="", n=0)
                     if l[:1] in "+-" and not l.startswith(("+++", "---")))


def persistencia_do_bugfix(raiz: Path, pasta: Path, slug: str, producao: list[str]) -> list[str]:
    """Sinais de que o bugfix toca persistência (índice único, filtro global, transação, concorrência) na causa raiz,
    nos critérios ou nas linhas que ele muda na produção autorizada; vazio quando não toca ou não é bugfix."""
    caminho = pasta / "trabalhos" / f"{slug}.md"
    texto = caminho.read_text(encoding="utf-8", errors="replace") if caminho.is_file() else ""
    arvore = _arvore()
    if not texto or arvore.tipo_do_trabalho(texto) != "bugfix":
        return []
    sinais = [m.group(0) for m in RE_PERSISTENCIA_TEXTO.finditer(arvore.secao_inteira(texto, "Causa raiz"))]
    sinais += [m.group(0) for _, t in criterios_de_aceite(pasta, slug) for m in RE_PERSISTENCIA_TEXTO.finditer(t)]
    for rel in producao:
        alvo = resolver(rel, raiz)
        if rel.endswith(".cs") and alvo.exists():
            mudou = _linhas_mudadas(versao_no_head(raiz, rel), alvo.read_text(encoding="utf-8-sig", errors="replace"))
            sinais += [m.group(0) for m in RE_PERSISTENCIA_CODIGO.finditer(mudou)]
    return list(dict.fromkeys(sinais))


def teste_com_banco_real(rel: str, texto: str) -> bool:
    """O arquivo de teste fala com um banco de verdade: contêiner, provedor relacional, fixture ou base de integração.
    O provedor em memória do EF não conta (não tem índice único, filtro parcial nem transação)."""
    real = bool(RE_BANCO_REAL.search(texto)) or bool(RE_CAMINHO_INTEGRACAO.search(rel))
    return real and ("UseInMemoryDatabase" not in texto or bool(RE_PROVEDOR_EXPLICITO.search(texto)))


def criterios_sem_banco_real(raiz: Path, pasta: Path, slug: str, testes: list[str],
                             sinais: list[str]) -> tuple[list[str], list[str]]:
    """(critérios de persistência fechados só por mock, notas). Critério de persistência: o que fala de índice único,
    filtro global, transação ou concorrência; se nenhum fala, ao menos um critério precisa do banco real."""
    criterios = list({i: (i, t) for atual in _GRUPO.get(slug, [slug]) for i, t in criterios_de_aceite(pasta, atual)}.values())
    if not criterios:
        return [], []
    cita = lambda i, t: re.search(rf"(?<![\w-]){re.escape(i)}(?![\w])", t) is not None
    literais_reais = []
    for rel in testes:
        try:
            texto = resolver(rel, raiz).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if teste_com_banco_real(rel, texto):
            literais_reais.append(" ".join(m.group(0) for m in re.finditer(r"\"[^\"\n]*\"|'[^'\n]*'|`[^`\n]*`", texto)))
    reais = " ".join(literais_reais)
    caminho = pasta / "trabalhos" / f"{slug}.md"
    linhas = caminho.read_text(encoding="utf-8", errors="replace").splitlines() if caminho.is_file() else []
    declarados = [l.strip() for l in linhas if RE_NAO_EXECUTADO.search(l)]
    notas = [f"banco real: bugfix de persistência ({', '.join(sinais[:6])})"]
    de_persistencia = [i for i, t in criterios if RE_PERSISTENCIA_TEXTO.search(t)]
    if not de_persistencia:  # nenhum critério fala de persistência: ao menos um precisa do banco
        cobertos = [i for i, _ in criterios if cita(i, reais)]
        declaracao = next((l for l in declarados if any(cita(i, l) for i, _ in criterios)), None)
        if cobertos:
            notas.append(f"banco real: {', '.join(cobertos)} com teste autorizado que fala com o banco")
        elif declaracao:
            notas.append(f"ATENÇÃO — critério fechado SEM banco real, NÃO EXECUTADO declarado: {declaracao[:200]}")
        else:
            return [f"nenhum critério ({', '.join(i for i, _ in criterios)})"], notas
        return [], notas
    faltam = []
    for i in de_persistencia:
        declaracao = next((l for l in declarados if cita(i, l)), None)
        if cita(i, reais):
            notas.append(f"banco real: {i} com teste autorizado que fala com o banco")
        elif declaracao:
            notas.append(f"ATENÇÃO — {i} fechado SEM banco real, NÃO EXECUTADO declarado: {declaracao[:200]}")
        else:
            faltam.append(i)
    return faltam, notas


SECAO_CONTRATO_ERRO = re.compile(r"^[#\s>*-]*\**\s*Contrato\s+de\s+erro\b.*?$(.*?)(?=^\s*#|\Z)",
                                 re.MULTILINE | re.DOTALL | re.IGNORECASE)
RE_PORTA_OU_ENTRADA = re.compile(
    r"\[(?:Http(?:Get|Post|Put|Delete|Patch)|ApiController)\b|\.Map(?:Get|Post|Put|Delete|Patch|Group)\(|"
    r":\s*(?:Controller|ControllerBase)\b|AbstractValidator<|IValidatableObject|ModelState\.|IEndpointRouteBuilder")
ITENS_CONTRATO_ERRO = (("formato da resposta", r"formato|envelope|corpo|ProblemDetails|payload"),
                       ("identificação do campo", r"campo|field|propriedade|pointer"),
                       ("código estável", r"c[oó]digo|code"),
                       ("status HTTP", r"status|HTTP|40\d|42\d"),
                       ("o que o front faz", r"front|tela|cliente|UI|mensagem ao usu|usu[aá]rio"))


def contrato_de_erro(raiz: Path, pasta: Path, slug: str | None, producao: list[str]) -> tuple[list[str], list[str]]:
    """(arquivos de porta HTTP ou validação de entrada na lista, itens que a seção "Contrato de erro" não cobre).

    O plano que cria ou toca porta HTTP ou validação de entrada precisa dizer como o cliente descobre qual campo
    falhou: formato da resposta, campo, código estável, status HTTP e o que o front faz com isso."""
    portas = []
    for rel in producao:
        if not rel.endswith(".cs"):
            continue
        try:
            if RE_PORTA_OU_ENTRADA.search(resolver(rel, raiz).read_text(encoding="utf-8-sig", errors="replace")):
                portas.append(rel)
        except OSError:
            continue
    if not portas:
        return [], []
    corpo = ""
    for atual in slugs_da_validacao(pasta, slug):
        caminho = pasta / "trabalhos" / f"{atual}.md"
        texto = caminho.read_text(encoding="utf-8", errors="replace") if caminho.exists() else ""
        secao = SECAO_CONTRATO_ERRO.search(texto)
        corpo = secao.group(1) if secao else ""
        if corpo.strip():
            break
    if not corpo.strip():
        return portas, [nome for nome, _ in ITENS_CONTRATO_ERRO]
    return portas, [nome for nome, padrao in ITENS_CONTRATO_ERRO if not re.search(padrao, corpo, re.IGNORECASE)]


def excecoes_estruturais(pasta: Path, slug: str | None) -> tuple[dict[str, set[str]], list[str]]:
    """{exceção: {arquivo}} da seção "Exceções estruturais"; linha sem `decisão` não vale e volta como aviso."""
    achadas: dict[str, set[str]] = {e: set() for e in EXCECOES}
    if not slug:
        return achadas, []
    linhas = []
    for atual in slugs_da_validacao(pasta, slug):
        caminho = pasta / "trabalhos" / f"{atual}.md"
        texto = caminho.read_text(encoding="utf-8", errors="replace").replace("\\", "/") if caminho.exists() else ""
        secao = SECAO_EXCECOES.search(texto)
        linhas += secao.group(1).splitlines() if secao else []
    avisos = []
    for linha in linhas:
        tipos = [e for e in EXCECOES if e in linha.lower()]
        tipos += [f"regra-adiada:{m.group(1).lower()}" for m in RE_REGRA_ADIADA.finditer(linha)]
        caminhos = [(m.group(1) or m.group(2)).strip() for m in RE_CAMINHO.finditer(linha)]
        if not tipos or not caminhos:
            continue
        if "decis" not in linha.lower():
            avisos.append(f"exceção ignorada, sem decisão humana registrada: {linha.strip()}")
            continue
        for tipo in tipos:
            achadas.setdefault(tipo, set()).update(caminhos)
    return achadas, avisos


def carregar_config(pasta: Path) -> dict:
    caminho = pasta / "validacao.json"
    if not caminho.exists():
        return {}
    try:
        return json.loads(caminho.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise Ambiente(f"validacao.json inválido: {exc}")


# ---------------------------------------------------------------- rodadas
def registrar_rodada(pasta: Path, slug: str, unidade: str, nova: bool, teto: int) -> int:
    arquivo = pasta / "trabalhos" / f"{slug}.rodadas.json"
    estado = {}
    if arquivo.exists():
        try:
            estado = json.loads(arquivo.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            estado = {}
    atual = 0 if nova else int(estado.get(unidade, 0))
    if atual >= teto:
        return atual + 1
    estado[unidade] = atual + 1
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps(estado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return atual + 1


def devolver_rodada(pasta: Path, slug: str, unidade: str, rodada: int) -> None:
    """Desfaz a contagem de uma rodada que não chegou a avaliar o código (tempo esgotado)."""
    arquivo = pasta / "trabalhos" / f"{slug}.rodadas.json"
    try:
        estado = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    estado[unidade] = max(rodada - 1, 0)
    arquivo.write_text(json.dumps(estado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- execução
def rodar(comando: list[str], cwd: Path) -> tuple[int, str]:
    executavel = shutil.which(comando[0])
    if not executavel:
        raise Ambiente(f"comando não encontrado no PATH: {comando[0]}")
    try:
        r = subprocess.run([executavel, *comando[1:]], cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT,
                           env={**os.environ, "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1",
                                "CI": "true", "FORCE_COLOR": "0", "NO_COLOR": "1"})
    except subprocess.TimeoutExpired:
        raise TempoEsgotado(f"tempo esgotado ({TIMEOUT}s): {' '.join(comando)}")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def cauda(texto: str, n: int = 25) -> str:
    linhas = [l for l in texto.splitlines() if l.strip()]
    return "\n".join(linhas[-n:])


# ---------------------------------------------------------------- parsers
RE_ERRO_MSBUILD = re.compile(
    r"^\s*(?P<arq>[^\s(][^(]*?)\((?P<lin>\d+),(?P<col>\d+)(?:,\d+,\d+)?\):\s*error\s+(?P<cod>[A-Z]+\d+)\s*:\s*(?P<msg>.*?)(?:\s+\[[^\]]+\])?\s*$",
    re.MULTILINE)
# Aviso do analisador de AOT/trimming (IL2xxx trimming, IL3xxx AOT e arquivo único), no formato do MSBuild.
RE_AVISO_IL = re.compile(
    r"^\s*(?P<arq>[^\s(][^(]*?)\((?P<lin>\d+),(?P<col>\d+)(?:,\d+,\d+)?\):\s*warning\s+(?P<cod>IL[23]\d{3})\s*:\s*(?P<msg>.*?)(?:\s+\[[^\]]+\])?\s*$",
    re.MULTILINE)
RE_ERRO_TSC = re.compile(
    r"^(?P<arq>[^\s(][^(]*?)\((?P<lin>\d+),(?P<col>\d+)\):\s*error\s+(?P<cod>TS\d+):\s*(?P<msg>.*)$", re.MULTILINE)
RE_ERRO_TSC_PRETTY = re.compile(
    r"^(?P<arq>[^\s:][^:]*?):(?P<lin>\d+):(?P<col>\d+)\s+-\s+error\s+(?P<cod>TS\d+):\s*(?P<msg>.*)$", re.MULTILINE)


def erros_de_build(saida: str, base: Path) -> list[dict]:
    erros, vistos = [], set()
    for regex in (RE_ERRO_MSBUILD, RE_ERRO_TSC, RE_ERRO_TSC_PRETTY):
        for m in regex.finditer(saida):
            chave = (m["arq"].strip(), m["lin"], m["cod"], m["msg"].strip())
            if chave in vistos:  # MSBuild repete o erro por alvo e no resumo
                continue
            vistos.add(chave)
            erros.append({"arquivo": resolver(m["arq"].strip(), base), "linha": int(m["lin"]),
                          "titulo": f"{m['cod']}: {m['msg'].strip()}"})
    return erros


RE_FRAME_DOTNET = re.compile(r"\bin (?P<arq>.+?):(?:line|linha) (?P<lin>\d+)")
RE_FRAME_JS = re.compile(r"\((?P<arq>[^()]+?\.[jt]sx?):(?P<lin>\d+):\d+\)|at (?P<arq2>[^\s()]+?\.[jt]sx?):(?P<lin2>\d+):\d+")


def falhas_trx(pasta_resultados: Path, base: Path) -> tuple[list[dict], int]:
    falhas, total = [], 0
    for trx in pasta_resultados.rglob("*.trx"):
        raiz = ET.parse(trx).getroot()
        ns = {"t": raiz.tag.split("}")[0].strip("{")} if raiz.tag.startswith("{") else {}
        prefixo = "t:" if ns else ""
        for resultado in raiz.iter(f"{{{ns['t']}}}UnitTestResult" if ns else "UnitTestResult"):
            total += 1
            if resultado.get("outcome") != "Failed":
                continue
            mensagem = resultado.find(f".//{prefixo}ErrorInfo/{prefixo}Message", ns)
            pilha = resultado.find(f".//{prefixo}ErrorInfo/{prefixo}StackTrace", ns)
            texto_pilha = pilha.text if pilha is not None and pilha.text else ""
            frame = _frame_do_repo(((m["arq"], m["lin"]) for m in RE_FRAME_DOTNET.finditer(texto_pilha)), base)
            falhas.append({
                "titulo": f"{resultado.get('testName')}: {primeira_linha(mensagem.text if mensagem is not None else '')}",
                **(frame or {}),
            })
    return falhas, total


def falhas_jest(json_saida: Path, base: Path) -> tuple[list[dict], int]:
    dados = json.loads(json_saida.read_text(encoding="utf-8"))
    falhas = []
    for suite in dados.get("testResults", []):
        for caso in suite.get("assertionResults", []):
            if caso.get("status") != "failed":
                continue
            mensagem = limpar_ansi("\n".join(caso.get("failureMessages") or []))
            frame = _frame_do_repo(((m["arq"] or m["arq2"], m["lin"] or m["lin2"])
                                    for m in RE_FRAME_JS.finditer(mensagem)), base)
            falhas.append({"titulo": f"{caso.get('fullName')}: {primeira_linha(limpar_ansi(mensagem))}", **(frame or {})})
        if suite.get("status") == "failed" and not suite.get("assertionResults"):
            falhas.append({"titulo": f"{suite.get('name')}: {primeira_linha(limpar_ansi(suite.get('message') or ''))}"})
    return falhas, int(dados.get("numTotalTests", 0))


SECAO_VERMELHO = re.compile(r"^[#\s>*-]*\**\s*Vermelho\s+alheio\b.*?$(.*?)(?=^\s*#|\Z)",
                            re.MULTILINE | re.DOTALL | re.IGNORECASE)
SECAO_INFRA = re.compile(r"^[#\s>*-]*\**\s*Testes\s+que\s+exigem\s+infraestrutura\b.*?$(.*?)(?=^\s*#|\Z)",
                         re.MULTILINE | re.DOTALL | re.IGNORECASE)
RE_NOME_CRASE = re.compile(r"`([^`\n]+)`")
RE_TRECHO_ASPAS = re.compile(r"[\"“]([^\"”\n]{4,})[\"”]")
SINAIS_INFRA = (r"SqlException", r"Npgsql\.|NpgsqlException", r"MySqlException|MySqlConnector", r"MongoConnectionException|MongoTimeout",
                r"RedisConnectionException|StackExchange\.Redis", r"A network-related or instance-specific error",
                r"Connection refused|ECONNREFUSED|ETIMEDOUT|ENOTFOUND", r"No connection could be made",
                r"Docker is either not running|Testcontainers|Cannot connect to the Docker daemon",
                r"Unable to connect to|Failed to connect to|Cannot open server|Login failed for user")


def _linhas_da_secao(pasta: Path, slug: str | None, padrao: re.Pattern) -> list[str]:
    linhas = []
    for atual in slugs_da_validacao(pasta, slug):
        caminho = pasta / "trabalhos" / f"{atual}.md"
        texto = caminho.read_text(encoding="utf-8", errors="replace") if caminho.exists() else ""
        secao = padrao.search(texto)
        linhas += [l for l in (secao.group(1).splitlines() if secao else []) if l.strip()]
    return linhas


def vermelho_alheio_declarado(pasta: Path, slug: str | None) -> tuple[list[tuple[str, str]], list[str]]:
    """[(teste, trecho da mensagem)] da seção "Vermelho alheio"; sem `decisão` e sem evidência de HEAD não vale.

    Linha: `Ns.Classe.Teste` — falha idêntica no HEAD <sha>: "trecho da mensagem" — decisão: quem data.
    Com o trecho, só a MESMA falha é alheia: se a mensagem mudou, o teste voltou a ser da unidade."""
    declarados, avisos = [], []
    for linha in _linhas_da_secao(pasta, slug, SECAO_VERMELHO):
        nome = RE_NOME_CRASE.search(linha)
        if not nome:
            continue
        minuscula = linha.lower()
        if "decis" not in minuscula or not ("head" in minuscula or "evid" in minuscula):
            avisos.append("vermelho alheio ignorado, sem decisão humana ou sem a evidência da falha no HEAD de origem: "
                          + linha.strip())
            continue
        trecho = RE_TRECHO_ASPAS.search(linha)
        declarados.append((nome.group(1).strip(), trecho.group(1).strip() if trecho else ""))
    return declarados, avisos


def infra_declarada(pasta: Path, slug: str | None, config: dict) -> tuple[list[str], list[re.Pattern], list[str]]:
    """(nomes de teste que exigem infraestrutura, sinais na mensagem, avisos).

    Nomes: `validacao.json` → `exige_infraestrutura.testes` (dono humano) e a seção "Testes que exigem
    infraestrutura" do trabalho (com `decisão`). Sinais: os de banco/rede/contêiner de SINAIS_INFRA mais
    `exige_infraestrutura.sinais`; `"sinais_padrao": false` deixa só os do repositório."""
    bloco = config.get("exige_infraestrutura") or {}
    nomes, avisos = list(bloco.get("testes") or []), []
    for linha in _linhas_da_secao(pasta, slug, SECAO_INFRA):
        nome = RE_NOME_CRASE.search(linha)
        if not nome:
            continue
        if "decis" not in linha.lower():
            avisos.append("teste de infraestrutura ignorado, sem decisão humana registrada: " + linha.strip())
            continue
        nomes.append(nome.group(1).strip())
    sinais = list(SINAIS_INFRA) if bloco.get("sinais_padrao", True) else []
    sinais += list(bloco.get("sinais") or [])
    return nomes, [re.compile(s, re.IGNORECASE) for s in sinais], avisos


def _nome_do_teste(titulo: str) -> str:
    return titulo.split(": ", 1)[0].strip()


def _casa_nome(padrao: str, nome: str) -> bool:
    from fnmatch import fnmatchcase
    return fnmatchcase(nome.lower(), padrao.lower()) if "*" in padrao else padrao.lower() in nome.lower()


def classificar_falhas(falhas: list[dict], alheios: list[tuple[str, str]], nomes_infra: list[str],
                       sinais: list[re.Pattern]) -> tuple[list[dict], list[dict], list[dict]]:
    """(reprovam, não executados por exigir infraestrutura, vermelho alheio declarado).

    Vermelho alheio vem primeiro e é exato; infraestrutura casa por nome declarado ou por sinal na mensagem."""
    reais, infra, alheias = [], [], []
    for falha in falhas:
        titulo = falha.get("titulo", "")
        nome = _nome_do_teste(titulo)
        if any(_casa_nome(n, nome) and (not t or t.lower() in titulo.lower()) for n, t in alheios):
            alheias.append(falha)
        elif any(_casa_nome(n, nome) for n in nomes_infra) or any(s.search(titulo) for s in sinais):
            infra.append(falha)
        else:
            reais.append(falha)
    return reais, infra, alheias


def _frame_do_repo(pares, base: Path) -> dict | None:
    """Primeiro frame (arquivo, linha) da pilha que é código do repositório, não framework nem node_modules."""
    for arq, lin in pares:
        if not arq or "node_modules" in arq:
            continue
        caminho = resolver(arq.strip(), base)
        if caminho.exists():
            return {"arquivo": caminho, "linha": int(lin)}
    return None


def cobertura_por_arquivo(xmls: list[Path], base: Path) -> dict[Path, dict]:
    """Cobertura (formato cobertura) agregada por arquivo, de todos os relatórios."""
    linhas: dict[Path, dict[int, int]] = defaultdict(dict)
    ramos: dict[Path, dict[int, tuple[int, int]]] = defaultdict(dict)
    for xml in xmls:
        raiz = ET.parse(xml).getroot()
        fontes = [Path(s.text.strip()) for s in raiz.iter("source") if s.text and s.text.strip()]
        for classe in raiz.iter("class"):
            nome = classe.get("filename") or ""
            caminho = Path(nome)
            if not caminho.is_absolute():
                candidatos = [f / nome for f in fontes] + [base / nome]
                caminho = next((c for c in candidatos if c.exists()), base / nome)
            caminho = caminho.resolve()
            for linha in classe.iter("line"):
                numero, hits = int(linha.get("number")), int(linha.get("hits", "0"))
                linhas[caminho][numero] = max(linhas[caminho].get(numero, 0), hits)
                cond = linha.get("condition-coverage")
                if cond:
                    m = re.search(r"\((\d+)/(\d+)\)", cond)
                    if m:
                        coberto, total = int(m.group(1)), int(m.group(2))
                        antigo = ramos[caminho].get(numero, (0, total))
                        ramos[caminho][numero] = (max(antigo[0], coberto), total)
    resultado = {}
    for caminho, mapa in linhas.items():
        cobertas = sum(1 for h in mapa.values() if h > 0)
        r_cob = sum(c for c, _ in ramos[caminho].values())
        r_tot = sum(t for _, t in ramos[caminho].values())
        resultado[caminho] = {
            "linhas": 100.0 * cobertas / len(mapa) if mapa else 100.0,
            "ramos": (100.0 * r_cob / r_tot) if r_tot else None,
            "descobertas": sorted(n for n, h in mapa.items() if h == 0),
        }
    return resultado


# ---------------------------------------------------------------- utilitários de texto
def resolver(caminho: str, base: Path) -> Path:
    p = Path(caminho.replace("\\", "/"))
    return (p if p.is_absolute() else base / p).resolve()


def primeira_linha(texto: str) -> str:
    for linha in (texto or "").splitlines():
        if linha.strip():
            return linha.strip()[:300]
    return ""


def limpar_ansi(texto: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", texto or "")


def trecho(caminho: Path, linha: int, contexto: int = CONTEXTO) -> str:
    try:
        todas = caminho.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return ""
    ini, fim = max(1, linha - contexto), min(len(todas), linha + contexto)
    return "\n".join(f"  {'>' if n == linha else ' '} {n:>5} | {todas[n - 1]}" for n in range(ini, fim + 1))


def faixas(numeros: list[int]) -> str:
    if not numeros:
        return ""
    partes, ini, ant = [], numeros[0], numeros[0]
    for n in numeros[1:] + [None]:
        if n is not None and n == ant + 1:
            ant = n
            continue
        partes.append(f"{ini}" if ini == ant else f"{ini}-{ant}")
        if n is not None:
            ini = ant = n
    return ", ".join(partes[:12]) + (" …" if len(partes) > 12 else "")


def rel(caminho: Path, base: Path) -> str:
    try:
        return caminho.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return caminho.as_posix()


def relatorio_erros(titulo: str, erros: list[dict], base: Path) -> list[str]:
    L = [f"## {titulo} ({len(erros)}) — corrija TODOS nesta rodada; o trecho já está aqui, não reabra o arquivo inteiro"]
    for e in erros[:MAX_ERROS]:
        if e.get("arquivo"):
            L.append(f"- {rel(e['arquivo'], base)}:{e['linha']}: {e['titulo']}")
            bloco = trecho(e["arquivo"], e["linha"])
            if bloco:
                L.append(bloco)
        else:
            L.append(f"- {e['titulo']}")
    if len(erros) > MAX_ERROS:
        L.append(f"… e mais {len(erros) - MAX_ERROS} erro(s) do mesmo tipo")
    return L


# ---------------------------------------------------------------- pilhas
def detectar_pilha(raiz: Path, autorizados: list[str], config: dict) -> str:
    if config.get("pilha"):
        return config["pilha"]
    extensoes = {Path(a).suffix.lower() for a in autorizados}
    if extensoes & {".cs", ".csproj"} or (not extensoes and (list(raiz.glob("*.sln")) or list(raiz.glob("*.slnx")))):
        return "dotnet"
    if extensoes & {".ts", ".tsx", ".js", ".jsx", ".html"} or (raiz / "package.json").exists():
        return "nx" if (raiz / "nx.json").exists() else "jest"
    raise Ambiente("não reconheci a pilha (nem .NET nem Jest/Nx); fixe 'pilha' em .harness/validacao.json")


def alvo_dotnet(raiz: Path, config: dict) -> str:
    if config.get("solucao"):
        return config["solucao"]
    solucoes = sorted(raiz.glob("*.sln")) + sorted(raiz.glob("*.slnx"))
    if len(solucoes) == 1:
        return solucoes[0].name
    raise Ambiente(f"{len(solucoes)} soluções na raiz; fixe 'solucao' em .harness/validacao.json")


def projeto_nx(autorizados: list[str], config: dict) -> str:
    if config.get("projeto_nx"):
        return config["projeto_nx"]
    projetos = {m.group(2) for a in autorizados if (m := re.match(r"^(apps|libs)/([^/]+)/", a.replace("\\", "/")))}
    if len(projetos) == 1:
        return projetos.pop()
    raise Ambiente("não deu para deduzir o projeto Nx pelos arquivos autorizados; fixe 'projeto_nx' em .harness/validacao.json")


def checar_ambiente(raiz: Path, pilha: str, autorizados: list[str], config: dict) -> None:
    """O que impede a validação de rodar falha antes de a rodada contar: ambiente não é tentativa do agente."""
    comando = "dotnet" if pilha == "dotnet" else "npx"
    if not shutil.which(comando):
        raise Ambiente(f"comando não encontrado no PATH: {comando}")
    if pilha == "dotnet":
        alvo_dotnet(raiz, config)
    else:
        _tsconfig_e_projeto(raiz, pilha, autorizados, config)
        if pilha == "nx" and not configs_jest(raiz, autorizados, config):
            raise Ambiente("nenhum jest.config acima dos arquivos autorizados; fixe 'jest_config' em .harness/validacao.json")


RE_PROJETO_NA_SOLUCAO = re.compile(r'"([^"]+\.(?:cs|fs|vb)proj)"|Path="([^"]+\.(?:cs|fs|vb)proj)"')


def projetos_da_solucao(raiz: Path, solucao: str) -> set[Path]:
    caminho = raiz / solucao
    try:
        texto = caminho.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return set()
    return {(caminho.parent / (m.group(1) or m.group(2)).replace("\\", "/")).resolve()
            for m in RE_PROJETO_NA_SOLUCAO.finditer(texto)}


def projetos_fora_da_solucao(raiz: Path, solucao: str, autorizados: list[str]) -> tuple[list[Path], list[str]]:
    """(projetos dos .cs da lista que a solução não compila, .cs da lista que nenhum projeto compila).

    Projeto de teste fora da .sln não era compilado pelo build da solução, e o `dotnet test --no-build`
    rodava o binário de antes da alteração: arquivo de teste com CS1061 dava verde (D11)."""
    na_solucao, fora, orfaos = projetos_da_solucao(raiz, solucao), [], []
    for rel in autorizados:
        if not rel.endswith(".cs") or not (raiz / rel).is_file():
            continue
        projeto = projeto_de_teste(raiz, rel)  # o .csproj mais próximo acima, de teste ou não
        if projeto is None:
            orfaos.append(rel)
        elif projeto.resolve() not in na_solucao and projeto not in fora:
            fora.append(projeto)
    return fora, orfaos


def build_dotnet(raiz: Path, config: dict, autorizados: list[str] | None = None) -> list[dict]:
    """Erros de compilação da solução e dos projetos da lista que ela não inclui e, sem erro, aviso de AOT/trimming
    em arquivo da lista; lista vazia = build ok."""
    solucao = alvo_dotnet(raiz, config)
    fora, orfaos = projetos_fora_da_solucao(raiz, solucao, autorizados or [])
    erros = [{"arquivo": resolver(rel, raiz), "linha": 1,
              "titulo": f"{rel} não pertence a nenhum projeto (.csproj acima dele): não compila em lugar nenhum — "
                        "mova para a pasta do projeto ou corrija a lista"} for rel in orfaos]
    for alvo in [solucao, *(str(p.relative_to(raiz.resolve())) for p in (x.resolve() for x in fora))]:
        codigo, saida = rodar(["dotnet", "build", alvo, "-nologo", "-v", "q", "-clp:ErrorsOnly;NoSummary"], raiz)
        if codigo != 0:
            erros += erros_de_build(saida, raiz) or [
                {"titulo": f"build de {alvo} falhou sem erro reconhecível — cauda do console:\n" + cauda(saida)}]
    vistos, unicos = set(), []
    for erro in erros:  # o projeto fora da solução recompila o que ela já acusou
        chave = (str(erro.get("arquivo")), erro.get("linha"), erro["titulo"])
        if chave not in vistos:
            vistos.add(chave)
            unicos.append(erro)
    return unicos or avisos_aot_nos_tocados(raiz, autorizados or [])


# As mesmas propriedades da seção 0 do arquitetura.md: com qualquer uma em true no projeto, o analisador de AOT/trimming
# roda no build, e o aviso dele aponta onde o binário publicado pode quebrar (o do JSON derrubou o nativo, provado).
PROPRIEDADES_AOT = ("PublishAot", "IsAotCompatible", "PublishTrimmed", "IsTrimmable", "EnableAotAnalyzer", "EnableTrimAnalyzer")


def analisador_aot_ligado(projeto: Path, raiz: Path) -> bool:
    """O .csproj ou o Directory.Build.props mais próximo acima dele liga o analisador (o .csproj manda)."""
    textos = [projeto.read_text(encoding="utf-8", errors="replace")]
    for pasta in [projeto.parent, *projeto.parent.parents]:
        if (pasta / "Directory.Build.props").is_file():
            textos.append((pasta / "Directory.Build.props").read_text(encoding="utf-8", errors="replace"))
            break
        if pasta == raiz:
            break
    for nome in PROPRIEDADES_AOT:
        achados = (re.search(rf"<{nome}(?:\s[^>]*)?>\s*([^<]*?)\s*</{nome}>", texto) for texto in textos)
        if next((m.group(1) for m in achados if m), "").lower() == "true":
            return True
    return False


def avisos_aot_nos_tocados(raiz: Path, autorizados: list[str]) -> list[dict]:
    """Aviso IL2xxx/IL3xxx num arquivo da lista, em projeto com o analisador ligado; o do arquivo intocado fica de fora.
    Recompila só esse projeto: o build incremental sem mudança não repete aviso nenhum (provado)."""
    raiz = raiz.resolve()
    tocados = {resolver(rel, raiz) for rel in autorizados if rel.endswith(".cs")}
    projetos = []
    for rel in sorted(autorizados):
        projeto = projeto_de_teste(raiz, rel) if rel.endswith(".cs") and (raiz / rel).is_file() else None
        if projeto and projeto not in projetos and analisador_aot_ligado(projeto, raiz):
            projetos.append(projeto)
    avisos, vistos = [], set()
    for projeto in projetos:
        codigo, saida = rodar(["dotnet", "build", str(projeto.relative_to(raiz)), "-nologo", "-v", "q", "--no-incremental",
                               "--no-dependencies", "-clp:NoSummary"], raiz)
        if codigo != 0:
            avisos.append({"titulo": f"recompilação de {projeto.relative_to(raiz)} para ler os avisos de AOT falhou — "
                                     "cauda do console:\n" + cauda(saida)})
        for m in RE_AVISO_IL.finditer(saida):
            arquivo, chave = resolver(m["arq"].strip(), raiz), (m["arq"].strip(), m["lin"], m["cod"])
            if arquivo in tocados and chave not in vistos:
                vistos.add(chave)
                avisos.append({"arquivo": arquivo, "linha": int(m["lin"]),
                               "titulo": f"{m['cod']} (AOT/trimming): {m['msg'].strip().split('. ')[0]} — pode quebrar "
                                         "no binário publicado (com JSON, quebrou: provado); conserte sem reflexão "
                                         "(JsonSerializerContext, tipo conhecido na compilação) em vez de suprimir: "
                                         "harness_exemplo api-aot"})
    return avisos


def testes_dotnet(raiz: Path, config: dict, tmp: Path, cobertura: bool):
    """(falhas, total de testes, relatórios de cobertura)."""
    resultados = tmp / "completo"  # separado do direcionado: o .trx de um não pode contar no outro
    comando = ["dotnet", "test", alvo_dotnet(raiz, config), "--no-build", "-nologo", "-v", "q",
               "--logger", "trx;LogFileName=resultado.trx", "--results-directory", str(resultados)]
    if cobertura:
        comando += ["--collect", "XPlat Code Coverage"]
    codigo, saida = rodar(comando, raiz)
    falhas, total = falhas_trx(resultados, raiz)
    if codigo != 0 and not falhas:
        falhas = [{"titulo": "dotnet test falhou sem teste reprovado reconhecível — cauda do console:\n" + cauda(saida)}]
    return falhas, total, (sorted(resultados.rglob("coverage.cobertura.xml")) if cobertura else None)


def _tsconfig_e_projeto(raiz: Path, pilha: str, autorizados: list[str], config: dict) -> tuple[str | None, str | None]:
    tsconfig, projeto = config.get("tsconfig"), None
    if pilha == "nx":
        projeto = projeto_nx(autorizados, config)
        if not tsconfig:
            for candidato in (f"apps/{projeto}/tsconfig.app.json", f"libs/{projeto}/tsconfig.lib.json",
                              f"apps/{projeto}/tsconfig.json", f"libs/{projeto}/tsconfig.json"):
                if (raiz / candidato).exists():
                    tsconfig = candidato
                    break
    return tsconfig or ("tsconfig.json" if (raiz / "tsconfig.json").exists() else None), projeto


def build_js(raiz: Path, pilha: str, autorizados: list[str], config: dict) -> list[dict]:
    tsconfig, _ = _tsconfig_e_projeto(raiz, pilha, autorizados, config)
    if not tsconfig:
        return []
    codigo, saida = rodar(["npx", "tsc", "--noEmit", "--pretty", "false", "-p", tsconfig], raiz)
    if codigo == 0:
        return []
    return erros_de_build(saida, raiz) or [{"titulo": "tsc falhou sem erro reconhecível — cauda:\n" + cauda(saida)}]


CONFIGS_JEST = ("jest.config.ts", "jest.config.js", "jest.config.cjs", "jest.config.mjs", "jest.config.cts")


def configs_jest(raiz: Path, autorizados: list[str], config: dict) -> list[str]:
    """jest.config do projeto de cada arquivo autorizado: o mais próximo acima dele, sem sair da raiz."""
    if config.get("jest_config"):
        return [config["jest_config"]]
    raiz, achados = raiz.resolve(), []
    for rel in autorizados:
        pasta = (raiz / rel).resolve().parent
        while pasta != raiz and raiz in pasta.parents:
            arquivo = next((pasta / n for n in CONFIGS_JEST if (pasta / n).is_file()), None)
            if arquivo:
                achados.append(arquivo.relative_to(raiz).as_posix())
                break
            pasta = pasta.parent
    return list(dict.fromkeys(achados))


def testes_js(raiz: Path, pilha: str, autorizados: list[str], config: dict, tmp: Path, cobertura: bool):
    # Nx: o Jest direto com o jest.config do projeto, não `nx test`. O executor @nx/jest:jest junta
    # --coverageDirectory com a raiz do workspace (no Linux grava dentro do repo; no Windows vira
    # "C:\\Repo\\C:\\Users\\...") e o relatório nunca chegava à pasta temporária. O jest.config é o mesmo
    # que o executor, o plugin inferido e o jest-preset-angular usam.
    configs = configs_jest(raiz, autorizados, config) if pilha == "nx" else [None]
    if not configs:
        raise Ambiente("nenhum jest.config acima dos arquivos autorizados; fixe 'jest_config' em .harness/validacao.json")
    falhas, total, xmls = [], 0, []
    for indice, jest_config in enumerate(configs):
        pasta = tmp / f"jest-{indice}"
        saida_json = pasta / "jest.json"
        opcoes = ["--json", f"--outputFile={saida_json}", "--ci"]
        if jest_config:
            opcoes += ["--config", jest_config]
        if cobertura:
            # coverageThreshold do projeto faria o Jest sair com erro sem teste reprovado; a meta é do validador
            opcoes += ["--coverage", "--coverageReporters=cobertura", f"--coverageDirectory={pasta / 'cobertura'}",
                       "--coverageThreshold={}"]
        codigo, saida = rodar(["npx", "jest", *opcoes], raiz)
        if not saida_json.exists():
            return [{"titulo": "o runner não gerou o relatório JSON — cauda do console:\n" + cauda(saida)}], total, None
        achadas, executados = falhas_jest(saida_json, raiz)
        if not achadas and codigo != 0:
            achadas = [{"titulo": "o runner saiu com erro sem teste reprovado — cauda:\n" + cauda(saida)}]
        falhas += achadas
        total += executados
        xmls += sorted(pasta.rglob("cobertura-coverage.xml")) + sorted(pasta.rglob("coverage.cobertura.xml"))
    return falhas, total, (xmls if cobertura else None)


# ---------------------------------------------------------------- testes direcionados (antes da bateria completa)
def projeto_de_teste(raiz: Path, rel: str) -> Path | None:
    """O .csproj mais próximo acima do arquivo de teste, sem sair da raiz."""
    raiz = raiz.resolve()
    pasta = (raiz / rel).resolve().parent
    while pasta == raiz or raiz in pasta.parents:
        projetos = sorted(pasta.glob("*.csproj"))
        if projetos:
            return projetos[0]
        pasta = pasta.parent
    return None


RE_NAMESPACE_CS = re.compile(r"^\s*namespace\s+([\w.]+)", re.MULTILINE)
RE_CLASSE_CS = re.compile(r"^\s*(?:(?:public|internal|sealed|partial|static|abstract|file)\s+)*"
                          r"(?:class\s+|record\s+(?:class\s+)?)(?!struct\b)(\w+)", re.MULTILINE)


def classes_de_teste(raiz: Path, rel: str) -> list[str]:
    """Nome qualificado (namespace.Classe) de cada classe de topo do arquivo de teste.

    Sem tree-sitter no Python que roda o validador, cai numa leitura por expressão regular:
    pega a mais (classe aninhada), nunca a menos, e o filtro `~` aguenta isso."""
    texto = (raiz / rel).read_text(encoding="utf-8-sig", errors="replace")
    estrutura_codigo = _estrutura()
    try:
        medida = estrutura_codigo.medir(texto, "cs")
    except estrutura_codigo.SemParser:
        namespace = RE_NAMESPACE_CS.search(texto)
        return [f"{namespace.group(1)}.{c}" if namespace else c for c in dict.fromkeys(RE_CLASSE_CS.findall(texto))]
    return [f"{t['namespace']}.{t['nome']}" if t["namespace"] else t["nome"]
            for t in medida["tipos"] if t["topo"] and t["kind"] in ("class_declaration", "record_declaration")]


def alvos_dotnet(raiz: Path, testes: list[str]) -> dict[Path, list[str]]:
    """{projeto de teste: [classes]} dos arquivos de teste autorizados."""
    alvos: dict[Path, list[str]] = {}
    for rel in testes:
        if not rel.endswith(".cs") or not (raiz / rel).is_file():
            continue
        projeto, classes = projeto_de_teste(raiz, rel), classes_de_teste(raiz, rel)
        if projeto and classes:
            alvos.setdefault(projeto, [])
            alvos[projeto] += [c for c in classes if c not in alvos[projeto]]
    return alvos


def direcionados_dotnet(raiz: Path, alvos: dict[Path, list[str]], tmp: Path) -> tuple[list[dict], int]:
    falhas, total = [], 0
    for indice, (projeto, classes) in enumerate(alvos.items()):
        resultados = tmp / "direcionado" / str(indice)
        # `Ns.Classe.` pega os métodos e as teorias; `Ns.Classe+` as classes aninhadas; nenhum casa Ns.ClasseOutra
        filtro = "|".join(f"FullyQualifiedName~{c}.|FullyQualifiedName~{c}+" for c in classes)
        codigo, saida = rodar(["dotnet", "test", str(projeto), "--no-build", "-nologo", "-v", "q", "--filter", filtro,
                               "--logger", "trx;LogFileName=direcionado.trx", "--results-directory", str(resultados)], raiz)
        achadas, executados = falhas_trx(resultados, raiz)
        if codigo != 0 and not achadas:
            achadas = [{"titulo": f"dotnet test de {projeto.name} falhou sem teste reprovado reconhecível — cauda:\n"
                                  + cauda(saida)}]
        falhas, total = falhas + achadas, total + executados
    return falhas, total


def direcionados_jest(raiz: Path, testes: list[str], tmp: Path) -> tuple[list[dict], int]:
    pasta = tmp / "direcionado"
    pasta.mkdir(parents=True, exist_ok=True)
    saida_json = pasta / "jest.json"
    # --runTestsByPath: caminho exato, não expressão regular (`[`, `(` e `+` em nome de pasta casariam errado)
    codigo, saida = rodar(["npx", "jest", "--json", f"--outputFile={saida_json}", "--ci", "--runTestsByPath", *testes],
                          raiz)
    if not saida_json.exists():
        return [{"titulo": "o jest não gerou o relatório JSON — cauda do console:\n" + cauda(saida)}], 0
    falhas, total = falhas_jest(saida_json, raiz)
    if not falhas and codigo != 0:
        falhas = [{"titulo": "o jest saiu com erro sem teste reprovado — cauda:\n" + cauda(saida)}]
    return falhas, total


def testes_direcionados(raiz: Path, pilha: str, testes: list[str], config: dict,
                        tmp: Path) -> tuple[list[dict], int, str] | None:
    """(falhas, executados, descrição) só dos testes da lista; None quando não há o que direcionar."""
    if config.get("testes_direcionados") is False or not testes:
        return None
    if pilha == "dotnet":
        alvos = alvos_dotnet(raiz, testes)
        if not alvos:
            return None
        falhas, total = direcionados_dotnet(raiz, alvos, tmp)
        classes = sum(len(c) for c in alvos.values())
        return falhas, total, f"{len(alvos)} projeto(s), {classes} classe(s)"
    if pilha == "jest":
        specs = [t for t in testes if Path(t).suffix.lower() in (".ts", ".tsx", ".js", ".jsx")]
        if not specs:
            return None
        falhas, total = direcionados_jest(raiz, specs, tmp)
        return falhas, total, f"{len(specs)} arquivo(s)"
    return None


# ---------------------------------------------------------------- estrutura (Clean Architecture, SOLID, YAGNI, DRY)
def _estrutura():
    try:
        import estrutura_codigo
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import estrutura_codigo
    return estrutura_codigo

def _consultas():
    _estrutura()
    try:
        import consultas_codigo
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import consultas_codigo
    return consultas_codigo


def _regras():
    _estrutura()  # põe a pasta do núcleo no sys.path quando precisa
    try:
        import regras_codigo
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import regras_codigo
    return regras_codigo


def intocado_no_head(raiz: Path, rel: str) -> bool:
    alvo = resolver(rel, raiz)
    if not alvo.exists():
        return True
    anterior = versao_no_head(raiz, rel)
    return anterior is not None and anterior == alvo.read_text(encoding="utf-8-sig", errors="replace")


def versao_no_head(raiz: Path, rel: str) -> str | None:
    """Conteúdo do arquivo no HEAD, sem BOM; None = arquivo novo."""
    r = subprocess.run(["git", "show", f"HEAD:{rel.replace(chr(92), '/')}"], cwd=raiz, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return r.stdout.removeprefix("\ufeff") if r.returncode == 0 else None


def padroes_gerados(config: dict) -> list[str] | None:
    """`gerados` de validacao.json (lista de globs) substitui a lista padrão; ausente, vale a padrão."""
    valor = config.get("gerados")
    return list(valor) if isinstance(valor, list) else None


def e_gerado(raiz: Path, rel: str, config: dict) -> bool:
    try:
        texto = resolver(rel, raiz).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        texto = ""
    return _estrutura().gerado(rel, texto, padroes_gerados(config))


def nos_do_catalogo(pasta: Path) -> list[dict] | None:
    """Métodos de produção do catálogo, para o DRY; None quando não há catálogo."""
    caminho = pasta / "catalogo.json"
    if not caminho.exists():
        return None
    try:
        nos = json.loads(caminho.read_text(encoding="utf-8")).get("nos", [])
    except (json.JSONDecodeError, OSError):
        return None
    config = carregar_config(pasta) if (pasta / "validacao.json").exists() else {}
    gerado = _estrutura().gerado
    return [n for n in nos if n.get("kind") == "metodo"
            and not RE_TESTE.search((n.get("arquivo") or "").replace("\\", "/"))
            and not gerado(n.get("arquivo") or "", None, padroes_gerados(config))]


def etapa_estrutura(raiz: Path, producao: list[str], config: dict,
                    excecoes: dict[str, set[str]] | None = None,
                    testes: list[str] | None = None) -> tuple[list[dict], list[str]]:
    """Violações de estrutura nos arquivos de produção autorizados, e as notas do que foi avaliado como. Nos testes
    autorizados, só as regras de arquitetura de detector de teste (mock que prova o impossível)."""
    if config.get("estrutura") is False:
        return [], ["estrutura: desligada em validacao.json"]
    estrutura_codigo = _estrutura()
    if subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=raiz, capture_output=True).returncode != 0:
        return [], ["estrutura: não avaliada (sem git não dá para separar arquivo novo, tocado e intocado)"]
    limites = dict(config.get("estrutura")) if isinstance(config.get("estrutura"), dict) else {}
    if "papeis" in config and "papeis" not in limites:  # papel no topo do validacao.json também vale
        limites["papeis"] = config["papeis"]
    excecoes = excecoes or {}
    normalizar = lambda c: c.replace("\\", "/")
    adiadas = {normalizar(c) for c in excecoes.get("reforma-adiada", set())}
    isentos_dry = {normalizar(c) for c in excecoes.get("dry-coincidente", set())}
    reformar_repo = estrutura_codigo.reformar_por_padrao(limites)
    violacoes, entregas, reforma, nao_piora = [], [], [], []
    try:
        regras_codigo = _regras()
        regras_ativas = regras_codigo.regras(raiz / ".harness")
    except ImportError:  # instalação incompleta: a régua segue, as regras ficam de fora e o relatório diz
        regras_codigo, regras_ativas = None, []
    cfg_regras = regras_codigo.config_regras(config, raiz) if regras_codigo else {}
    tipos_solucao = regras_codigo.tipos_do_catalogo(raiz / ".harness") if regras_ativas else None
    adiadas_regra = {tipo.split(":", 1)[1]: {normalizar(c) for c in caminhos}
                     for tipo, caminhos in excecoes.items() if tipo.startswith("regra-adiada:")}
    regras_nao_piora: list[str] = []
    regime_mantidas: list[str] = []
    de_teste = set(getattr(regras_codigo, "DETECTORES_DE_TESTE", ())) if regras_codigo else set()
    por_id = {r["id"]: r for r in regras_ativas}

    def medir_regras(rel: str, alvo: Path, atual: str, anterior: str | None, lista: list[dict]) -> None:
        """Regras de arquitetura decididas pelo humano: novo ou tocado, o arquivo inteiro; regime não piora e regra
        adiada só não podem aumentar as ocorrências."""
        nonlocal violacoes
        por_regra = regras_codigo.violacoes(atual, rel, lista, cfg_regras, tipos_solucao) if lista else {}
        com_regime = anterior is not None and any(r.get("regime") == "nao-piora" for r in lista)
        antes_por_regra = (regras_codigo.violacoes(anterior, rel, lista, cfg_regras, tipos_solucao)
                           if por_regra and anterior is not None and (
                               com_regime or any(normalizar(rel) in a for a in adiadas_regra.values()))
                           else {})
        for id_regra, ocorrencias in por_regra.items():
            regra = por_id[id_regra]
            adiada = normalizar(rel) in adiadas_regra.get(id_regra, set())
            if adiada or (anterior is not None and regra.get("regime") == "nao-piora"):
                antes_n = len(antes_por_regra.get(id_regra, []))
                if adiada:
                    regras_nao_piora.append(f"{rel} ({id_regra})")
                else:
                    regime_mantidas.append(f"{rel} ({id_regra}: {min(antes_n, len(ocorrencias))})")
                if len(ocorrencias) > antes_n:
                    motivo = "adiada por decisão humana" if adiada else "em regime não piora"
                    violacoes.append({"arquivo": alvo, "linha": ocorrencias[-1][0],
                                      "titulo": f"regra {id_regra} {motivo} piorou: {antes_n} → "
                                                f"{len(ocorrencias)} ocorrência(s) ({regra['titulo']}) — conserto: "
                                                f"{regra['conserto']}"})
                continue
            violacoes += [{"arquivo": alvo, "linha": linha,
                           "titulo": f"regra {id_regra} ({regra['titulo']}): {trecho} — conserto: {regra['conserto']}"}
                          for linha, trecho in ocorrencias]

    regras_de_producao = [r for r in regras_ativas if r.get("detector") not in de_teste]
    regras_de_teste = [r for r in regras_ativas if r.get("detector") in de_teste]
    testes_medidos = 0
    try:
        for rel in producao:
            alvo = resolver(rel, raiz)
            linguagem = estrutura_codigo.linguagem_de(rel)
            if not alvo.exists() or not linguagem:
                continue
            atual = alvo.read_text(encoding="utf-8-sig", errors="replace")
            anterior = versao_no_head(raiz, rel)
            if estrutura_codigo.intocado(atual, anterior):
                continue
            reformar = reformar_repo and normalizar(rel) not in adiadas
            if anterior is not None:
                (reforma if reformar else nao_piora).append(rel)
            agora = estrutura_codigo.medir(atual, linguagem)
            antes = estrutura_codigo.medir(anterior, linguagem) if anterior is not None else None
            achadas = estrutura_codigo.avaliar(rel, atual, anterior, limites, reformar=reformar,
                                               agora=agora, antes=antes)
            entregas.append({"rel": rel, "agora": agora, "antes": antes, "reformar": reformar,
                             "isento": normalizar(rel) in isentos_dry})
            violacoes += [{"arquivo": alvo, "linha": v["linha"], "titulo": v["titulo"]} for v in achadas]
            medir_regras(rel, alvo, atual, anterior, regras_de_producao)
        for rel in (testes or []) if regras_de_teste else []:
            alvo = resolver(rel, raiz)
            if not rel.lower().endswith(".cs") or not alvo.exists():
                continue
            atual = alvo.read_text(encoding="utf-8-sig", errors="replace")
            anterior = versao_no_head(raiz, rel)
            if estrutura_codigo.intocado(atual, anterior):
                continue
            testes_medidos += 1
            medir_regras(rel, alvo, atual, anterior, regras_de_teste)
    except estrutura_codigo.SemParser as exc:
        return [], [f"estrutura: não avaliada ({exc})"]
    notas = []
    catalogo = nos_do_catalogo(raiz / ".harness") if entregas else []
    try:
        duplicadas = estrutura_codigo.duplicacoes(entregas, catalogo or [], limites)
    except estrutura_codigo.SemForma as exc:
        duplicadas = []
        notas.append(f"DRY: não avaliado ({exc})")
    violacoes += [{"arquivo": resolver(v["arquivo_rel"], raiz), "linha": v["linha"], "titulo": v["titulo"]}
                  for v in duplicadas]
    if reforma:
        notas.append(f"reforma: {len(reforma)} arquivo(s) tocado(s) medido(s) pela régua inteira ({', '.join(reforma)})")
    if nao_piora:
        notas.append(f"não piora, por decisão humana: {', '.join(nao_piora)}")
    if isentos_dry:
        notas.append(f"DRY dispensado por decisão humana: {', '.join(sorted(isentos_dry))}")
    if regras_codigo is None:
        notas.append("regras de arquitetura: não medidas (regras_codigo.py ausente em .harness/ — reinstale o harness)")
    if regras_ativas and entregas:
        notas.append(f"regras de arquitetura: {len(regras_ativas)} ativa(s) medida(s) "
                     f"({', '.join(r['id'] for r in regras_ativas)})")
    if testes_medidos:
        notas.append(f"regras de teste ({', '.join(r['id'] for r in regras_de_teste)}): {testes_medidos} arquivo(s) de "
                     "teste novo(s) ou tocado(s) medido(s)")
    do_plano = regras_codigo.regras_do_plano(raiz / ".harness") if regras_codigo is not None and entregas else []
    if do_plano:
        notas.append(f"regras cobradas no plano, sem medição ({len(do_plano)}): {', '.join(r['id'] for r in do_plano)} — "
                     "o dossiê (Checagem da constituição) é quem as garante; confira antes de fechar")
    if regras_nao_piora:
        notas.append(f"regra adiada, não piora, por decisão humana: {', '.join(sorted(set(regras_nao_piora)))}")
    if regime_mantidas:
        notas.append(f"regra em regime não piora, ocorrências antigas mantidas (consertar é bem-vindo se for barato): "
                     f"{', '.join(sorted(set(regime_mantidas)))}")
    if catalogo is None:
        notas.append("DRY: sem catalogo.json, só entre os arquivos entregues")
    return violacoes, notas


# ---------------------------------------------------------------- segurança (a mudança não abre porta nem deixa trecho frágil)
SECAO_SEGURANCA = re.compile(r"^\s{0,3}#{1,2}\s*Seguran[cç]a\b.*?$(.*?)(?=^\s{0,3}#{1,2}\s|\Z)", re.IGNORECASE | re.MULTILINE | re.DOTALL)


def etapa_seguranca(raiz: Path, config: dict, tocados: list[str], excecoes: dict[str, set[str]] | None = None
                    ) -> tuple[list[dict], list[dict], list[str]]:
    """(reprovam, a confirmar, notas). O repositório é comparado com o último commit: falha nova reprova; antiga, alta ou
    crítica, reprova no arquivo tocado, a não ser que o humano a adie (`regra-adiada:<id>` nas Exceções estruturais)."""
    if config.get("seguranca") is False:
        return [], [], ["segurança: desligada em validacao.json"]
    try:
        import seguranca
        from fragilidades import REGRAS, ROTULO
    except (ImportError, SyntaxError) as exc:
        return [], [], [f"segurança: não conferida ({exc}); rode `pip install -r .harness/requirements.txt` ou reinstale o harness"]
    normalizar = lambda c: c.replace("\\", "/")
    adiadas = {tipo.split(":", 1)[1]: {normalizar(c) for c in caminhos} for tipo, caminhos in (excecoes or {}).items() if tipo.startswith("regra-adiada:")}
    try:  # antes de comparar: a lista de hoje vale para os dois lados da comparação
        aviso = seguranca.aviso_do_dia(raiz)
        exploradas = [f"não reprova, mas conte ao humano: {aviso}"] if aviso else []
    except Exception as exc:
        exploradas = [f"falhas exploradas: não conferidas ({exc.__class__.__name__}: {exc})"]
    try:
        c = seguranca.conferir_mudanca(raiz, {normalizar(t) for t in tocados})
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return [], [], exploradas + [f"segurança: não conferida ({exc.__class__.__name__}: {exc})"]

    def item(a, antiga: bool) -> dict:
        regra = REGRAS[a.regra]
        return {"arquivo": raiz / a.arquivo, "linha": a.linha, "chave": a.chave, "regra": a.regra, "titulo":
                f"{ROTULO[a.gravidade]} {regra.titulo} [{a.regra}, {regra.cwe}]{' — já existia neste arquivo' if antiga else ''}: {a.detalhe or a.trecho}"
                + (f" Caminho: {' → '.join(a.caminho)}." if a.caminho else "") + f" Conserto: {regra.conserto}"
                + (f" Exemplo: harness_exemplo {regra.exemplo}." if regra.exemplo else "")}
    adiada = lambda a: a.arquivo in adiadas.get(a.regra, set())
    postas_de_lado = sorted({f"{a.arquivo} ({a.regra})" for a in c.novos + c.herdados if adiada(a)})
    notas = exploradas + c.notas + ([f"segurança adiada por decisão humana: {', '.join(postas_de_lado)}"] if postas_de_lado else [])
    if c.menores:
        notas.append(f"segurança, de menor gravidade: {'; '.join(f'{REGRAS[a.regra].titulo.lower()} em {a.arquivo}:{a.linha} ({a.trecho[:60]})' for a in c.menores[:6])}")
    return ([item(a, False) for a in c.novos if not adiada(a)] + [item(a, True) for a in c.herdados if not adiada(a)],
            [item(a, False) for a in c.a_confirmar if not adiada(a)], notas)


def conclusoes_de_seguranca(pasta: Path, slug: str | None, a_confirmar: list[dict]) -> dict[str, str]:
    """{chave: conclusão} do que foi respondido em `## Segurança`: uma linha por item, com o que prova a conclusão."""
    texto = "\n".join(m.group(1) for s in (slugs_da_validacao(pasta, slug) if slug else ()) if (arquivo := pasta / "trabalhos" / f"{s}.md").exists()
                      for m in SECAO_SEGURANCA.finditer(arquivo.read_text(encoding="utf-8", errors="replace")))
    return {i["chave"]: conclusao for i in a_confirmar for linha in texto.splitlines()
            if i["chave"] in linha and len(conclusao := linha.split(i["chave"], 1)[1].strip(" `:—-·")) >= 15}


# ---------------------------------------------------------------- consultas (N+1, sargabilidade, índice, verificadas)
SECAO_CONSULTAS = re.compile(r"^\s{0,3}#{1,2}\s*Consultas\b.*?$(.*?)(?=^\s{0,3}#{1,2}\s|\Z)",
                             re.MULTILINE | re.DOTALL | re.IGNORECASE)
ITENS_CONSULTA = (("índices usados (ou informados pelo humano)", r"[ií]ndice|index|\bPK\b|\bFK\b|\bUK\b|chave"),
                  ("prova de N+1 (teste de contagem 1×10)", r"N\+1|1\s*[x×]\s*10|contagem"),
                  ("SQL gerado (ToQueryString)", r"ToQueryString|SQL gerado|\bSELECT\b"),
                  ("LINQ × SQL bruto (medido)", r"LINQ.{0,80}(SQL|bruto|raw)|(SQL|bruto|raw).{0,80}LINQ|FromSql|SqlQuery|Dapper"))


def _catalogo_de_consultas(pasta: Path) -> tuple[dict, dict, bool, set[str] | None]:
    """(dbsets, índices conhecidos = catálogo + informados, catálogo tem índices, navegações de coleção — None em
    catálogo anterior à 2.14)."""
    consultas_codigo = _consultas()
    try:
        catalogo = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        catalogo = {}
    return (catalogo.get("dbsets") or {}, consultas_codigo.indices_conhecidos(catalogo, pasta),
            "indices" in catalogo, set(catalogo["colecoes"]) if "colecoes" in catalogo else None)


def etapa_consultas(raiz: Path, producao: list[str], excecoes: dict[str, set[str]] | None = None
                    ) -> tuple[list[dict], list[dict], list[dict], list[str]]:
    """(violações, pendentes de tunagem, registros para o fechamento, notas) das consultas criadas ou alteradas.

    Reprova (saída 6) o que é forma do código e se conserta nele: acesso a dado repetido por item (N+1) num método
    criado ou alterado, e filtro não-sargável numa consulta criada ou alterada. Fica pendente — e precisa do registro
    na seção `## Consultas` do trabalho — o que depende de índice: filtro sem índice que o abra, ou índice desconhecido
    (aí o agente pergunta ao humano FK, UK e índices). Consulta já verificada com os mesmos índices não volta."""
    try:
        consultas_codigo = _consultas()
    except ImportError:
        return [], [], [], ["consultas: não avaliadas (consultas_codigo.py ausente em .harness/ — reinstale o harness)"]
    pasta = raiz / ".harness"
    dbsets, conhecidos, com_indices, colecoes = _catalogo_de_consultas(pasta)
    try:
        fatos = _regras().fatos_do_repositorio(raiz)
    except ImportError:
        fatos = {}
    registro = consultas_codigo.verificadas(pasta)
    aceitas = {c.replace("\\", "/") for c in (excecoes or {}).get("consulta-aceita", set())}
    violacoes, pendentes, registros = [], [], []
    try:  # com a regra registrada, a etapa de estrutura já reprova; sem ela, a régua avisa
        medida_pela_regra = any(r.get("detector") == "chave-unica-sob-filtro" for r in _regras().regras(pasta))
    except ImportError:
        medida_pela_regra = False
    sob_filtro = None if medida_pela_regra else getattr(consultas_codigo, "chave_sob_filtro", None)
    avisos_chave: list[str] = []
    criadas = ja_verificadas = 0
    for rel in producao:
        if not rel.endswith(".cs"):
            continue
        alvo = resolver(rel, raiz)
        if not alvo.exists():
            continue
        atual = alvo.read_text(encoding="utf-8-sig", errors="replace")
        anterior = versao_no_head(raiz, rel)
        if anterior is not None and anterior == atual:
            continue
        aceita = rel.replace("\\", "/") in aceitas
        agora = consultas_codigo.consultas(atual, dbsets)
        alteradas = consultas_codigo.consultas_alteradas(agora, consultas_codigo.consultas(anterior, dbsets)
                                                         if anterior is not None else [])
        if not aceita:
            for linha, mensagem in consultas_codigo.n_mais_um(atual, consultas_codigo.metodos_alterados(atual, anterior),
                                                               dbsets):
                violacoes.append({"arquivo": alvo, "linha": linha, "titulo": mensagem})
        hashes_alteradas = {c["hash"] for c in alteradas}
        for consulta in agora:
            info = conhecidos.get(consulta["entidade"]) if consulta["entidade"] else None
            hash_indices = consultas_codigo.hash_indices(info)
            anterior_registro = registro.get((rel, consulta["hash"]))
            nova = consulta["hash"] in hashes_alteradas
            mudou_indice = (not nova and anterior_registro is not None and bool(hash_indices)
                            and anterior_registro.get("indices_hash") != hash_indices)
            if not nova and not mudou_indice:
                continue
            if nova and anterior_registro is not None and anterior_registro.get("indices_hash") == hash_indices:
                ja_verificadas += 1
                continue
            criadas += nova
            onde = f"{consulta['dono']}.{consulta['metodo']}".strip(".")
            if not aceita:
                for linha, trecho in consulta["nao_sargavel"]:
                    violacoes.append({"arquivo": alvo, "linha": linha,
                                      "titulo": f"filtro não-sargável em {onde}: {trecho} — o banco não usa o índice; "
                                                "compare com a coluna pura (normalize o valor, não a coluna; StartsWith "
                                                "no lugar de Contains; intervalo de datas no lugar de .Year)"})
                formas_caras = getattr(consultas_codigo, "formas_caras", None)
                for mensagem in (formas_caras(consulta, colecoes, fatos) if formas_caras else []):
                    violacoes.append({"arquivo": alvo, "linha": consulta["linha"], "titulo": mensagem})
            aviso = sob_filtro(consulta, conhecidos) if sob_filtro and not aceita else None
            if aviso:
                avisos_chave.append(f"{rel}:{consulta['linha']} ({onde}): {aviso}")
            achado = consultas_codigo.avaliar_indices(consulta, conhecidos)
            if achado:
                pendentes.append({"arquivo": rel, "onde": onde, "metodo": consulta["metodo"], "linha": consulta["linha"],
                                  "tipo": achado["tipo"],
                                  "mensagem": ("índices mudaram desde a verificação: " if mudou_indice else "")
                                  + achado["mensagem"]})
            registros.append({"arquivo": rel, "dono": consulta["dono"], "metodo": consulta["metodo"],
                              "hash": consulta["hash"], "entidade": consulta["entidade"], "indices_hash": hash_indices,
                              "pendencia": achado["tipo"] if achado else None})
    notas = []
    if criadas or ja_verificadas or pendentes:
        notas.append(f"consultas: {criadas} criada(s) ou alterada(s), {ja_verificadas} já verificada(s) com os mesmos "
                     f"índices, {len(pendentes)} pendente(s) de tunagem")
    if avisos_chave:
        notas.append(f"ATENÇÃO — leitura pela chave de índice único sob filtro global ({len(avisos_chave)}): se ela decide "
                     f"INSERT/UPSERT, a gravação estoura o índice. Conserto: {consultas_codigo.CONSERTO_CHAVE_SOB_FILTRO}. "
                     "Para reprovar sempre, o humano registra `arquitetura.py --regra <id> --detector "
                     "chave-unica-sob-filtro`:")
        notas += [f"- {a}" for a in avisos_chave[:10]]
    if (criadas or pendentes) and not com_indices:
        notas.append("consultas: catalogo.json sem o catálogo de índices — rode `python .harness/extrair.py` (núcleo 2.12+)")
    if criadas and com_indices and colecoes is None:
        notas.append("consultas: explosão cartesiana não avaliada (catalogo.json sem as navegações de coleção — rode "
                     "`python .harness/extrair.py`, núcleo 2.14+)")
    return violacoes, pendentes, registros, notas


def consultas_sem_registro(pasta: Path, slug: str | None, pendentes: list[dict]) -> list[tuple[dict, list[str]]]:
    """[(pendente, itens que faltam)] de cada consulta não tunada sem registro completo em `## Consultas`."""
    caminho = pasta / "trabalhos" / f"{slug}.md" if slug else None
    texto = caminho.read_text(encoding="utf-8", errors="replace") if caminho and caminho.exists() else ""
    secao = SECAO_CONSULTAS.search(texto)
    linhas = (secao.group(1) if secao else "").splitlines()
    faltas = []
    for pendente in pendentes:
        nomes = [pendente["onde"], pendente["metodo"]]
        inicio = next((i for i, linha in enumerate(linhas) if any(re.search(rf"\b{re.escape(n)}\b", linha)
                                                                for n in nomes if n)), None)
        if inicio is None:
            faltas.append((pendente, [nome for nome, _ in ITENS_CONSULTA]))
            continue
        fim = next((j for j in range(inicio + 1, len(linhas)) if re.match(r"^(###|- `|\* `)", linhas[j].lstrip()[:5])
                    and not any(n and n in linhas[j] for n in nomes)), len(linhas))
        trecho = "\n".join(linhas[inicio:fim])
        sem = [nome for nome, padrao in ITENS_CONSULTA if not re.search(padrao, trecho, re.IGNORECASE)]
        if sem:
            faltas.append((pendente, sem))
    return faltas


SECAO_CONSISTENCIA = re.compile(r"^\s{0,3}#{1,2}\s*Consist[eê]ncia\s+e\s+cancelamento\b.*?$(.*?)(?=^\s{0,3}#{1,2}\s|\Z)",
                                re.MULTILINE | re.DOTALL | re.IGNORECASE)
ITENS_CONSISTENCIA = (("fronteira da transação", r"transa|commit|unidade de trabalho|unit of work"),
                      ("cancelamento (o token vale até o commit)", r"CancellationToken|cancel"),
                      ("outbox e idempotência", r"outbox|idempot|inbox|duplicad"),
                      ("saga (checklist respondido)", r"saga|compensa|orquestra|coreograf"))
ITEM_ESTADO_DO_PROCESSO = ("estado do processo (onde vive e de onde retoma se reiniciar no meio)",
                           r"reinic|restart|retom|checkpoint|sobreviv|deploy|dur[aá]vel|persistid")
ITEM_ESCRITA_ATOMICA = ("escrita que depende de leitura (o comando atômico e o índice único que a garantem)",
                        r"at[oô]mic|upsert|on\s+conflict|\bmerge\b|skip\s+locked|executeupdate|[ií]ndice\s+[uú]nico|"
                        r"unicidade|holdlock|23505|2627|2601")
RE_PROCESSO = re.compile(r"\b(?:BackgroundService|IHostedService|IHostedLifecycleService|IJob|ISaga|IBackgroundJobClient|"
                         r"IRecurringJobManager|SagaStateMachineInstance)\b|MassTransitStateMachine\s*<|"
                         r"\b(?:BackgroundJob\.(?:Enqueue|Schedule)|RecurringJob\.AddOrUpdate)\b|"
                         r"\b\w*(?:ProcessManager|Orchestrator|Orquestrador|GerenciadorDeProcesso)\w*\b")
RE_UNIDADE_DE_TRABALHO = re.compile(r"\bSaveChanges(?:Async)?\s*\(|\.Commit(?:Async)?\s*\(")
RE_MENSAGERIA = re.compile(r"\bIConsumer\s*<|\bConsumeContext\b|\bIHandleMessages\s*<|IIntegrationEventHandler|"
                           r"\b(?:_?(?:bus|publishEndpoint|sendEndpoint|producer|eventBus|capPublisher))\s*\.\s*"
                           r"(?:Publish|Send|Produce)\w*\s*\(", re.IGNORECASE)


def consistencia_sem_secao(raiz: Path, pasta: Path, slug: str | None, producao: list[str]) -> tuple[list[str], list[str], str]:
    """(arquivos envolvidos, itens que `## Consistência e cancelamento` não cobre, por que a seção é exigida).

    Exigida quando o plano junta unidade de trabalho e mensageria (commit e publicação ou consumo) — onde a transação
    fecha, até onde o token vale, como a mensagem não se perde nem duplica, e se precisa de saga — e também quando tem
    processo de fundo, fila ou estado de vida longa (serviço hospedado, job, saga, gerenciador de processo, ou o que o
    detector `estado-em-memoria` acha): aí entra o estado do processo — onde vive e de onde retoma se reiniciar no meio.
    E quando o código da unidade verifica e depois grava no mesmo alvo (detector `verificar-e-gravar`): aí só se exige o
    comando atômico e o índice único que garantem a escrita que depende de leitura.
    Vale mesmo sem a regra registrada: é a pergunta de arquitetura que o plano responde, não uma régua de estilo."""
    try:
        regras = _regras()
        cfg = regras.config_regras(None, raiz)
    except ImportError:
        regras, cfg = None, {}
    commit, mensagem, processo, escrita = [], [], [], []
    for rel in producao:
        if not rel.endswith(".cs"):
            continue
        try:
            texto = resolver(rel, raiz).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if RE_UNIDADE_DE_TRABALHO.search(texto):
            commit.append(rel)
        if RE_MENSAGERIA.search(texto):
            mensagem.append(rel)
        try:
            em_memoria = regras.detectar(texto, rel, "estado-em-memoria", cfg) if regras is not None else []
            verificada = regras.detectar(texto, rel, "verificar-e-gravar", cfg) if regras is not None else []
        except Exception:  # sem tree-sitter a régua de estrutura já avisa; aqui sobra o RE_PROCESSO
            em_memoria, verificada = [], []
        if verificada:
            escrita.append(f"{rel}:{verificada[0][0]}")
        if em_memoria:
            processo.append(f"{rel}:{em_memoria[0][0]} ({em_memoria[0][1].split(':')[0][:60]})")
        elif RE_PROCESSO.search(texto):
            processo.append(rel)
    motivos = (["commita e publica/consome mensagem"] if commit and mensagem else []) + \
        (["tem processo de fundo, fila ou estado de vida longa"] if processo else []) + \
        (["verifica e depois grava no mesmo alvo (escrita que depende de leitura)"] if escrita else [])
    if not motivos:
        return [], [], ""
    itens = (ITENS_CONSISTENCIA if (commit and mensagem) or processo else ()) + \
        ((ITEM_ESTADO_DO_PROCESSO,) if processo else ()) + ((ITEM_ESCRITA_ATOMICA,) if escrita else ())
    caminho = pasta / "trabalhos" / f"{slug}.md" if slug else None
    texto = caminho.read_text(encoding="utf-8", errors="replace") if caminho and caminho.exists() else ""
    secao = SECAO_CONSISTENCIA.search(texto)
    corpo = secao.group(1) if secao else ""
    envolvidos = list(dict.fromkeys((commit + mensagem if commit and mensagem else []) + processo + escrita))
    faltas = [nome for nome, padrao in itens if not corpo.strip() or not re.search(padrao, corpo, re.IGNORECASE)]
    return envolvidos, faltas, " e ".join(motivos)


# ---------------------------------------------------------------- estilo (régua do time: .editorconfig, eslint, prettier)
RE_DIAGNOSTICO_FORMAT = re.compile(r"^(?P<arq>.+?)\((?P<lin>\d+),(?P<col>\d+)\): (?:error|warning|info) (?P<cod>[\w.]+): "
                                   r"(?P<msg>.+?)(?: \[[^\]]*\])?\s*$", re.MULTILINE)
CONFIGS_ESLINT = ("eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts", ".eslintrc",
                  ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json", ".eslintrc.yml", ".eslintrc.yaml")
CONFIGS_PRETTIER = (".prettierrc", ".prettierrc.json", ".prettierrc.js", ".prettierrc.cjs", ".prettierrc.mjs",
                    ".prettierrc.yml", ".prettierrc.yaml", ".prettierrc.toml", "prettier.config.js", "prettier.config.cjs",
                    "prettier.config.mjs")
EXTENSOES_ESLINT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
EXTENSOES_PRETTIER = EXTENSOES_ESLINT + (".html", ".scss", ".css", ".less", ".json")


def _tem_config(raiz: Path, nomes: tuple[str, ...], chave_package: str) -> bool:
    if any((raiz / n).exists() for n in nomes):
        return True
    try:
        return chave_package in json.loads((raiz / "package.json").read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return False


def _editorconfig_alcanca(raiz: Path, arquivos: list[str]) -> bool:
    for rel in arquivos:
        pasta = resolver(rel, raiz).parent
        while True:
            if (pasta / ".editorconfig").is_file():
                return True
            if pasta == raiz.resolve() or raiz.resolve() not in pasta.parents:
                break
            pasta = pasta.parent
    return False


CODIGOS_DO_FORMATADOR = ("IDE", "WHITESPACE", "FINALNEWLINE", "CHARSET", "IMPORTS")


def corrige_sozinho(codigo: str) -> bool:
    """O `dotnet format` aplica sozinho o estilo (IDE*), o espaço em branco, o fim de linha, a codificação e o
    `using`. Diagnóstico de analisador (xUnit1051, CA*, CS*, SA*…) é achado dele que o formatador não corrige."""
    return codigo.upper().startswith(CODIGOS_DO_FORMATADOR)


def diagnosticos_dotnet_format(saida: str, raiz: Path) -> list[dict]:
    vistos, achados = set(), []
    for m in RE_DIAGNOSTICO_FORMAT.finditer(saida):
        chave = (m["arq"], m["lin"], m["cod"])
        if chave not in vistos:
            vistos.add(chave)
            achados.append({"arquivo": resolver(m["arq"].strip(), raiz), "linha": int(m["lin"]),
                            "titulo": f"{m['cod']}: {m['msg'].strip()}", "codigo": m["cod"],
                            "manual": not corrige_sozinho(m["cod"])})
    return achados


def relatorio_manuais(erros: list[dict], base: Path) -> list[str]:
    """Todas as ocorrências de correção manual, numa lista só (sem trecho, sem corte), agrupadas por código."""
    por_codigo: dict[str, list[dict]] = defaultdict(list)
    for e in erros:
        por_codigo[e.get("codigo") or e["titulo"].split(":")[0]].append(e)
    L = [f"## estilo de correção MANUAL ({len(erros)} ocorrência(s) em {len({str(e.get('arquivo')) for e in erros})} "
         "arquivo(s)) — o `dotnet format` não corrige estes códigos sozinho; corrija TODAS à mão nesta rodada"]
    for codigo, grupo in sorted(por_codigo.items()):
        L.append(f"### {codigo} ({len(grupo)}): {grupo[0]['titulo'].split(': ', 1)[-1]}")
        L += [f"- {rel(e['arquivo'], base)}:{e['linha']}" for e in sorted(grupo, key=lambda x: (str(x.get('arquivo')), x['linha']))]
    return L


def diagnosticos_eslint(saida: str, raiz: Path) -> list[dict]:
    try:
        relatorio = json.loads(saida[saida.find("["):]) if "[" in saida else []
    except json.JSONDecodeError:
        return []
    return [{"arquivo": resolver(arquivo["filePath"], raiz), "linha": int(msg.get("line") or 1),
             "titulo": f"{msg.get('ruleId') or 'eslint'}: {msg.get('message', '').strip()}"}
            for arquivo in relatorio for msg in arquivo.get("messages", [])]


def diagnosticos_prettier(saida: str, raiz: Path) -> list[dict]:
    return [{"arquivo": resolver(m.group(1).strip(), raiz), "linha": 1,
             "titulo": "prettier: formatação diferente da configuração do time (rode o prettier no arquivo)"}
            for m in re.finditer(r"^\[warn\] (?!Code style issues)(.+)$", saida, re.MULTILINE)]


def etapa_estilo(raiz: Path, pilha: str, arquivos: list[str], config: dict, autorizados: list[str]) -> tuple[list[dict], list[str]]:
    """Diagnósticos de estilo nos arquivos criados ou tocados, pela ferramenta e configuração do próprio time."""
    if config.get("estilo") is False:
        return [], ["estilo: desligado em validacao.json"]
    if pilha == "dotnet":
        cs = [a for a in arquivos if a.endswith(".cs")]
        if not cs:
            return [], []
        if not _editorconfig_alcanca(raiz, cs):
            return [], ["estilo: sem .editorconfig no repositório — nada a conferir (adotar é decisão do time)"]
        solucao = alvo_dotnet(raiz, config)
        fora, _ = projetos_fora_da_solucao(raiz, solucao, cs)
        achados = []
        for alvo in [solucao, *(str(x.resolve().relative_to(raiz.resolve())) for x in fora)]:
            codigo, saida = rodar(["dotnet", "format", alvo, "--verify-no-changes", "--no-restore", "--include", *cs], raiz)
            diagnosticos = diagnosticos_dotnet_format(saida, raiz)
            if codigo not in (0, 2) and not diagnosticos:
                diagnosticos = [{"titulo": f"dotnet format falhou ({codigo}) — cauda:\n" + cauda(saida)}]
            achados += diagnosticos
        return achados, [f"estilo: {len(cs)} arquivo(s) conferido(s) com dotnet format (.editorconfig do time)"]
    achados, notas = [], []
    js = [a for a in arquivos if a.lower().endswith(EXTENSOES_ESLINT)]
    if js and _tem_config(raiz, CONFIGS_ESLINT, "eslintConfig"):
        _, saida = rodar(["npx", "eslint", "--max-warnings=0", "--format", "json", *js], raiz)
        achados += diagnosticos_eslint(saida, raiz)
        notas.append(f"estilo: {len(js)} arquivo(s) conferido(s) com eslint")
    web = [a for a in arquivos if a.lower().endswith(EXTENSOES_PRETTIER)]
    if web and _tem_config(raiz, CONFIGS_PRETTIER, "prettier"):
        _, saida = rodar(["npx", "prettier", "--check", *web], raiz)
        achados += diagnosticos_prettier(saida, raiz)
        notas.append(f"estilo: {len(web)} arquivo(s) conferido(s) com prettier")
    if (js or web) and not notas:
        notas.append("estilo: sem configuração de eslint/prettier no repositório — nada a conferir")
    return achados, notas


# ---------------------------------------------------------------- cobertura
def sem_codigo_executavel(alvo: Path, rel: str) -> bool:
    """Interface, enum ou contrato sem corpo: a ferramenta de cobertura não tem o que instrumentar."""
    try:
        estrutura_codigo = _estrutura()
        linguagem = estrutura_codigo.linguagem_de(rel)
        return bool(linguagem) and not estrutura_codigo.tem_codigo_executavel(
            alvo.read_text(encoding="utf-8-sig", errors="replace"), linguagem)
    except Exception:  # sem parser, a dúvida conta como falta de teste, como antes
        return False


def excluido_por_atributo(alvo: Path, raiz: Path) -> bool:
    """[ExcludeFromCodeCoverage] no tipo (ou no assembly); para top-level statements, no `partial class
    Program` deste arquivo ou de outro do mesmo projeto. O coverlet não reporta o arquivo, e "sem dados"
    ali não é falta de teste (D35)."""
    if alvo.suffix.lower() != ".cs":
        return False
    try:
        estrutura_codigo = _estrutura()
        texto = alvo.read_text(encoding="utf-8-sig", errors="replace")
        if estrutura_codigo.excluido_da_cobertura(texto):
            return True
        if not estrutura_codigo.tem_top_level(texto):
            return False
        rel = alvo.resolve().relative_to(raiz.resolve()).as_posix()
        projeto = projeto_de_teste(raiz, rel)
        pasta = projeto.parent if projeto else alvo.parent
        return any(estrutura_codigo.declara_program_excluido(outro.read_text(encoding="utf-8-sig", errors="replace"))
                   for outro in pasta.rglob("*.cs")
                   if outro != alvo and "class Program" in outro.read_text(encoding="utf-8-sig", errors="replace"))
    except Exception:  # sem parser ou fora da raiz: a dúvida conta como falta de teste, como antes
        return False


def relatorio_cobertura(producao: list[str], mapa: dict, raiz: Path, meta: float) -> tuple[list[str], list[str]]:
    """(linhas do relatório, arquivos abaixo da meta) dos arquivos de produção presentes."""
    L, abaixo = [f"\n## cobertura dos arquivos autorizados (meta {meta:.0f}% de linhas)"], []
    for arquivo in producao:
        alvo = resolver(arquivo, raiz)
        dados = mapa.get(alvo) or next((v for k, v in mapa.items() if k.as_posix().endswith(arquivo.replace("\\", "/"))), None)
        if not dados:
            if sem_codigo_executavel(alvo, arquivo):
                L.append(f"- {arquivo}: sem código executável (interface, enum ou contrato) — nada a cobrir")
                continue
            if excluido_por_atributo(alvo, raiz):
                L.append(f"- {arquivo}: excluído por atributo [ExcludeFromCodeCoverage] — fora da meta")
                continue
            L.append(f"- {arquivo}: SEM DADOS — nenhum teste executou este arquivo")
            abaixo.append(arquivo)
            continue
        ramos = f" · ramos {dados['ramos']:.0f}%" if dados["ramos"] is not None else ""
        ok = dados["linhas"] >= meta
        L.append(f"- {arquivo}: linhas {dados['linhas']:.0f}%{ramos} · {'ok' if ok else 'ABAIXO'}")
        if not ok:
            abaixo.append(arquivo)
            L.append(f"    linhas sem teste: {faixas(dados['descobertas'])}")
    return L, abaixo


# ---------------------------------------------------------------- principal
def raiz_da_validacao(args) -> Path:
    return Path(args.raiz).resolve() if args.raiz else Path(__file__).resolve().parent.parent


def executar(args) -> int:
    codigo = _cascata(args)
    if codigo == SAIDA_OK and args.trabalho and args.fechamento and not getattr(args, "integracao", False):
        raiz = raiz_da_validacao(args)
        nota = registrar_entrega(raiz, raiz / ".harness", args.trabalho)
        if nota:
            print(nota)
    return codigo


def pedido_do_mes() -> str | None:
    """O pedido de atualizar a lista de fragilidades e CVEs. No Claude, o portão já o fez antes da escrita; no Kiro, que não
    tem portão por código, a trava é esta. Defeito no lembrete não impede ninguém de entregar."""
    try:
        import base_seguranca
        return base_seguranca.pendencia()
    except Exception:
        return None


def _cascata(args) -> int:
    global TIMEOUT
    raiz = raiz_da_validacao(args)
    pasta = raiz / ".harness"
    if pedido := pedido_do_mes():
        raise Ambiente(f"{pedido} Depois, valide de novo. Não conta rodada.")
    config = carregar_config(pasta)
    limite = args.timeout if getattr(args, "timeout", None) else config.get("timeout_segundos")
    if limite:
        TIMEOUT = int(limite)
    meta = float(args.meta if args.meta is not None else config.get("meta_cobertura", 90))
    teto = int(config.get("teto_rodadas", 3))
    integracao = bool(getattr(args, "integracao", False))
    if integracao and not e_parte(pasta, args.trabalho):
        raise Ambiente("--integracao é para o repositório onde o raiz não mora: passe uma parte daqui em --trabalho. "
                       "No repositório do raiz, valide o próprio raiz")
    if integracao:
        _GRUPO[args.trabalho] = grupo_local(pasta, args.trabalho)
    notas_arvore = checar_arvore(raiz, pasta, args.trabalho, args.fechamento) if args.trabalho else []
    faltas_de_estado = requisitos_de_estado(pasta, args.trabalho) if args.trabalho else []
    if faltas_de_estado:
        print(f"CAUSA RAIZ: o trabalho {args.trabalho} é bugfix e não tem o que `aprovado` exige:\n"
              + "\n".join(f"- {f}" for f in faltas_de_estado)
              + f"\n\nVolte a `elaboracao` (/reuso --continuar {args.trabalho}): diff colado não substitui causa raiz, "
              "fluxo da porta e fotografia, e corrigir sem a causa provada é o que deixou passar a correção que não "
              "corrige. Rode `python .harness/requisitos_trabalho.py <slug>` antes de pedir aprovação. Não conta rodada.")
        return SAIDA_RASTREIO
    so_estrutura = e_parte(pasta, args.trabalho) and not integracao
    lista = ([c for s in _GRUPO[args.trabalho] for c in arquivos_autorizados(pasta, s)] if integracao
             else arquivos_autorizados(pasta, args.trabalho) if args.trabalho else [])
    itens = classificar_autorizados(raiz, list(dict.fromkeys(lista))) if args.trabalho else []
    erro_lista = erro_da_lista(itens, args.fechamento)
    if erro_lista:
        raise Ambiente(erro_lista)
    autorizados = list(dict.fromkeys(i["caminho"] for i in itens))
    excecoes, avisos_excecao = excecoes_estruturais(pasta, args.trabalho)
    excecoes = {tipo: {i["caminho"] for i in classificar_autorizados(raiz, sorted(caminhos))}
                for tipo, caminhos in excecoes.items()}
    cobertura = not args.sem_cobertura

    pilha = None if so_estrutura else detectar_pilha(raiz, autorizados, config)
    if not so_estrutura:
        checar_ambiente(raiz, pilha, autorizados, config)
    fora = fora_do_escopo(raiz, pasta, args.trabalho, autorizados) if args.trabalho else []
    if fora:
        print(f"ESCOPO: {len(fora)} arquivo(s) alterado(s) fora da lista de todo trabalho aprovado:\n"
              + "\n".join(f"- {c}" for c in fora[:40]) + ("\n- …" if len(fora) > 40 else "")
              + "\n\nPare e pergunte ao humano (uma pergunta): se a escrita foi sua, é descoberta de escopo — volte "
              "a `elaboracao` por /reuso --continuar; se a mudança é dele e anterior ao trabalho, ele declara o "
              "caminho na seção `Alterações alheias` do trabalho. Não reverta nada por conta própria. Não conta rodada.")
        return SAIDA_ESCOPO

    L: list[str] = []
    rodada = 0
    registros_c: list[dict] = []
    a_confirmar: list[dict] = []
    respostas: dict[str, str] = {}

    def concluir_ok() -> int:
        """Saída 0. No fechamento, as consultas criadas ou alteradas entram no registro das verificadas, e o que se concluiu
        sobre os candidatos de segurança vale na varredura."""
        if args.trabalho and args.fechamento and respostas:
            import seguranca
            guardadas = seguranca.guardar_conclusoes(raiz, {i["chave"]: {"regra": i["regra"], "onde": f"{rel(i['arquivo'], raiz)}:{i['linha']}", "motivo": respostas[i["chave"]]}
                                                            for i in a_confirmar if i["chave"] in respostas})
            L.append(f"segurança: {guardadas} conclusão(ões) de `## Segurança` registrada(s) (só voltam a ser perguntadas se o trecho mudar)")
        if args.trabalho and args.fechamento and registros_c:
            gravadas = _consultas().registrar_verificadas(pasta, [{**r, "trabalho": args.trabalho} for r in registros_c])
            L.append(f"consultas verificadas registradas: {gravadas} (só voltam a ser checadas se mudarem ou se os "
                     "índices delas mudarem)")
        print("\n".join(L))
        return SAIDA_OK
    if args.trabalho:
        rodada = registrar_rodada(pasta, args.trabalho, args.unidade or "unidade", args.nova_unidade, teto)
        if rodada > teto:
            print(f"TETO DE RODADAS ATINGIDO: a unidade '{args.unidade or 'unidade'}' já teve {teto} rodada(s) de "
                  "validação. Pare: mostre ao humano os erros da última rodada, o que tentou e a hipótese, e "
                  "faça UMA pergunta (protocolo de decisão humana). Não rode de novo nem zere o contador.")
            return SAIDA_TETO
        L.append(f"# validação · rodada {rodada} de {teto} · trabalho {args.trabalho} · unidade {args.unidade or 'unidade'}")
    else:
        L.append("# validação (sem trabalho: sem contador de rodadas e sem filtro de arquivos autorizados)")

    L += notas_arvore + notas_da_lista(itens)
    if args.trabalho and args.fechamento and not so_estrutura:
        testes_presentes = [i["caminho"] for i in itens if i["estado"] == "presente" and RE_TESTE.search(i["caminho"])]
        sem_teste, notas_rastreio = rastreio_criterios(raiz, pasta, args.trabalho, testes_presentes)
        L += notas_rastreio
        if sem_teste:
            L.append(f"\nRASTREIO: {len(sem_teste)} critério(s) de aceite sem teste autorizado que o cite:")
            L += [f"- {i}: {texto[:160]}" for i, texto in sem_teste]
            L.append("\nCada critério precisa de um teste que o prove e o cite pelo id num texto entre aspas — "
                     "[Trait(\"Criterio\", \"C1\")] (xUnit), [Category(\"C1\")] (NUnit), [TestCategory(\"C1\")] "
                     "(MSTest) ou it(\"C1: …\") (Jest) —, num arquivo de teste da lista autorizada. Teste fora da "
                     "lista é escopo: volte a elaboracao.")
            print("\n".join(L))
            return SAIDA_RASTREIO
    # o mesmo arquivo citado de duas formas é medido uma vez só
    producao = list(dict.fromkeys(i["caminho"] for i in itens if i["estado"] == "presente" and medido(i["caminho"])))
    # gerado por ferramenta (EF, T4, NSwag...) não é escrito à mão: fora da estrutura, do DRY e da cobertura
    gerados = [rel for rel in producao if e_gerado(raiz, rel, config)]
    producao = [rel for rel in producao if rel not in gerados]
    if gerados:
        L.append(f"gerado (fora da estrutura, do DRY e da cobertura): {len(gerados)} arquivo(s) — "
                 + ", ".join(gerados[:10]) + (" …" if len(gerados) > 10 else ""))
    testes = list(dict.fromkeys(i["caminho"] for i in itens if i["estado"] == "presente" and RE_TESTE.search(i["caminho"])))
    if so_estrutura:
        return validar_so_estrutura(raiz, producao, config, excecoes, avisos_excecao, L, testes)
    sinais_persistencia = persistencia_do_bugfix(raiz, pasta, args.trabalho, producao) \
        if args.trabalho and args.fechamento else []
    if sinais_persistencia:
        sem_banco, notas_banco = criterios_sem_banco_real(raiz, pasta, args.trabalho, testes, sinais_persistencia)
        L += notas_banco
        if sem_banco:
            L.append(f"\nBANCO REAL: o bugfix toca persistência e fica sem teste com banco de verdade: {', '.join(sem_banco)}. Mock do "
                     "mediator ou do repositório não prova índice único, filtro global, transação nem concorrência — o "
                     "banco é quem decide. Escreva o teste com banco de verdade (Testcontainers, UseNpgsql/UseSqlServer, "
                     "projeto de integração) que cite o critério, ou registre em `## Testes que exigem infraestrutura` a "
                     "linha `NÃO EXECUTADO — <critério>: <por quê>`, que o fechamento mostra ao humano.")
            print("\n".join(L))
            return SAIDA_RASTREIO
    portas_de_erro, faltas_de_erro = contrato_de_erro(raiz, pasta, args.trabalho, producao) if args.trabalho else ([], [])
    if portas_de_erro and faltas_de_erro:
        aviso_erro = (f"CONTRATO DE ERRO: o plano toca porta HTTP ou validação de entrada ({', '.join(portas_de_erro[:5])}"
                      f"{' …' if len(portas_de_erro) > 5 else ''}) e a seção `## Contrato de erro` do trabalho não cobre: "
                      f"{', '.join(faltas_de_erro)}. Diga como o cliente descobre qual campo falhou: formato da resposta, "
                      "campo, código estável, status HTTP e o que o front faz com isso.")
        if args.fechamento:
            L.append(aviso_erro)
            print("\n".join(L))
            return SAIDA_RASTREIO
        L.append(aviso_erro + " (no --fechamento isto reprova com a saída 8.)")
    elif portas_de_erro:
        L.append(f"contrato de erro: seção presente para {len(portas_de_erro)} arquivo(s) de porta/validação")
    alheios, avisos_alheios = vermelho_alheio_declarado(pasta, args.trabalho)
    nomes_infra, sinais_infra, avisos_infra = infra_declarada(pasta, args.trabalho, config)
    L += avisos_alheios + avisos_infra
    nao_executados: list[dict] = []
    vermelhos_alheios: list[dict] = []

    def triar(falhas: list[dict]) -> list[dict]:
        """Só reprova o que é da unidade: infraestrutura ausente e vermelho alheio declarado viram nota."""
        reais, infra, alheias = classificar_falhas(falhas, alheios, nomes_infra, sinais_infra)
        nao_executados.extend(f for f in infra if f not in nao_executados)
        vermelhos_alheios.extend(f for f in alheias if f not in vermelhos_alheios)
        return reais

    def notas_da_triagem() -> list[str]:
        saida = []
        if nao_executados:
            saida.append(f"NÃO EXECUTADO, exige infraestrutura ({len(nao_executados)}): não reprova esta rodada — rode onde "
                         "houver banco/broker/contêiner antes de entregar:")
            saida += [f"- {f['titulo'][:200]}" for f in nao_executados[:20]]
        if vermelhos_alheios:
            saida.append(f"vermelho alheio declarado, falha idêntica no HEAD de origem ({len(vermelhos_alheios)}): não reprova:")
            saida += [f"- {f['titulo'][:200]}" for f in vermelhos_alheios[:20]]
        return saida

    tmp = Path(tempfile.mkdtemp(prefix="validar-entrega-"))
    try:
        # 1. build
        erros = build_dotnet(raiz, config, autorizados) if pilha == "dotnet" else build_js(raiz, pilha, autorizados, config)
        if erros:
            L += relatorio_erros("build quebrado", erros, raiz)
            L.append("\nEstrutura, testes e cobertura não rodaram: o build vem primeiro.")
            print("\n".join(L))
            return SAIDA_BUILD
        L.append("build ok")
        # 2. estrutura: Clean Architecture, SOLID, Clean Code, YAGNI e DRY no que foi criado ou tocado
        violacoes, notas = etapa_estrutura(raiz, producao, config, excecoes, testes)
        L += avisos_excecao + notas
        if violacoes:
            L += relatorio_erros("estrutura fora do padrão", violacoes, raiz)
            L.append("\nArquivo novo ou tocado sai no padrão: tocar é reformar. Divida por responsabilidade seguindo a "
                     "receita do papel (harness_receita) — classe ou método nomeado pelo que faz, na pasta do "
                     "exemplar; dependência por interface registrada no composition root; nada duplicado. Reforma "
                     "de legado anda com teste de caracterização verde antes e depois. Arquivo, chamador ou teste "
                     "fora da lista autorizada é escopo: volte a elaboracao. Adiar a reforma de um arquivo ou mudar "
                     "limite é decisão humana (trabalho → Exceções estruturais; validacao.json → estrutura).")
            print("\n".join(L))
            return SAIDA_ESTRUTURA
        if not any(n.startswith("estrutura:") for n in notas):
            L.append("estrutura ok")
        # 2a. consultas: N+1 e não-sargável reprovam; o que depende de índice vira registro no dossiê
        violacoes_c, pendentes_c, registros_c, notas_c = etapa_consultas(raiz, producao, excecoes)
        L += notas_c
        if violacoes_c:
            L += relatorio_erros("consultas com N+1 ou filtro que não usa o índice", violacoes_c, raiz)
            L.append("\nConserto no código: uma consulta para a lista inteira em vez de uma por item, e a coluna pura no "
                     "filtro. Laço intencional (lote, paginação) é decisão humana: `consulta-aceita` em Exceções "
                     "estruturais, com quem e quando.")
            print("\n".join(L))
            return SAIDA_ESTRUTURA
        if pendentes_c:
            faltas_c = consultas_sem_registro(pasta, args.trabalho, pendentes_c) if args.trabalho else \
                [(p, []) for p in pendentes_c]
            if faltas_c:
                L.append(f"CONSULTAS NÃO TUNADAS ({len(faltas_c)}): registre cada uma em `## Consultas` do trabalho — "
                         "índices usados, prova de N+1 (teste de contagem 1×10), SQL gerado e a comparação LINQ × SQL "
                         "bruto medida. Índice desconhecido: pergunte ao humano (FK, UK, índices) antes de tunar.")
                L += [f"- {p['arquivo']}:{p['linha']} {p['onde']}: {p['mensagem']}"
                      + (f" — falta no registro: {', '.join(itens)}" if itens else "") for p, itens in faltas_c]
                if args.fechamento:
                    print("\n".join(L))
                    return SAIDA_RASTREIO
                L.append("(no --fechamento isto reprova com a saída 8.)")
            else:
                L.append(f"consultas: {len(pendentes_c)} não tunada(s) registrada(s) em `## Consultas`")
        if args.trabalho:
            envolvidos, faltas_consistencia, motivo = consistencia_sem_secao(raiz, pasta, args.trabalho, producao)
            if envolvidos and faltas_consistencia:
                aviso_consistencia = (
                    f"CONSISTÊNCIA E CANCELAMENTO: o plano {motivo} ({', '.join(envolvidos[:5])}) "
                    f"e a seção `## Consistência e cancelamento` do trabalho não cobre: {', '.join(faltas_consistencia)}.")
                if args.fechamento:
                    L.append(aviso_consistencia)
                    print("\n".join(L))
                    return SAIDA_RASTREIO
                L.append(aviso_consistencia + " (no --fechamento isto reprova com a saída 8.)")
        # 2b. segurança: o que a mudança abriu, e a falha grave que já estava no arquivo tocado
        presentes = [i["caminho"] for i in itens if i["estado"] == "presente"] if args.trabalho else alterados_no_repositorio(raiz)
        frageis, a_confirmar, notas_seguranca = etapa_seguranca(raiz, config, [rel for rel in presentes if not intocado_no_head(raiz, rel)], excecoes)
        L += notas_seguranca
        if frageis:
            L += relatorio_erros("falha de segurança", frageis, raiz)
            L.append("\nConserto no código, pelo caminho indicado em cada item. Se a falha já existia e corrigir agora muda contrato ou "
                     "exige outra equipe, é decisão humana: `regra-adiada:<id>` nas Exceções estruturais, com quem, por quê e quando. "
                     "Não contorne o detector: esconder o trecho deixa a falha no lugar.")
            print("\n".join(L))
            return SAIDA_ESTRUTURA
        respostas = conclusoes_de_seguranca(pasta, args.trabalho, a_confirmar)
        if sem_resposta := [i for i in a_confirmar if i["chave"] not in respostas]:
            L.append(f"SEGURANÇA A CONFIRMAR ({len(sem_resposta)}): abra o trecho, siga de onde vem o valor e registre em `## Segurança` do trabalho uma linha por "
                     "item: `- <chave>: <conclusão e o que a prova>`. Se for falha, conserte. Se depender do que o código não mostra (gateway, dado de "
                     "produção), pergunte ao humano.")
            L += [f"- {i['chave']} · {rel(i['arquivo'], raiz)}:{i['linha']}: {i['titulo']}" for i in sem_resposta]
            if args.fechamento and args.trabalho:
                print("\n".join(L))
                return SAIDA_RASTREIO
            L.append("(no --fechamento isto reprova com a saída 8.)")
        # 2c. estilo: a régua do time (.editorconfig / eslint / prettier) no que a unidade criou ou tocou
        tocados = [rel for rel in producao + testes if not intocado_no_head(raiz, rel)]
        estilo, notas_estilo = etapa_estilo(raiz, pilha, tocados, config, autorizados)
        L += notas_estilo
        if estilo:
            manuais = [e for e in estilo if e.get("manual")]
            automaticos = [e for e in estilo if not e.get("manual")]
            if automaticos:
                L += relatorio_erros("estilo fora da configuração do time", automaticos, raiz)
                L.append("\nRode o formatador do próprio repositório nesses arquivos (`dotnet format --include <arquivo>`, "
                         "`npx eslint --fix`, `npx prettier --write`). Mudar a configuração é decisão humana.")
            if manuais:
                L += relatorio_manuais(manuais, raiz)
                L.append("\nNão adianta rodar o formatador para estes: o `dotnet format` não os corrige (se o analisador "
                         "tem correção própria, `dotnet format analyzers --diagnostics <ID> --include <arquivo>`). "
                         "Mudar a severidade no .editorconfig é decisão humana.")
            print("\n".join(L))
            return SAIDA_ESTRUTURA
        # 3. testes: primeiro só os da lista (segundos); passou, a bateria completa (dependentes e cobertura)
        direcionado = testes_direcionados(raiz, pilha, testes, config, tmp)
        if direcionado is not None:
            falhas_d, total_d, descricao = direcionado
            falhas_d = triar(falhas_d)
            if falhas_d:
                L.append(f"testes direcionados ({descricao}): {total_d} executado(s)")
                L += notas_da_triagem()
                L += relatorio_erros("testes falhando", falhas_d, raiz)
                L.append("\nA bateria completa e a cobertura não rodaram: primeiro os testes da lista passam.")
                print("\n".join(L))
                return SAIDA_TESTE
            L.append(f"testes direcionados ({descricao}): {total_d}, todos passando"
                     + (f" (menos {len(nao_executados)} não executado(s) por exigir infraestrutura)" if nao_executados else "")
                     + (" — nenhum teste casou o filtro; confira as classes" if not total_d else ""))
        if pilha == "dotnet":
            falhas, total, xmls = testes_dotnet(raiz, config, tmp, cobertura)
        else:
            falhas, total, xmls = testes_js(raiz, pilha, autorizados, config, tmp, cobertura)
        falhas = triar(falhas)
        L += notas_da_triagem()
        if falhas:
            L.append(f"{total} teste(s) executado(s)")
            L += relatorio_erros("testes falhando", falhas, raiz)
            L.append("\nCobertura não foi medida: só depois de todos os testes passarem.")
            print("\n".join(L))
            return SAIDA_TESTE
        L.append(f"{total} teste(s), todos passando")
        # 4. cobertura
        if not cobertura:
            return concluir_ok()
        if not xmls:
            L.append("cobertura: nenhum relatório gerado — o projeto de teste tem coverlet.collector (ou o Jest tem "
                     "cobertura)? Ferramenta ausente é tecnologia nova: decisão humana.")
            print("\n".join(L))
            return SAIDA_AMBIENTE
        mapa = cobertura_por_arquivo(xmls, raiz)
        if not producao:
            L.append("cobertura: sem arquivos de produção autorizados para medir"
                     + (" (rode com --trabalho para filtrar pelo dossiê)" if not args.trabalho else ""))
            return concluir_ok()
        linhas_cobertura, abaixo = relatorio_cobertura(producao, mapa, raiz, meta)
        L += linhas_cobertura
        if abaixo:
            L.append(f"\n{len(abaixo)} arquivo(s) abaixo da meta: escreva os testes que faltam para as linhas listadas, "
                     "todos nesta rodada, nos arquivos de teste autorizados.")
            print("\n".join(L))
            return SAIDA_COBERTURA
        L.append("\ntudo verde: build, testes e cobertura"
                 + (f" — exceto {len(nao_executados)} teste(s) não executado(s) por exigir infraestrutura" if nao_executados else "")
                 + ".")
        return concluir_ok()
    except TempoEsgotado as exc:
        if args.trabalho and rodada:
            devolver_rodada(pasta, args.trabalho, args.unidade or "unidade", rodada)
        L.append(f"\nTEMPO ESGOTADO: {exc}.\nEsta rodada NÃO foi contada no teto: o limite estourou, o código não foi "
                 "avaliado até o fim. Aumente `timeout_segundos` em .harness/validacao.json (ou passe --timeout <s>) e "
                 "repita a mesma unidade, sem --nova-unidade.")
        print("\n".join(L))
        return SAIDA_AMBIENTE
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def validar_so_estrutura(raiz: Path, producao: list[str], config: dict, excecoes: dict, avisos: list[str],
                         L: list[str], testes: list[str] | None = None) -> int:
    """Parte do /reuso-granular: só a régua de estrutura nos arquivos dela, que não depende das irmãs."""
    violacoes, notas = etapa_estrutura(raiz, producao, config, excecoes, testes)
    L += avisos + notas
    if violacoes:
        L += relatorio_erros("estrutura fora do padrão", violacoes, raiz)
        L.append("\nArquivo novo ou tocado sai no padrão: tocar é reformar. Divida por responsabilidade seguindo a "
                 "receita ou o exemplar do papel, na pasta dele. Adiar a reforma é decisão humana (Exceções estruturais).")
        print("\n".join(L))
        return SAIDA_ESTRUTURA
    L.append("estrutura ok")
    L.append("parte do /reuso-granular: build, estilo, testes, cobertura e critérios rodam na integração do raiz "
             "(as irmãs escrevem neste mesmo checkout ao mesmo tempo)")
    print("\n".join(L))
    return SAIDA_OK


def main() -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser(description="Build, testes e cobertura numa cascata só, com saída enxuta.")
    ap.add_argument("--raiz", default=None)
    ap.add_argument("--trabalho", default=None, help="slug de .harness/trabalhos/<slug>.md")
    ap.add_argument("--unidade", default=None, help="a unidade autorizada desta sessão (arquivo ou símbolo)")
    ap.add_argument("--nova-unidade", action="store_true", help="zera o contador: só no início de uma unidade nova")
    ap.add_argument("--meta", type=float, default=None, help="meta de cobertura de linhas por arquivo (padrão 90)")
    ap.add_argument("--sem-cobertura", action="store_true", help="só build e testes")
    ap.add_argument("--timeout", type=int, default=None,
                    help="limite em segundos de cada comando (padrão 1800; validacao.json → timeout_segundos)")
    ap.add_argument("--fechamento", action="store_true",
                    help="validação final: todo arquivo autorizado precisa existir ou ter sido removido")
    ap.add_argument("--integracao", action="store_true",
                    help="/reuso-granular, repositório sem o raiz: integra a parte de --trabalho e as irmãs locais")
    args = ap.parse_args()
    try:
        return executar(args)
    except TempoEsgotado as exc:
        print(f"não foi possível validar: {exc}. Esta rodada não foi contada no teto.")
        return SAIDA_AMBIENTE
    except Ambiente as exc:
        print(f"não foi possível validar: {exc}")
        return SAIDA_AMBIENTE


if __name__ == "__main__":
    raise SystemExit(main())
