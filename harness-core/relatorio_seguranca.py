#!/usr/bin/env python3
"""Relatório da varredura: o que resolver hoje, os caminhos de ataque, as portas sem login e o resto por repositório.

O invasor não usa uma falha, usa a sequência delas: o endereço que o servidor busca leva à credencial da máquina, e a
credencial leva à nuvem. `cadeias` junta os achados que se completam, no mesmo repositório ou entre repositórios.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

import portas_cs
from fragilidades import CANDIDATO, EXECUTAM, GRAVIDADES, PROVADO, REGRAS, ROTULO, Achado, de_teste
from varredura import Resultado

KEV = "Explorada em ataques reais"
DEPENDENCIAS = {"pacote-vulneravel", "pacote-malicioso"}
POR_REGRA = 25     # ocorrências mostradas por regra em cada repositório; o anexo JSON tem todas
PORTAS_POR_REPO = 60


@dataclass
class Varredura:
    pasta: str
    quando: datetime
    resultados: list[Resultado]
    fora: list[tuple[str, str]] = field(default_factory=list)
    base: str = ""                                                    # data da base de CVEs, ou o motivo de não haver
    lacunas: list[str] = field(default_factory=list)                  # fontes que faltam na base
    novos: dict[str, set[str]] = field(default_factory=dict)          # identidade do repositório → chaves que não existiam na última vez
    corrigidos: dict[str, list[dict]] = field(default_factory=dict)   # identidade → achados que sumiram
    decisoes: dict[str, dict[str, dict]] = field(default_factory=dict)  # identidade → chave → {tipo, quem, motivo, ate, em}
    comparada: dict[str, str] = field(default_factory=dict)           # identidade → data da varredura anterior
    historico: bool = False                                           # o histórico do git foi lido

    def fechado(self, r: Resultado, a: Achado) -> dict | None:
        """A decisão que tira o achado das contas: aceito por uma pessoa, dentro da validade, ou descartado por leitura."""
        decisao = self.decisoes.get(r.identidade, {}).get(a.chave)
        return decisao if decisao and decisao["tipo"] != "confirmado" and (not decisao.get("ate") or decisao["ate"] >= f"{self.quando:%Y-%m-%d}") else None

    def abertos(self, r: Resultado) -> list[Achado]:
        return [a for a in r.achados if not self.fechado(r, a)]


def crucial(a: Achado) -> bool:
    """O que interrompe quem está fazendo outra coisa: provado, crítico e, em pacote, já explorado de verdade. A falha explorada
    do servidor entra mesmo a confirmar: a resposta não está no código e cada dia conta."""
    return a.gravidade == "critica" and (a.certeza == PROVADO and (a.regra != "pacote-vulneravel" or KEV in a.detalhe) or a.regra == "servidor-com-falha-explorada")


def sem_login(a: Achado) -> bool:
    return bool(a.caminho) and "(sem login)" in a.caminho[0]


def para_hoje(v: Varredura) -> list[tuple[Resultado, list[Achado]]]:
    """Os cruciais, já agrupados: primeiro o que a internet alcança sem login, e nele o que executa código."""
    grupos = [(r, g) for r in v.resultados for g in juntar([a for a in v.abertos(r) if crucial(a)])]
    peso = {"template-de-entrada": 0, "codigo-dinamico": 0, "comando-do-sistema": 0, "desserializacao-insegura": 1, "sql-concatenado": 2}
    return sorted(grupos, key=lambda x: (not sem_login(x[1][0]), peso.get(x[1][0].regra, 3), not x[1][0].caminho, x[0].nome.lower()))


def portas_abertas(r: Resultado) -> list[portas_cs.Porta]:
    """Sem as que não protegem nada por natureza (saúde, versão, arquivo estático)."""
    return [p for p in r.portas if p.aberta and not portas_cs.RE_PORTA_INOFENSIVA.search(p.rota)]


# ---------------------------------------------------------------- caminhos de ataque
@dataclass
class Cadeia:
    titulo: str
    historia: str
    elos: list[tuple[Resultado, Achado]]


def _de_fora(a: Achado) -> bool:
    return a.certeza == PROVADO and bool(a.caminho)


def _alcancavel(a: Achado) -> bool:
    return bool(a.caminho) or a.certeza == PROVADO


def _chave_de_assinatura(a: Achado) -> bool:
    return bool(re.search(r"(?i)jwt|chave que assina|token_?(?:secret|key)|signing|secret_?key|symmetric", f"{a.trecho} {a.detalhe}"))


_SSRF = {"requisicao-para-url-de-entrada", "html-para-documento", "xml-com-entidade-externa"}
_IAM = lambda a: "IAM" in a.detalhe or "administrador" in a.detalhe
# (título, elos: (regras, filtro), pode ser em outro repositório?, história). Todos os elos precisam existir.
MODELOS = (
    ("Do endereço que o usuário manda até a credencial da AWS", ((_SSRF, _de_fora, False), ({"nuvem-aberta"}, lambda a: "IMDSv1" in a.detalhe, True)),
     "O servidor busca o endereço que vem na requisição. Apontado para `169.254.169.254`, ele devolve a credencial da role da máquina, e o ataque continua na AWS com a permissão da aplicação."),
    ("Da execução de código até a nuvem inteira", ((EXECUTAM - {"sql-concatenado"}, _de_fora, False), ({"nuvem-aberta"}, _IAM, True)),
     "O texto da requisição executa no servidor. Dali se lê a credencial da role, e a permissão larga abre os outros serviços da conta."),
    ("Da execução de código até a máquina", ((EXECUTAM - {"sql-concatenado"}, _de_fora, False), ({"container-fragil"}, lambda a: "root" in a.detalhe or "privileg" in a.detalhe.lower(), False)),
     "O texto da requisição executa no servidor, e o contêiner roda como root: sai mais fácil para a máquina e troca o que quiser dentro dele."),
    ("Da execução de código até o banco e os terceiros", ((EXECUTAM - {"sql-concatenado"}, _de_fora, False), ({"segredo-no-codigo"}, lambda a: a.certeza == PROVADO and a.linha > 0, False)),
     "Quem executa código no servidor lê os arquivos de configuração. As credenciais gravadas ali abrem os sistemas seguintes."),
    ("Do caminho de arquivo até as credenciais", (({"caminho-de-entrada", "xml-com-entidade-externa"}, _de_fora, False), ({"segredo-no-codigo"}, lambda a: a.certeza == PROVADO and a.linha > 0, False)),
     "A requisição escolhe o arquivo que o servidor lê. Com `../`, ela chega ao arquivo de configuração onde está a credencial."),
    ("Do SQL montado até o servidor do banco", (({"sql-concatenado"}, _de_fora, False), ({"banco-com-superusuario"}, _alcancavel, True)),
     "A requisição escreve parte do SQL, e a aplicação entra como administrador do banco: dali se lê tudo e se roda comando no servidor (`xp_cmdshell`, `COPY … FROM PROGRAM`)."),
    ("Da página até a conta do usuário", (({"html-sem-escape", "script-externo-sem-integridade"}, _alcancavel, False), ({"token-no-navegador"}, _alcancavel, False)),
     "Um script que entre na página lê o token guardado no navegador e usa a conta de outro lugar, sem a senha."),
    ("Do upload até a página do domínio", (({"upload-sem-controle"}, _alcancavel, False), ({"pasta-publicada"}, _alcancavel, False)),
     "O arquivo enviado fica numa pasta servida pela aplicação: um HTML ou SVG enviado roda com o domínio e o cookie da empresa."),
    ("Do login até o site do atacante", (({"redirecionamento-aberto"}, _alcancavel, False), ({"token-no-navegador", "segredo-na-url"}, _alcancavel, False)),
     "O endereço da empresa redireciona para onde o atacante quiser, e a credencial que vai na URL ou no navegador sai junto."),
    ("Do outro site até a sessão aberta", (({"cors-aberto"}, _alcancavel, False), ({"cookie-fragil", "csrf-desligado"}, _alcancavel, False)),
     "Um site qualquer, aberto no navegador de quem está logado, faz requisições com o cookie dele e lê a resposta."),
    ("Do cabeçalho forjado até a conta de outro", (({"identidade-por-cabecalho"}, _alcancavel, False), ({"proxy-confiado", "endpoint-sem-autenticacao", "api-sem-autenticacao"}, _alcancavel, False)),
     "A aplicação acredita no cabeçalho que diz quem é o usuário, e nada garante que ele veio do gateway: basta enviar o cabeçalho com o id de outra pessoa."),
    ("Do e-mail aberto até o golpe com o domínio da empresa", (({"email-de-entrada"}, sem_login, False),),
     "Sem login, qualquer um escolhe destinatário e conteúdo, e a mensagem sai do servidor da empresa: passa no SPF, no DKIM e na confiança de quem recebe."),
)


def _primeiros(r: Resultado, achados: list[Achado], regras: set[str], filtro, limite: int) -> list[tuple[Resultado, Achado]]:
    return [(r, a) for a in achados if a.regra in regras and filtro(a)][:limite]


def cadeias(v: Varredura) -> list[Cadeia]:
    abertos = {id(r): sorted((a for a in v.abertos(r) if not de_teste(a.arquivo)), key=lambda a: not sem_login(a)) for r in v.resultados}
    prontas: list[Cadeia] = []
    for r in v.resultados:
        for titulo, elos, historia in MODELOS:
            juntos = []
            for n, (regras, filtro, de_outro) in enumerate(elos):
                achou = _primeiros(r, abertos[id(r)], regras, filtro, 3 if n == 0 else 2)
                if not achou and de_outro:
                    achou = next((x for o in v.resultados if (x := _primeiros(o, abertos[id(o)], regras, filtro, 1))), [])
                if not achou:
                    break
                juntos += achou
            else:
                prontas.append(Cadeia(titulo, historia, juntos))
        # chave de assinatura no código: abre as portas que pedem login
        protegidas = [p for p in r.portas if p.acesso == portas_cs.PROTEGIDO]
        chaves = [(r, a) for a in abertos[id(r)] if a.linha and ((a.regra == "segredo-no-codigo" and _chave_de_assinatura(a) and a.gravidade in ("critica", "alta")) or
                                                                 (a.regra == "jwt-frouxo" and a.gravidade == "critica"))][:2]
        if chaves and protegidas:
            prontas.append(Cadeia("Do repositório até qualquer conta", f"Com a chave que assina o token, qualquer um emite um token de administrador válido: as {len(protegidas)} portas com login "
                                  f"deste repositório deixam de proteger (por exemplo {protegidas[0].assinatura}).", chaves))
    # a mesma credencial em mais de um repositório
    por_marca: dict[str, dict[str, tuple[Resultado, Achado]]] = defaultdict(dict)
    for r in v.resultados:
        for a in abertos[id(r)]:
            if a.marca and a.gravidade in ("critica", "alta"):
                por_marca[a.marca].setdefault(r.nome, (r, a))
    for usos in sorted(por_marca.values(), key=len, reverse=True):
        if len(usos) > 1:
            prontas.append(Cadeia(f"A mesma credencial em {len(usos)} repositórios", "Quem lê um deles entra nos sistemas dos outros. Troque uma vez e separe: uma credencial por aplicação.", list(usos.values())[:8]))
    # SSRF em um, APIs sem login nos outros: a rede interna deixa de proteger
    buscam = [x for r in v.resultados for x in _primeiros(r, abertos[id(r)], {"requisicao-para-url-de-entrada"}, _de_fora, 1)]
    for r, a in buscam:
        internas = [x for o in v.resultados if o is not r for x in _primeiros(o, abertos[id(o)], {"api-sem-autenticacao"}, _alcancavel, 1)]
        if internas:
            prontas.append(Cadeia("Da internet até as APIs internas", f"{r.nome} busca o endereço que vier na requisição e está dentro da rede: por ele se chama {len(internas)} API(s) que não pedem login "
                                  "porque \"só respondem para dentro\".", [(r, a), *internas[:6]]))
    return sorted(prontas, key=lambda c: not sem_login(c.elos[0][1]))


# ---------------------------------------------------------------- texto
def onde(a: Achado, marca: str = "`") -> str:
    return f"{marca}{a.arquivo}:{a.linha}{marca}" if a.linha else f"{marca}{a.arquivo}{marca} (histórico do git)"


def _codigo(texto: str) -> str:
    texto = texto.replace("|", "¦").strip()
    return f"`` {texto} ``" if "`" in texto else f"`{texto}`"


def juntar(achados: list[Achado]) -> list[list[Achado]]:
    """Mesma regra, arquivo e explicação viram uma entrada só: doze senhas num arquivo são um problema, não doze."""
    grupos: dict[tuple, list[Achado]] = {}
    for a in achados:
        generico = re.sub(r"`[^`]*`", "`…`", a.detalhe) if a.regra == "segredo-no-codigo" else a.detalhe
        grupos.setdefault((a.regra, a.arquivo, a.gravidade, a.certeza, generico, tuple(a.caminho[:1])), []).append(a)
    return list(grupos.values())


def _entrada(grupo: list[Achado], novos: set[str]) -> list[str]:
    a, linhas = grupo[0], []
    outras = [str(x.linha) for x in grupo[1:] if x.linha]
    marca = " **(novo)**" if any(x.chave in novos for x in grupo) else ""
    linhas.append(f"- {ROTULO[a.gravidade]} · {onde(a)}" + (f" e mais {len(grupo) - 1} no mesmo arquivo (linhas {', '.join(outras[:12])}{'…' if len(outras) > 12 else ''})" if len(grupo) > 1 else "") +
                  f"{marca} · chave {a.chave}")
    linhas.append(f"  {_codigo(a.trecho)}")
    if a.detalhe:
        linhas.append(f"  {a.detalhe}")
    if a.caminho:
        linhas.append(f"  Como se chega: {' → '.join(a.caminho)}" + (f" (e por mais {len(a.portas) - 1} porta(s))" if len(a.portas) > 1 else ""))
    return linhas


def placar(achados: list[Achado]) -> str:
    conta = Counter(a.gravidade for a in achados)
    return ", ".join(f"{conta[g]} {ROTULO[g].lower()}{'s' if conta[g] != 1 else ''}" for g in GRAVIDADES if conta[g]) or "nada"


def _cabeca(v: Varredura) -> list[str]:
    todos = [a for r in v.resultados for a in v.abertos(r)]
    provados, a_ver = [a for a in todos if a.certeza == PROVADO], [a for a in todos if a.certeza == CANDIDATO]
    linhas = [f"# Varredura de segurança · {v.quando:%d/%m/%Y %H:%M}", "", f"Pasta: `{v.pasta}`", f"Lidos: {len(v.resultados)} repositório(s), {sum(r.arquivos for r in v.resultados)} arquivos. {v.base}", "",
              f"- Provados: {placar(provados)}.", f"- A confirmar: {placar(a_ver)}.", f"- Portas sem login: {sum(len(portas_abertas(r)) for r in v.resultados)} de {sum(len(r.portas) for r in v.resultados)}."]
    if v.comparada:
        linhas.append(f"- Desde a última varredura: {sum(len(x) for x in v.novos.values())} novo(s), {sum(len(x) for x in v.corrigidos.values())} corrigido(s).")
    if fechados := Counter(x["tipo"] for r in v.resultados for a in r.achados if (x := v.fechado(r, a))):
        linhas.append(f"- Fora das contas acima: {fechados['aceito']} aceito(s) por alguém do time e {fechados['descartado']} descartado(s) por leitura do código (seção 8).")
    linhas += ["", "\"Provado\" quer dizer que o código mostra a falha. \"A confirmar\" quer dizer que falta um fato que o código não mostra: quem grava o valor, o que o gateway bloqueia, se a credencial ainda vale.",
               "Nenhuma senha aparece aqui: só os primeiros caracteres e o tamanho. Mesmo assim, este arquivo é um mapa para quem quer entrar; não mande por e-mail nem ponha no repositório.", ""]
    if len(v.resultados) > 1:
        linhas += ["| Repositório | Críticas | Altas | Médias | Baixas | A confirmar | Portas sem login |", "|---|---|---|---|---|---|---|"]
        for r in sorted(v.resultados, key=lambda r: tuple(-sum(a.gravidade == g and a.certeza == PROVADO for a in v.abertos(r)) for g in GRAVIDADES)):
            c = Counter(a.gravidade for a in v.abertos(r) if a.certeza == PROVADO)
            linhas.append(f"| {r.nome} | {c['critica']} | {c['alta']} | {c['media']} | {c['baixa']} | {sum(a.certeza == CANDIDATO for a in v.abertos(r))} | {len(portas_abertas(r))} de {len(r.portas)} |")
        linhas.append("")
    return linhas


def _hoje(v: Varredura) -> list[str]:
    linhas, n = ["## 1. Resolver hoje", ""], 0
    explicadas: set[str] = set()
    for n, (r, grupo) in enumerate(para_hoje(v), 1):
        regra = REGRAS[grupo[0].regra]
        linhas += [f"### {n}. {r.nome}: {regra.titulo}", "", *_entrada(grupo, v.novos.get(r.identidade, set())), ""]
        if grupo[0].regra not in explicadas:
            linhas += [f"**O que um invasor faz:** {regra.ataque}", "", f"**Conserto:** {regra.conserto}", ""]
            explicadas.add(grupo[0].regra)
    return linhas + ([] if n else ["Nada crítico e provado. Comece pelas portas sem login (seção 3) e pelas altas de cada repositório.", ""])


def _caminhos(v: Varredura) -> list[str]:
    prontas = cadeias(v)
    linhas = ["## 2. Caminhos de ataque", "", "Falhas que se completam. Quebrar um elo já interrompe o caminho; comece pelo primeiro, que é a entrada.", ""]
    for n, c in enumerate(prontas, 1):
        linhas += [f"### 2.{n} {c.titulo}", "", c.historia, ""]
        linhas += [f"{i}. {r.nome} · {onde(a)} · {REGRAS[a.regra].titulo}" + (f" · {' → '.join(a.caminho)}" if a.caminho else "") for i, (r, a) in enumerate(c.elos, 1)] + [""]
    return linhas + ([] if prontas else ["Nenhuma combinação das falhas achadas forma um caminho conhecido.", ""])


def _portas(v: Varredura) -> list[str]:
    linhas = ["## 3. Portas sem login", "", "Toda rota que o código deixa chamar sem credencial. O gateway ou o nginx pode barrar antes, e isso o código não mostra: confirme de fora da rede.", "",
              "```powershell", "# 401 ou 403: fechada. 200, 400, 404, 415 ou 500 passou da autenticação. Rota que altera dado: teste em homologação.",
              'curl.exe -s -o NUL -w "%{http_code}`n" -X GET https://SEU-HOST/a-rota', "```", ""]
    alguma = False
    for r in v.resultados:
        abertas = portas_abertas(r)
        if not abertas:
            continue
        alguma = True
        abertas.sort(key=lambda p: (not p.alcanca, p.acesso == portas_cs.ANONIMO_DECLARADO, not portas_cs.RE_ALTERA.match(p.verbo), p.arquivo, p.linha))
        linhas += [f"### {r.nome}: {len(abertas)} de {len(r.portas)}", "", "| Porta | Onde | O que se sabe |", "|---|---|---|"]
        for p in abertas[:PORTAS_POR_REPO]:
            notas = ["alcança: " + ", ".join(REGRAS[x].titulo.lower() for x in p.alcanca[:3])] if p.alcanca else []
            notas += [p.motivo or "aberta de propósito"] if p.acesso == portas_cs.ANONIMO_DECLARADO else []
            notas += [f"`[Authorize]` comentado na linha {p.comentada}"] if p.comentada else []
            notas += ["altera dado"] if portas_cs.RE_ALTERA.match(p.verbo) else []
            linhas.append(f"| {p.assinatura.replace('|', '¦')} | `{p.arquivo}:{p.linha}` | {'; '.join(notas).replace('|', '¦') or '—'} |")
        if len(abertas) > PORTAS_POR_REPO:
            linhas.append(f"| … mais {len(abertas) - PORTAS_POR_REPO} no anexo JSON | | |")
        linhas.append("")
    return linhas + ([] if alguma else ["Nenhuma: toda porta encontrada pede login, ou não há porta no código lido.", ""])


def _por_repositorio(v: Varredura) -> list[str]:
    linhas = ["## 4. Por repositório", "", "Provados, fora os que já estão na seção 1 e os pacotes, que estão na seção 5.", ""]
    for r in v.resultados:
        achados = [a for a in v.abertos(r) if a.certeza == PROVADO and not crucial(a) and a.regra not in DEPENDENCIAS]
        linhas += [f"### {r.nome}", "", f"Ramo `{r.ramo or '—'}`, commit {r.commit or '—'}. {', '.join(f'{n} {lingua}' for lingua, n in r.linguas.most_common(6)) or 'sem código conhecido'}.", ""]
        if r.erro:
            linhas += [f"**Uma parte da leitura não terminou ({r.erro}). O resto foi lido.**", ""]
        if (sumiram := v.corrigidos.get(r.identidade)):
            linhas += [f"Corrigidos desde {v.comparada.get(r.identidade, 'a última varredura')}: " + "; ".join(f"{REGRAS[x['regra']].titulo.lower() if x['regra'] in REGRAS else x['regra']} em `{x['arquivo']}`" for x in sumiram[:12]) +
                       (f"; e mais {len(sumiram) - 12}" if len(sumiram) > 12 else "") + ".", ""]
        linhas += _por_regra(achados, v.novos.get(r.identidade, set())) or ["Nada provado além do que já foi mostrado.", ""]
    return linhas


def _por_regra(achados: list[Achado], novos: set[str]) -> list[str]:
    linhas, por_regra = [], defaultdict(list)
    for a in achados:
        por_regra[a.regra].append(a)
    for regra, lista in sorted(por_regra.items(), key=lambda x: (min(GRAVIDADES.index(a.gravidade) for a in x[1]), x[0])):
        grupos = juntar(lista)
        linhas += [f"**{REGRAS[regra].titulo}** ({len(lista)}) · `{regra}`", ""]
        for grupo in grupos[:POR_REGRA]:
            linhas += _entrada(grupo, novos)
        linhas += [f"- … mais {len(grupos) - POR_REGRA} no anexo JSON."] if len(grupos) > POR_REGRA else []
        linhas.append("")
    return linhas


def _dependencias(v: Varredura) -> list[str]:
    linhas = ["## 5. Pacotes com falha conhecida", ""]
    juntos: dict[tuple[str, str], list[tuple[Resultado, Achado]]] = defaultdict(list)
    for r in v.resultados:
        for a in v.abertos(r):
            if a.regra in DEPENDENCIAS:
                juntos[(a.regra, a.trecho)].append((r, a))
    if not juntos:
        return linhas + [f"Nenhum, pela base usada. {v.base}", ""]
    linhas += ["| Pacote | Gravidade | Corrige em | Repositórios | Falhas |", "|---|---|---|---|---|"]
    ordenados = sorted(juntos.items(), key=lambda x: (x[0][0] != "pacote-malicioso", KEV not in x[1][0][1].detalhe, min(GRAVIDADES.index(a.gravidade) for _, a in x[1]), -len(x[1]), x[0][1]))
    for (regra, rotulo), usos in ordenados[:150]:
        a = min((a for _, a in usos), key=lambda a: GRAVIDADES.index(a.gravidade))
        corrige = re.search(r"Versão que resolve todas: ([^\s]+?)\.(?:\s|$)", a.detalhe)
        falhas = re.search(r"conhecida\(s\): ([^.]+(?:\.\d[^.]*)*)\.", a.detalhe)
        nota = "**MALICIOSO: remova e troque as credenciais da máquina que instalou.** " if regra == "pacote-malicioso" else "**Explorada em ataques reais.** " if KEV in a.detalhe else ""
        nota += "Só em desenvolvimento. " if "Só em desenvolvimento" in a.detalhe else ""
        linhas.append(f"| {rotulo} | {ROTULO[a.gravidade]} | {corrige.group(1) if corrige else '—' if regra == 'pacote-malicioso' else 'sem correção'} | {', '.join(dict.fromkeys(r.nome for r, _ in usos))} | "
                      f"{nota}{falhas.group(1) if falhas else a.detalhe[:120]} |")
    if len(ordenados) > 150:
        linhas.append(f"| … mais {len(ordenados) - 150} no anexo JSON | | | | |")
    return linhas + [""]


def _a_confirmar(v: Varredura) -> list[str]:
    linhas = ["## 6. A confirmar", "", "Rode `/seguranca` e o agente abre cada trecho, responde o que falta e registra a conclusão, que vale até o trecho mudar:", "",
              "- é falha: `python .harness/seguranca.py --confirmar <chave> --motivo \"<o que prova>\"`",
              "- não é: `python .harness/seguranca.py --descartar <chave> --motivo \"<o que prova>\"`",
              "- é, e alguém do time decidiu manter: `python .harness/seguranca.py --aceitar <chave> --quem \"<nome>\" --motivo \"<por quê>\" --ate <AAAA-MM-DD>`", ""]
    for r in v.resultados:
        achados = [a for a in v.abertos(r) if a.certeza == CANDIDATO and not crucial(a) and a.regra not in DEPENDENCIAS]
        if achados:
            linhas += [f"### {r.nome}", "", *_por_regra(achados, v.novos.get(r.identidade, set()))]
    return linhas


def _nao_lido(v: Varredura) -> list[str]:
    linhas = ["## 7. O que não foi analisado", ""]
    linhas += [f"- Base de fragilidades: {x}" for x in v.lacunas]
    for r in v.resultados:
        partes = [f"{n} arquivo(s) de {lingua}, sem leitor de código (só credenciais foram procuradas)" for lingua, n in r.sem_leitor.most_common(5)]
        partes += [f"{len(r.falhou_ler)} arquivo(s) que o leitor não entendeu: {'; '.join(r.falhou_ler[:3])}"] if r.falhou_ler else []
        partes += r.avisos + ([f"parte não lida: {r.erro}"] if r.erro else [])
        linhas += [f"- {r.nome}: {'; '.join(x.rstrip('.') for x in partes)}."] if partes else []
    if v.fora:
        linhas += ["", f"Pastas que ficaram de fora ({len(v.fora)}):", "", *[f"- `{caminho}`: {motivo}" for caminho, motivo in v.fora[:60]]]
    return linhas + ["", "A varredura lê código e configuração. Ela não chama os sistemas, não vê regra do gateway, grupo de segurança criado no console da AWS, permissão real da role nem falha de regra de negócio.", ""]


def _fechados(v: Varredura) -> list[str]:
    linhas, dia = [], lambda texto: "/".join(reversed(texto.split("-")))
    for r in v.resultados:
        for a in r.achados:
            if x := v.fechado(r, a):
                como = f"aceito por {x['quem']}" + (f" até {dia(x['ate'])}" if x.get("ate") else "") if x["tipo"] == "aceito" else f"descartado por leitura em {dia(x['em'])}"
                linhas.append(f"- {r.nome} · {onde(a)} · {REGRAS[a.regra].titulo}: {como}. {x['motivo']}")
    return ["## 8. Aceitos e descartados", "", *linhas, ""] if linhas else []


def _guia(v: Varredura) -> list[str]:
    usadas = {a.regra for r in v.resultados for a in v.abertos(r)} - DEPENDENCIAS
    linhas = ["## 9. Regras citadas", ""]
    for regra in sorted(usadas, key=lambda x: (GRAVIDADES.index(REGRAS[x].gravidade), REGRAS[x].titulo)):
        r = REGRAS[regra]
        linhas += [f"**{r.titulo}** · `{regra}` · {r.cwe} · {r.owasp}", f"Ataque: {r.ataque}", f"Conserto: {r.conserto}" + (f" Guia da OWASP: https://cheatsheetseries.owasp.org/cheatsheets/{r.folha}_Cheat_Sheet.html" if r.folha else ""), ""]
    return linhas


def escrever(v: Varredura) -> str:
    return "\n".join([*_cabeca(v), *_hoje(v), *_caminhos(v), *_portas(v), *_por_repositorio(v), *_dependencias(v), *_a_confirmar(v), *_nao_lido(v), *_fechados(v), *_guia(v)]).rstrip() + "\n"


def anexo(v: Varredura) -> dict:
    """Tudo, para o agente e para comparar: o Markdown corta listas longas, este não."""
    return {"quando": f"{v.quando:%Y-%m-%d %H:%M}", "pasta": v.pasta, "base": v.base, "repositorios": [
        {"nome": r.nome, "identidade": r.identidade, "raiz": r.raiz, "ramo": r.ramo, "commit": r.commit, "arquivos": r.arquivos, "segundos": r.segundos, "erro": r.erro, "avisos": r.avisos, "falhou_ler": r.falhou_ler,
         "portas": [{"porta": p.assinatura, "acesso": p.acesso, "motivo": p.motivo, "onde": f"{p.arquivo}:{p.linha}", "alcanca": p.alcanca} for p in r.portas],
         "achados": [{"chave": a.chave, "regra": a.regra, "cwe": REGRAS[a.regra].cwe, "gravidade": a.gravidade, "certeza": a.certeza, "onde": onde(a, ""), "trecho": a.trecho, "detalhe": a.detalhe,
                      "caminho": a.caminho, "portas": a.portas, **({"decisao": x} if (x := v.fechado(r, a)) else {})} for a in r.achados]} for r in v.resultados]}
