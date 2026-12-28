#!/usr/bin/env python3
"""Portao de escrita do harness, como hook PreToolUse do Claude Code.

Diferenca em relacao a regra estatica do Kiro: aqui o criterio deixa de ser
"alguem clicou em permitir" e passa a ser "existe trabalho aprovado que lista
este arquivo". O hook tambem fecha os canais de escrita pelo shell, inclusive
redirecionamento, que lista de comandos nao alcanca.

Contrato: recebe JSON em stdin, sai com 0 (libera) ou 2 (bloqueia, com o motivo
em stderr, que volta para o agente). Qualquer erro inesperado tambem bloqueia:
portao que falha, falha fechado.

Escrita que o portao julga (arquivo da lista aprovada, conhecimento humano em .harness/) sai
com `permissionDecision: allow` em stdout: o humano ja aprovou a lista, entao nao clica "allow"
a cada arquivo de uma reforma de centenas. A unica escrita que volta a perguntar e a de arquivo
marcado `[confirmar]` na linha da lista — o humano escolhe, na aprovacao, os arquivos sensiveis.

O envio tem um caminho so: `.harness/enviar.py`, que confere o que vai antes de cada passo. Commit, push e abertura de
PR/MR diretos sao recusados aqui com o comando certo na mensagem; comentario, issue e arquivo publicados por outra via
(`gh`, `glab`, API, MCP) passam pelo mesmo detector de dado sensivel.

Pacote que o repositorio ainda nao usa e conferido antes de instalar, e antes de entrar no arquivo de pacotes: nome que nao
existe, versao que nao existe, tirado do ar ou malicioso nao passa; o duvidoso (recem-criado, quase sem uso, abandonado) uma
pessoa decide. O `.harness/pacote_novo.py` faz a conferencia.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import sys
import tempfile
from pathlib import Path

# Windows resolve stdout/stderr pelo locale (cp1252 em pt-BR), e o motivo do
# bloqueio tem acento. Sem isto o texto chega ao agente em bytes que nao sao
# UTF-8 valido — e foi isso que quebrou testar_portao.py com stdout=None.
for _fluxo in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

FERRAMENTAS_DE_ESCRITA = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

# `Bash` e o nome no Claude Code CLI; o app de desktop expoe tambem `PowerShell`
# como ferramenta separada. Julgar so `Bash` deixava o canal de shell inteiro
# passar por fora do portao onde as duas existem.
FERRAMENTAS_DE_SHELL = {"Bash", "PowerShell"}

# Gerados: reconstruidos pelo pipeline. Escrita por agente e sempre erro.
#
# A lista precisa ser COMPLETA, nao apenas suficiente para bloquear. Quem nao
# esta aqui tambem e recusado, mas pela mensagem generica de artefato
# desconhecido — que manda "acrescente-o ao portao antes de escrever". Para um
# gerado, esse conselho abre o caminho de corromper plano e catalogo.
GERADOS = {
    "mapa-semantico.jsonl",
    "mapa-semantico.arquivado.jsonl",
    "catalogo.json",
    "catalogo.md",
    "plano-mapeamento.json",
    "plano-mapeamento.md",
    "campanha-atual.jsonl",
    "deriva.json",
    "deriva.md",
    "arquitetura.md",
    "saude.json",
    "saude.md",
    "seguranca.md",
    "saude-historico.json",
    "saude-historico.md",
    "topologia-repos.json",
    "topologia-repos.md",
    "pendentes.md",
    "transversais.md",
    "reclassificacoes.md",
    "eventos-orfaos.md",
    "falha-pipeline.md",
    "decisoes-arquitetura.json",
    # Produzido por extrair.py junto do catalogo; /topo ja o lista como gerado
    # que nao se edita. Estava na lista livre, entao o portao contradizia o
    # contrato e deixava passar.
    "estado-docs.json",
}

# Contrato e codigo do pipeline: o instalador os sobrescreve a cada publicacao,
# entao editar aqui e trabalho perdido. Bloqueia com o motivo certo.
DO_INSTALADOR = {
    "taxonomia-mapeamento.md",
    "modelos-mapeamento.json",
    "dominio-mapeamento.json",
    "referencia-harness.md",
    "exemplos-padrao.md",
    "checklist-sessao.md",
    "telemetria.md",
    "requirements.txt",
}

# Curadoria de fluxo: dado humano/agente, mas só entra validado pelo script, que
# confere que as pontas existem e grava o hash de cada uma. Editar à mão produziria
# ligação sem hash, que nunca viraria suspeita quando o código mudasse.
SO_POR_SCRIPT = {"arestas-curadas.jsonl", "padroes-fluxo.json"}
# Registro das consultas verificadas: só o validar_entrega --fechamento grava, depois da cascata verde e do registro
# completo no dossiê. Escrito à mão, valeria como "consulta tunada" sem prova nenhuma.
SO_PELO_VALIDADOR = {"consultas-verificadas.jsonl"}

# Árvore do /reuso-granular: o registro diz qual sessão é qual parte, e a entrega é o hash do
# que a parte entregou no --fechamento. Escritos à mão, liberariam escrita de outra parte ou
# esconderiam arquivo de parte alterado depois da entrega.
POR_SCRIPT_DA_ARVORE = (
    (re.compile(r"^sessoes-arvore\.json(\.tmp)?$"), "o hook de vínculo, ao digitar `/reuso-granular --parte <slug>`"),
    (re.compile(r"^trabalhos/[^/]+\.entrega\.json$"), "`python .harness/validar_entrega.py --fechamento` verde"),
    (re.compile(r"^trabalhos/[^/]+\.requisitos\.json$"), "`python .harness/requisitos_trabalho.py <slug>` sem lacuna"),
)
RE_TRABALHO_MD = re.compile(r"^trabalhos/([^/]+)\.md$")
RE_VEREDITO_APROVADO = re.compile(r"^\s*veredito:\s*aprovado\s*$", flags=re.MULTILINE)
RE_PAPEL_DA_ARVORE = re.compile(r"^\s*papel:\s*(raiz|parte)\b", flags=re.MULTILINE)

# Conhecimento humano e overlay: escrita livre dentro de .harness/.
#
# Espelha PIPELINE_SEMENTE do instalador (menos mapa-semantico.jsonl, que e
# overlay e so o planner toca). Divergir das duas listas foi o que bloqueava
# panorama.md, que /mapear manda atualizar no Encerramento.
PADROES_LIVRES = (
    re.compile(r"^eventos[-\w.]*\.jsonl$"),
    re.compile(r"^trabalhos/"),
    re.compile(r"^transcricoes/"),
    re.compile(r"^(anotacoes|regras|fluxos-e2e|vocabulario|jira|panorama)\.md$"),
    # Destinos que os comandos mandam escrever: /topo registra erro de extracao
    # em erros-extrator.md e /transcricao-contexto propoe vocabulario-pendente.md.
    re.compile(r"^(erros-extrator|vocabulario-pendente)\.md$"),
    re.compile(r"^telemetria[-\w.]*\.jsonl$"),
    # /avaliar-mapeamento: gabarito humano e envelopes da rodada lado a lado.
    # O prefixo `avaliacao-` e não `eventos-` é de propósito: envelope `eventos-*`
    # pendente trava o replanejamento, e avaliação nunca é aplicada ao mapa.
    re.compile(r"^gabarito-mapeamento\.jsonl$"),
    # validar_entrega.py: comandos fixados pelo humano quando a detecção não basta.
    re.compile(r"^validacao\.json$"),
    # Índices que o humano informou (FK, UK, índices de uma tabela que o catálogo não conhece): o agente pergunta e grava.
    re.compile(r"^indices-informados\.json$"),
    re.compile(r"^avaliacao-[\w.-]+\.jsonl$"),
)

# Escrita pelo shell: o portao nao consegue julgar o alvo, entao recusa o canal.
COMANDOS_DE_ESCRITA = re.compile(
    r"""(?ix)
    ^(
      set-content | add-content | clear-content | out-file | tee-object |
      new-item | copy-item | move-item | rename-item |
      cp | mv | tee | truncate | dd | install |
      sed\s+-i | perl\s+-[a-z]*i | cmd\s+/[ck] |
      invoke-expression | iex
    )\b
    """
)
# O que vem antes do comando e não muda o que ele é: `VAR=x cp`, `env cp`, `timeout 60 cp`, `$r = cp`, `\cp`. Lido só no
# início, deixava `FOO=1 cp a b` passar.
PREFIXO_DE_COMANDO = re.compile(r"^(?:(?:[A-Za-z_]\w*=\S*|env|command|nohup|time|timeout(?:\s+-\S+)*\s+\d\S*|exec|nice|sudo|do|then|else|elif|if|while|until|!)\s+|\$[\w:.]+\s*=\s*|\\(?=\w))+")
PASTA_DO_PROGRAMA = re.compile(r"^(?:[A-Za-z]:)?[\\/](?:[^\s\"'=]*[\\/])?(?=[\w.-]+(?:\s|$))")
PROGRAMA_CITADO = re.compile(r"""((?:^|[;&|({\n])\s*)(["'])[^"'\n]*[\\/]([\w.-]+)\2""")
# Quem executa outro comando: `xargs cp`, `find -exec mv`.
EXECUTA_OUTRO = re.compile(r"(?:^|\s)(?:xargs(?:\s+-\S+)*|-exec(?:dir)?)\s+(?P<resto>.+)$")
# Código inline (`python -c`, `node -e`, `bash -c`): julgado pelo conteúdo, como o script por heredoc.
FLAG_DE_CODIGO = {"python": r"-[A-Za-z]*c", "shell": r"-[A-Za-z]*c|--command", "powershell": r"(?i:-c(?:om?|omm?|omma?|omman?|ommand)?)", "outros": r"-[A-Za-z]*e|-p|--eval|--print"}
ARQUIVO_DE_PROGRAMA = re.compile(r"(?i)\.(?:pyw?|[mc]?js|ts|rb|pl|sh|bash|zsh|ps1)$")
REDIRECIONAMENTO = re.compile(r"(?<![0-9<>])>{1,2}(?!&)")
DOTNET_IO = re.compile(r"(?i)\[(system\.)?io\.file\]::")
# Tudo o que põe um comando novo em posição de rodar: linha, `&` sozinho (`2>&1` e `&>` não são), subshell, `$( )`, bloco e crase.
SEPARADORES = re.compile(r"\$\(|&&|(?<![<>&])&(?![&>])|[;|\n(){}`]")
CONTINUACAO = re.compile(r"\\\r?\n"), re.compile(r"`\r?\n")


HEREDOC = re.compile(r"<<-?\s*(?P<q>['\"]?)(?P<tag>[A-Za-z_]\w*)(?P=q)")
TEXTO_EM_BLOCO = re.compile(r"(?s)@(?P<q>['\"])\r?\n(?P<corpo>.*?)\r?\n(?P=q)@(?P<resto>[^\n]*)")  # o heredoc do PowerShell: @'…'@
# Saída descartada não grava arquivo: `>/dev/null`, `2>/dev/null`, `&>/dev/null`, `>NUL`.
SAIDA_DESCARTADA = re.compile(r"(?i)\d*&?>>?\s*(?:/dev/null|nul)\b")
ALVO_DE_REDIRECIONAMENTO = re.compile(r"(?<![0-9<>])>{1,2}\s*([^\s;&|<>]+)")
INTERPRETADORES_DE_SCRIPT = {"python", "python3", "py", "node", "ruby", "perl"}
INTERPRETADORES_DE_SHELL = {"bash", "sh", "zsh"}
# Script (heredoc ou `-c`) que grava, apaga ou executa outro programa: o corpo é código, e o portão não julga o alvo
# de dentro dele. Executar outro programa (subprocess, os.system, child_process) ou código montado em tempo de
# execução (exec, eval) esconderia a escrita do mesmo jeito.
ESCRITA_EM_SCRIPT = re.compile(
    r"open\([^)]*['\"][wax+]b?['\"]|\.write_text\(|\.write_bytes\(|\.write\(|writeFile|appendFile|createWriteStream|"
    r"shutil\.(?:copy|copy2|copyfile|move|rmtree|copytree)|os\.(?:remove|rename|replace|unlink|rmdir|makedirs|mkdir|"
    r"truncate|open|system|popen|exec\w*|spawn\w*)\b|\.unlink\(|\.mkdir\(|\.rename\(|\.touch\(|"
    r"File\.(?:Write|Append|Delete|Copy|Move)|"
    r"Set-Content|Add-Content|Out-File|Remove-Item|\bFileUtils\b|File\.(?:open|write|delete)|"
    r"\bsubprocess\b|\bPopen\b|\bpty\.|child_process|execSync|spawnSync|\bexec\(|\beval\(|"
    r"__import__|importlib|\bsystem\(|\bStart-Process\b|Invoke-Expression")


# Envio direto: o hook lê o comando antes de ele rodar, e em `git add x && git commit && git push` ainda não há o que conferir.
_REPO = r"(?:\s+(?:-r|--repo)[=\s]\s*\S+)*"
ENVIO_DIRETO = re.compile(
    rf"""(?ix)^(?:
      git(?:\.exe)?(?:\s+(?:(?:-c|--git-dir|--work-tree|--namespace)\s+\S+|-\S+))*\s+(?P<git>commit|push|send-email|send-pack|lfs\s+push|subtree\s+push|svn\s+dcommit)
      | gh(?:\.exe)?{_REPO}\s+pr{_REPO}\s+(?:create|new) | hub\s+pull-request | az\s+repos\s+pr\s+create
      | (?P<mr>glab(?:\.exe)?{_REPO}\s+mr{_REPO}\s+(?:create|new|for))
    )(?![\w-])""")
SEM_ENVIO = re.compile(r"(?i)\s(?:--help|-h)(?:\s|$)")
# Texto que sai por outra via: comentário, issue, release, chamada à API de quem hospeda o código.
PUBLICA_TEXTO = re.compile(
    rf"""(?ix)^(?:
      (?P<cli>gh(?:\.exe)?{_REPO}\s+(?:pr{_REPO}\s+(?:comment|edit|review|merge|close|reopen)|issue{_REPO}\s+(?:create|new|comment|edit|close)|release{_REPO}\s+(?:create|edit|upload)|gist\s+(?:create|new|edit)|api)
      | glab(?:\.exe)?{_REPO}\s+(?:mr{_REPO}\s+(?:note|comment|update|merge|close)|issue{_REPO}\s+(?:create|new|note|comment|update|close)|release{_REPO}\s+(?:create|upload)|snippet\s+create|api))
      | (?:curl|wget|invoke-restmethod|invoke-webrequest|irm|iwr|http|https)(?:\.exe)?
    )(?![\w-])""")
SERVIDOR_DO_TIME = re.compile(r"(?i)github|gitlab|bitbucket|dev\.azure|visualstudio\.com|atlassian|jira|confluence|slack|discord|webhook|/api/v4/|//git\.")
LE_SO = re.compile(r"(?i)^(?:gh|glab)(?:\.exe)?\s+api\b(?![\s\S]*(?:\s-[xf]|\s--(?:method|field|raw-field|input)))")
# `--body-file X` e `-d @X` publicam o conteúdo de X; `$(cat X)` também, mas nem todo `cat` do comando vai junto.
ARQUIVO_DO_TEXTO = re.compile(r"""(?i)(?:--(?:body-file|notes-file|description-file|input)[=\s]+|\s-(?:infile|t)\s+|(?:\s-[fd]\s*|--(?:data(?:-\w+)?|form|field|raw-field)[=\s]+)["']?(?:[\w\[\]-]+=)?@)["']?(?P<certo>[^\s"']+)"""
                              r"""|\b(?:cat|type|gc|get-content)\s+(?:-(?:raw|path)\s+)*["']?(?P<talvez>[^\s"'<>|;&)]+)""")
# Decisão de pessoa: liberar um achado, enviar para ramo compartilhado e juntar ou aprovar um PR/MR perguntam sempre.
DECISAO_DO_ENVIO = re.compile(r"""enviar\.py["']?\s+(?:(?P<liberar>liberar)\b|push\b[^;&|\n]*--direto\b)""")
JUNTA_PROPOSTA = re.compile(rf"(?i)^(?:gh(?:\.exe)?{_REPO}\s+pr{_REPO}\s+(?:merge|review\b.*\s(?:--approve|-a))|glab(?:\.exe)?{_REPO}\s+mr{_REPO}\s+(?:merge|accept|approve))(?![\w-])")
FERRAMENTA_QUE_JUNTA = re.compile(r"(?i)(?:merge|accept|approve)_?(?:pull|merge)_?request|auto_?merge")
# MCP que publica onde o time lê: hospedagem de código, ticket, wiki e chat. Agenda e e-mail têm o endereço de alguém por natureza.
FERRAMENTA_QUE_PUBLICA = re.compile(r"(?i)^mcp__(?!harness__)(?=.*(?:git|bitbucket|azure|devops|jira|atlassian|confluence|linear|notion|slack|teams|discord|pull_?request|merge_?request))"
                                    r".*(?:create|update|edit|add|push|commit|send|post|comment|reply|upload|write|publish|submit|merge|note)")


# Quem traz pacote para a máquina. Só abre o conferidor quando um deles aparece no comando.
GERENCIADOR = re.compile(r"(?i)(?<![\w.-])(?:p?npm|p?npx|yarn|bunx?|ng|dotnet|dnx|nuget|install-package|pip[\d.]*|pipx|uvx?|poetry|pdm)(?![\w-])")
ARQUIVO_DE_PACOTES = re.compile(r"(?i)(?:\.(?:cs|vb|fs)proj|\.props|\.targets|packages\.config|package\.json|dotnet-tools\.json|requirements[\w.-]*\.txt)$")


class Bloqueio(Exception):
    pass


def sem_literais(comando: str, barra_escapa: bool = True) -> str:
    """Esvazia o texto entre aspas antes de procurar canal de escrita, e mantém o que é código.

    `>` dentro de argumento citado nao redireciona nada, mas casava o padrao e bloqueava trabalho legitimo
    (`--responder fluxo "Controller > Handler > Repo"`). Aspas aninhadas exigem ler como o shell lê: em
    `"$(grep -E '<[^>]*>' f)"` o `$( )` dentro das aspas duplas é código, e as aspas simples dentro dele são
    texto de novo. Uma expressão regular de aspas cortava no lugar errado e deixava o `>` da expressão como
    redirecionamento. O conteúdo de `$( )` e de crases continua visível, então `"$(echo x > f)"` segue bloqueado.
    `barra_escapa`: no bash `\"` não fecha a aspa; no PowerShell a barra é só caractere (caminho do Windows)."""
    saida: list[str] = []
    pilha, parenteses = ["codigo"], [0]
    i, n = 0, len(comando)
    while i < n:
        c, topo = comando[i], pilha[-1]
        if topo == "simples":
            if c == "'":
                pilha.pop()
                saida.append(c)
            i += 1
            continue
        if topo == "dupla":
            if c == "\\" and barra_escapa and i + 1 < n:
                i += 2
                continue
            if c == '"':
                pilha.pop()
                saida.append(c)
            elif comando.startswith("$(", i):
                pilha.append("sub")
                parenteses.append(0)
                saida.append("$(")
                i += 2
                continue
            elif c == "`" and barra_escapa:
                pilha.append("crase")
                parenteses.append(0)
                saida.append(c)
            i += 1
            continue
        if c == "\\" and barra_escapa and i + 1 < n:
            saida.append(comando[i:i + 2])
            i += 2
            continue
        if c == "#" and (i == 0 or comando[i - 1] in " \t\n;"):  # comentário: o apóstrofo de `# don't` abriria uma aspa que esconde o resto
            i = comando.find("\n", i) if "\n" in comando[i:] else n
            continue
        if c in "'\"":
            pilha.append("simples" if c == "'" else "dupla")
        elif comando.startswith("$(", i):
            pilha.append("sub")
            parenteses.append(0)
            saida.append("$(")
            i += 2
            continue
        elif c == "(":
            parenteses[-1] += 1
        elif c == ")":
            if parenteses[-1]:
                parenteses[-1] -= 1
            elif topo == "sub":
                pilha.pop()
                parenteses.pop()
        elif c == "`" and barra_escapa:
            if topo == "crase":
                pilha.pop()
                parenteses.pop()
            else:
                pilha.append("crase")
                parenteses.append(0)
        saida.append(c)
        i += 1
    return "".join(saida)


def codigo_inline(comando: str) -> list[tuple[str, str]] | None:
    """[(interpretador, código)] de `python -c '...'`, `node -e`, `bash -c` e afins, em qualquer ponto do comando
    (inclusive depois de `VAR=x`). None quando o comando não se deixa ler e tem cara de código inline."""
    try:
        lexer = shlex.shlex(comando, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        palavras = list(lexer)
    except ValueError:
        return None if re.search(r"(?i)\s-(c|e|command)\b", comando) else []
    achados = []
    for indice, palavra in enumerate(palavras[:-1]):
        nome = re.sub(r"\.exe$", "", Path(palavra).name.lower())
        if nome == "eval":
            achados.append(("sh", palavras[indice + 1]))
        if nome not in INTERPRETADORES_DE_SCRIPT | INTERPRETADORES_DE_SHELL | {"pwsh", "powershell"}:
            continue
        familia = "shell" if nome in INTERPRETADORES_DE_SHELL else "python" if nome.startswith("py") else "powershell" if nome in ("pwsh", "powershell") else "outros"
        for seguinte in range(indice + 1, len(palavras) - 1):
            flag = palavras[seguinte]
            if re.fullmatch(FLAG_DE_CODIGO[familia], flag):
                achados.append((nome, palavras[seguinte + 1]))
                break
            if flag in ("-", "-m") or flag[:1] in ";&|()" or ARQUIVO_DE_PROGRAMA.search(flag):
                break
    return achados


def comandos_do_segmento(segmento: str) -> list[str]:
    """O comando do segmento sem prefixo (`VAR=x`, `env`, `nohup`) e o que `xargs`/`find -exec` executam."""
    limpo = PREFIXO_DE_COMANDO.sub("", segmento.strip())
    candidatos = [limpo]
    outro = EXECUTA_OUTRO.search(limpo)
    if outro:
        candidatos.append(PREFIXO_DE_COMANDO.sub("", outro.group("resto")))
    return [PASTA_DO_PROGRAMA.sub("", c) for c in candidatos]


def normalizar(comando: str, barra_escapa: bool) -> str:
    """Linha continuada vira uma só, e o programa citado pelo caminho inteiro (`& "C:\\…\\git.exe" push`) vira o nome dele."""
    return PROGRAMA_CITADO.sub(r"\1\3", CONTINUACAO[0 if barra_escapa else 1].sub(" ", comando))


def segmentos(comando: str) -> list[str]:
    return [p.strip() for p in SEPARADORES.split(comando) if p.strip()]


def separar_heredocs(comando: str) -> tuple[str, list[tuple[str, str]]]:
    """(comando sem os corpos dos heredocs, [(linha do comando que os abre, corpo)]).

    O corpo de `git commit -F - <<'EOF'` é a mensagem, e o de `cat <<'EOF'` é texto: dado, não comando. Lê-lo como
    shell recusava `<noreply@...>` num trailer ("redirecionamento") e `a > b` num script de análise. O que o portão
    julga é a linha que abre o heredoc; o corpo só é lido de novo quando é código (interpretador)."""
    saida, corpos, pendentes = [], [], []

    def em_bloco(m: re.Match) -> str:  # `@'…'@ | python -` é script; `commit -m @'…'@` é a mensagem
        corpos.append((m["resto"].lstrip(" |") + " <<", m["corpo"] + "\n"))
        return "''" + m["resto"]

    for linha in TEXTO_EM_BLOCO.sub(em_bloco, comando).split("\n"):
        if pendentes:
            if linha.strip() == pendentes[0]:
                pendentes.pop(0)
            else:
                corpos[-len(pendentes)] = (corpos[-len(pendentes)][0], corpos[-len(pendentes)][1] + linha + "\n")
            continue
        saida.append(linha)
        for marca in HEREDOC.finditer(linha):
            pendentes.append(marca["tag"])
            corpos.append((linha, ""))
    return "\n".join(saida), corpos


def interpretador_da_linha(linha: str) -> str:
    """Quem executa o heredoc como código, sem caminho nem extensão (`/usr/bin/python3` → python3). Com o arquivo do programa
    ou o módulo na linha (`python .harness/enviar.py commit -F - <<'EOF'`) o corpo é a entrada dele: dado, não código."""
    for segmento in segmentos(sem_literais(linha)):
        if "<<" in segmento:
            palavras = PREFIXO_DE_COMANDO.sub("", segmento.partition("<<")[0].strip()).split()
            for palavra in palavras[1:]:
                if palavra == "-":  # `python - arg <<EOF`: o corpo é o script
                    break
                if palavra == "-m" or ARQUIVO_DE_PROGRAMA.search(palavra):
                    return ""
            return re.sub(r"\.exe$", "", Path(palavras[0]).name.lower()) if palavras else ""
    return ""


def pastas_temporarias(entrada: dict) -> list[Path]:
    """Pasta temporária da SESSÃO (scratchpad): `<tmp>/claude-*/<projeto>/<sessão>/scratchpad` e as que o humano declara
    em HARNESS_PASTA_TEMP. Escrever ali não altera o repositório; o que o repositório sofrer por script lá gravado a
    detecção depois da escrita (PostToolUse) acusa."""
    pastas = [Path(p) for p in os.environ.get("HARNESS_PASTA_TEMP", "").split(os.pathsep) if p]
    sessao = re.sub(r"[^\w-]", "", str(entrada.get("session_id") or ""))
    if sessao:
        for base in {Path(tempfile.gettempdir()), Path("/tmp")}:
            if base.is_dir():
                pastas += [p for p in base.glob(f"claude-*/*/{sessao}/scratchpad") if p.is_dir()]
    return [p.resolve() for p in pastas]


def dentro_de(alvo: Path, pastas: list[Path]) -> bool:
    try:
        resolvido = alvo.resolve()
    except OSError:
        return False
    return any(resolvido == p or p in resolvido.parents for p in pastas)


def resolver_raiz(cwd: Path, alvo: Path | None) -> Path:
    """Raiz do repositorio: a pasta que CONTEM `.harness/`, nao o diretorio da sessao.

    Tomar o cwd como raiz era o defeito que bloqueava tudo quando a sessao estava dentro
    de `.harness/`: ali `raiz/.harness` vira `.harness/.harness`, nenhum caminho casa a
    lista livre, `trabalhos/` deixa de ser encontrado e ate a busca por trabalho aprovado
    olha na pasta errada. O agente recebia "rode /reuso" para um problema de diretorio, e
    concluia que o portao estava quebrado.

    Procura na ordem: CLAUDE_PROJECT_DIR, o cwd, e a pasta do proprio alvo — subindo os
    ancestrais de cada um. Sem achar, devolve o cwd e o portao segue fechando por falta
    de trabalho aprovado, que e o comportamento seguro.
    """
    candidatos = []
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        candidatos.append(Path(env))
    candidatos.append(cwd)
    if alvo is not None:
        candidatos.append(alvo if alvo.is_dir() else alvo.parent)
    for base in candidatos:
        try:
            base = base.resolve()
        except OSError:
            continue
        for p in (base, *base.parents):
            if (p / ".harness").is_dir():
                return p
    return cwd


def relativo_ao_harness(alvo: Path, raiz: Path) -> str | None:
    try:
        relativo = alvo.resolve().relative_to((raiz / ".harness").resolve())
    except (ValueError, OSError):
        return None
    return relativo.as_posix()


_ARVORES: dict[str, object] = {}


def pedido_do_mes(raiz: Path) -> str | None:
    """O pedido de atualizar a base de fragilidades e CVEs, ou None: em dia, adiado hoje pelo humano, ou harness antigo."""
    caminho = raiz / ".harness" / "base_seguranca.py"
    if not caminho.is_file():
        return None
    spec = importlib.util.spec_from_file_location("base_seguranca_portao", caminho)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["base_seguranca_portao"] = modulo
    spec.loader.exec_module(modulo)
    return modulo.pendencia()


def carregar_arvore(raiz: Path):
    """O `arvore_trabalhos.py` do núcleo instalado neste repositório (a leitura única da árvore), ou None sem ele."""
    caminho = raiz / ".harness" / "arvore_trabalhos.py"
    chave = str(caminho)
    if chave not in _ARVORES:
        modulo = None
        if caminho.is_file():
            nome = f"arvore_trabalhos_portao_{len(_ARVORES)}"
            spec = importlib.util.spec_from_file_location(nome, caminho)
            modulo = importlib.util.module_from_spec(spec)
            sys.modules[nome] = modulo
            spec.loader.exec_module(modulo)
        _ARVORES[chave] = modulo
    return _ARVORES[chave]


def trabalhos_aprovados(raiz: Path, sessao: str | None = None) -> list[Path]:
    """Trabalhos `aprovado` que autorizam escrita para ESTA sessão.

    Árvore do /reuso-granular: o raiz nunca autoriza; a parte autoriza com o raiz `particionado` e não pausado, e só
    para a sessão ligada a ela (várias partes rodam juntas no mesmo checkout, cada uma nos seus arquivos). Sem o
    módulo da árvore no núcleo instalado, trabalho com `papel:` não autoriza nada (falha fechada)."""
    pasta = raiz / ".harness" / "trabalhos"
    if not pasta.is_dir():
        return []
    arvore = carregar_arvore(raiz)
    todos = arvore.trabalhos(raiz / ".harness") if arvore else {}
    aprovados = []
    for arquivo in pasta.glob("*.md"):
        texto = arquivo.read_text(encoding="utf-8", errors="replace")
        if not RE_VEREDITO_APROVADO.search(texto):
            continue
        if lacunas_de_estado(arvore, texto):
            continue
        if arvore is None:
            if RE_PAPEL_DA_ARVORE.search(texto):
                continue
        elif arquivo.stem in todos and arvore.motivo_sem_autoridade(
                todos[arquivo.stem], raiz / ".harness", todos, sessao=sessao, conferir_sessao=True):
            continue
        aprovados.append(arquivo)
    return aprovados


def lacunas_de_estado(arvore, texto: str) -> list[str]:
    """Bugfix aprovado sem causa raiz `símbolo@hash` nem `porta:` não autoriza escrita (aprovado à mão ou de antes)."""
    conferir = getattr(arvore, "lacunas_estruturais", None) if arvore else None
    return conferir(texto) if conferir else []


def motivo_de_estado(raiz: Path, slug: str, alvo: Path, texto_novo: str) -> str | None:
    """Por que a escrita não pode levar o trabalho a `pendente`/`aprovado` (atestado do requisitos_trabalho.py)."""
    arvore = carregar_arvore(raiz)
    conferir = getattr(arvore, "motivo_para_estado", None) if arvore else None
    if conferir is None:
        return None
    anterior = arvore.ler(alvo).veredito if alvo.is_file() else ""
    return conferir(raiz / ".harness", slug, texto_novo, anterior)


def motivo_da_arvore(alvo: Path, raiz: Path, sessao: str | None = None) -> str | None:
    """Por que o trabalho da árvore que lista este arquivo não o libera para esta sessão (estado, raiz, sessão)."""
    arvore = carregar_arvore(raiz)
    if arvore is None:
        return None
    caminho, nome = _caminho_e_nome(alvo, raiz)
    pasta = raiz / ".harness"
    todos = arvore.trabalhos(pasta)
    motivos = []
    for trabalho in todos.values():
        texto = trabalho.texto.replace("\\", "/")
        if not cita(lista_fechada(texto) or texto, caminho, nome):
            continue
        if trabalho.papel == "parte" and trabalho.veredito != "aprovado":
            motivos.append(f"a parte {trabalho.slug} está em `{trabalho.veredito or '?'}` e só escreve em `aprovado`")
            continue
        if trabalho.papel not in ("raiz", "parte") and not RE_VEREDITO_APROVADO.search(texto):
            continue
        faltas = lacunas_de_estado(arvore, trabalho.texto)
        if faltas:
            motivos.append(f"o trabalho {trabalho.slug} está `aprovado` sem o que o estado exige ({'; '.join(faltas)}): "
                           "volte a `elaboracao` por /reuso --continuar")
            continue
        motivo = arvore.motivo_sem_autoridade(trabalho, pasta, todos, sessao=sessao, conferir_sessao=True)
        if motivo:
            motivos.append(motivo)
    return "; ".join(motivos) or None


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


def lista_fechada(texto: str) -> str | None:
    """A secao `Arquivos autorizados` do dossie, quando existir.

    O contrato de /reuso exige que o trabalho traga uma LISTA FECHADA de
    arquivos. Casar o nome no documento inteiro nao e lista fechada: um dossie
    que diga "nao altere `appsettings.json`" passava a AUTORIZAR appsettings.json,
    porque o nome aparece ali. Restringir a secao resolve, e o fallback para o
    documento inteiro existe so para nao invalidar trabalho aprovado antes desta
    regra — ali a semantica antiga continua valendo.
    """
    corpo = (secao_arquivos(texto) or "").strip()
    return corpo or None


RE_ABREVIADO = re.compile(r"^(?:\[(?![^/]*\])|(?:…|\.{1,3})?/)+")


def cita(texto: str, caminho: str, nome: str) -> bool:
    """O texto traz o caminho, o fim dele (`Pedidos/Criar.cs`, `…/Criar.cs`) ou so o nome. O mesmo nome em outra pasta nao
    conta: `web/package.json` na lista nao autoriza `api/package.json`, nem `src/Loja.csproj` autoriza `src/Loja.cs`."""
    com_pasta, fim = "/" in caminho, r"(?![\w-]|\.\w)"
    if re.search(rf"(?<![\w{'' if com_pasta else '/'}.-]){re.escape(caminho)}{fim}", texto):
        return True
    for m in re.finditer(rf"(?<![\w./-])((?:[^\s`\"'(),*]*/)?){re.escape(nome)}{fim}", texto):
        escrito = RE_ABREVIADO.sub("", m.group(1)) + nome
        if f"/{caminho}".endswith(f"/{escrito}"):
            return True
        if re.match(r"/|[A-Za-z]:/", m.group(1)) and escrito.endswith(f"/{caminho}"):  # caminho absoluto na lista
            return True
    return False


RE_CONFIRMAR = re.compile(r"\[confirmar\]", re.IGNORECASE)


def _caminho_e_nome(alvo: Path, raiz: Path) -> tuple[str, str]:
    try:
        return alvo.resolve().relative_to(raiz.resolve()).as_posix(), alvo.name
    except ValueError:
        return alvo.as_posix(), alvo.name


def autorizado_por_trabalho(alvo: Path, raiz: Path, sessao: str | None = None) -> Path | None:
    caminho, nome = _caminho_e_nome(alvo, raiz)
    for trabalho in trabalhos_aprovados(raiz, sessao):
        texto = trabalho.read_text(encoding="utf-8", errors="replace").replace("\\", "/")
        escopo = lista_fechada(texto) or texto
        if cita(escopo, caminho, nome):
            return trabalho
    return None


def pede_confirmacao(alvo: Path, raiz: Path, trabalho: Path) -> bool:
    """A linha da lista que cita o arquivo traz `[confirmar]`: o humano quer ver esta escrita."""
    caminho, nome = _caminho_e_nome(alvo, raiz)
    texto = trabalho.read_text(encoding="utf-8", errors="replace").replace("\\", "/")
    escopo = lista_fechada(texto) or texto
    return any(RE_CONFIRMAR.search(linha) for linha in escopo.splitlines() if cita(linha, caminho, nome))


def outro_repositorio(alvo: Path, raiz: Path) -> Path | None:
    """A raiz de OUTRO repositório com harness que contém o alvo (nunca a própria)."""
    try:
        base = alvo.resolve()
    except OSError:
        return None
    for p in (base, *base.parents):
        if (p / ".harness").is_dir():
            return None if p == raiz.resolve() else p
    return None


def raizes_adicionais() -> list[Path]:
    """Raízes que o HUMANO declarou em HARNESS_RAIZES_ADICIONAIS (variável de ambiente dele, não arquivo do repositório:
    o agente escreve em validacao.json, e uma raiz que ele mesmo pudesse acrescentar não seria portão)."""
    return [Path(p).resolve() for p in os.environ.get("HARNESS_RAIZES_ADICIONAIS", "").split(os.pathsep) if p]


def pastas_de_memoria() -> list[Path]:
    """Memória do Claude Code (`~/.claude/projects/<projeto>/memory/`): fora do repositório e nunca código dele."""
    bases = [Path(os.environ["CLAUDE_CONFIG_DIR"])] if os.environ.get("CLAUDE_CONFIG_DIR") else []
    bases.append(Path.home() / ".claude")
    return [b.resolve() / "projects" for b in bases]


def e_memoria(alvo: Path) -> bool:
    try:
        resolvido = alvo.resolve()
    except OSError:
        return False
    for base in pastas_de_memoria():
        try:
            partes = resolvido.relative_to(base).parts
        except ValueError:
            continue
        if len(partes) >= 3 and partes[1] == "memory":
            return True
    return False


def trabalho_da_arvore_em_outro_repositorio(alvo: Path, raiz: Path, outra: Path, sessao: str | None) -> str | None:
    """Sessão do raiz grava trabalho (`.harness/trabalhos/*.md`) nos repositórios listados em `repositorios:` do raiz.

    É a permissão a mais do /reuso-granular: o raiz cria as partes, leva respostas e sincroniza em todos os
    repositórios da árvore. Código, gerados e registros por script continuam fechados."""
    arvore = carregar_arvore(raiz)
    if arvore is None or not sessao:
        return None
    ligado = arvore.vinculo(raiz / ".harness", sessao)
    if not ligado or ligado.get("papel") != "raiz":
        return None
    try:
        relativo = alvo.resolve().relative_to((outra / ".harness" / "trabalhos").resolve())
    except (ValueError, OSError):
        return None
    if len(relativo.parts) != 1 or relativo.suffix != ".md":
        return None
    todos = arvore.trabalhos(raiz / ".harness")
    raizes = [todos[ligado["slug"]]] if ligado.get("slug") in todos else arvore.raizes_ativas(todos)
    for trabalho in raizes:
        if any(Path(r).expanduser().resolve() == outra.resolve() for r in trabalho.repositorios):
            return trabalho.slug
    return None


def julgar_escrita(alvo: Path, raiz: Path, temporarias: list[Path] | None = None,
                   sessao: str | None = None, texto_novo: str | None = None) -> tuple[str, str]:
    """(decisao, motivo) da escrita liberada: `allow`, ou `ask` para arquivo `[confirmar]`. Recusa levanta Bloqueio."""
    if temporarias and dentro_de(alvo, temporarias):
        return "allow", "portao do harness: pasta temporaria da sessao (fora do repositorio, nao o altera)"
    if e_memoria(alvo):
        return "allow", "portao do harness: memoria do Claude Code (fora do repositorio, nao o altera)"
    dentro = relativo_ao_harness(alvo, raiz)
    outra = outro_repositorio(alvo, raiz) if dentro is None else None
    if outra is not None:
        if outra in raizes_adicionais():
            return julgar_escrita(alvo, outra, temporarias, sessao, texto_novo)
        do_raiz = trabalho_da_arvore_em_outro_repositorio(alvo, raiz, outra, sessao)
        if do_raiz:
            return "allow", (f"portao do harness: trabalho da arvore {do_raiz} em {outra.name}, gravado pela sessao do "
                             "raiz")
        raise Bloqueio(
            f"{alvo} pertence a OUTRO repositorio com harness ({outra}); o portao desta sessao so libera a raiz dela ({raiz}). "
            f"Abra uma sessao do Claude Code em {outra} e faca la o /reuso ou a escrita (o portao dela le a lista dela), "
            "ou o humano declara essa pasta em HARNESS_RAIZES_ADICIONAIS (variavel de ambiente de quem abriu a sessao)."
        )
    if dentro is not None:
        for padrao, script in POR_SCRIPT_DA_ARVORE:
            if padrao.search(dentro):
                raise Bloqueio(f".harness/{dentro} so muda por {script}: e a arvore do /reuso-granular, e escrito a "
                               "mao liberaria escrita de outra parte.")
        nome = Path(dentro).name
        if nome in GERADOS:
            raise Bloqueio(
                f"{dentro} e GERADO pelo pipeline. Rode o script que o produz; "
                "evento de overlay entra pelo planner, nunca por escrita direta."
            )
        if nome in SO_PELO_VALIDADOR:
            raise Bloqueio(
                f"{dentro} só é gravado pelo `python .harness/validar_entrega.py --trabalho <slug> --fechamento` verde, "
                "com cada consulta não tunada registrada em `## Consultas` do trabalho. Escrever aqui à mão seria "
                "declarar consulta verificada sem prova."
            )
        if nome in SO_POR_SCRIPT:
            raise Bloqueio(
                f"{dentro} só muda pelo script que valida e guarda o hash das pontas: "
                "`python .harness/curar_fluxo.py` (ou harness_curar_aresta / harness_aprovar_padrao)."
            )
        if nome in DO_INSTALADOR or nome.endswith(".py"):
            raise Bloqueio(
                f"{dentro} vem do instalador e e sobrescrito na proxima publicacao. "
                "Defeito do harness nao se conserta de dentro deste repositorio: nao procure o "
                "harness-core nem grave correcao fora daqui. Registre no trabalho a saida e a "
                "evidencia como `decisao: aberta` e pare; o conserto e no repositorio do harness, "
                "seguido de reinstalacao."
            )
        trabalho_md = RE_TRABALHO_MD.match(dentro)
        if trabalho_md and texto_novo is not None:
            motivo = motivo_de_estado(raiz, trabalho_md.group(1), alvo, texto_novo)
            if motivo:
                raise Bloqueio(motivo)
        if any(padrao.search(dentro) for padrao in PADROES_LIVRES):
            return "allow", f"portao do harness: .harness/{dentro} e conhecimento humano"
        raise Bloqueio(
            f".harness/{dentro} nao e conhecimento humano conhecido pelo portao. "
            "Se for GERADO ou do pipeline, nao escreva: rode o script que o produz. "
            "So acrescente ao portao se for um artefato humano novo, e declare por que."
        )
    trabalho = autorizado_por_trabalho(alvo, raiz, sessao)
    if trabalho is None:
        try:
            alvo.resolve().relative_to(raiz.resolve())
            onde = str(alvo)
        except (ValueError, OSError):
            # Inclusive pasta temporaria: script gravado fora do repo e executado depois
            # alteraria o repo sem passar por este portao.
            onde = (f"{alvo} (fora do repositorio: o portao nao libera escrita fora dele, "
                    "nem em pasta temporaria)")
        da_arvore = motivo_da_arvore(alvo, raiz, sessao)
        raise Bloqueio(
            f"escrita em {onde} sem trabalho aprovado que autorize este arquivo. "
            f"Raiz do repositorio: {raiz}. "
            + (f"Arvore do /reuso-granular: {da_arvore}. " if da_arvore else "")
            + "Rode /reuso ate `veredito: aprovado` com a lista fechada de arquivos e depois /implementar."
        )
    try:
        pedido = pedido_do_mes(raiz)
    except Exception:  # defeito no lembrete não impede ninguém de trabalhar: aqui, e só aqui, erro libera (a sessão avisa ao abrir)
        pedido = None
    if pedido:
        raise Bloqueio(f"{pedido} O código volta a ser liberado assim que um dos dois comandos rodar.")
    if pede_confirmacao(alvo, raiz, trabalho):
        return "ask", (f"portao do harness: {alvo.name} esta marcado [confirmar] em trabalhos/{trabalho.name}; "
                       "o humano revisa esta escrita")
    return "allow", f"portao do harness: autorizado por trabalhos/{trabalho.name}"


def carregar_do_nucleo(raiz: Path, nome: str):
    """Módulo do núcleo instalado neste repositório (`enviar`, `pacote_novo`), ou None sem ele."""
    pasta = raiz / ".harness"
    if not (pasta / f"{nome}.py").is_file():
        return None
    if str(pasta) not in sys.path:
        sys.path.insert(0, str(pasta))
    return importlib.import_module(nome)


def conferir_publicacao(raiz: Path, partes: list[tuple[str, str, bool]]) -> None:
    """Barra texto com dado sensível a caminho de fora. Cada parte: onde está, o texto e se é o conteúdo de um arquivo."""
    if not (raiz / ".harness").is_dir():
        return
    envio = carregar_do_nucleo(raiz, "enviar")
    if envio is None:
        raise Bloqueio("falta o `.harness/enviar.py`, e sem ele este texto sairia desta maquina sem conferencia. Reinstale o harness.")
    if motivo := envio.motivo_do_texto(raiz, partes):
        raise Bloqueio(f"este texto sairia desta maquina.\n{motivo}")


def textos_do_comando(comando: str, tem_corpo: bool, pastas: tuple[Path, ...]) -> list[tuple[str, str, bool]]:
    """O comando que publica e o conteúdo dos arquivos que ele manda junto. Arquivo que não se consegue ler não sai."""
    visivel, partes = re.sub(r"\S*\.harness[\\/]\w+\.py", " ", comando), []
    for m in ARQUIVO_DO_TEXTO.finditer(comando):
        nome = m["certo"] or m["talvez"]
        caminho = next((c for p in pastas if (c := p / Path(nome).expanduser()).is_file()), None)
        if caminho:
            visivel = visivel.replace(nome, " ")  # o caminho fica nesta máquina; o que sai é o conteúdo
            partes.append((Path(nome).name, caminho.read_text(encoding="utf-8", errors="replace")[:1_000_000], False))
        elif m["certo"] and not (nome == "-" and tem_corpo):
            raise Bloqueio(f"nao consegui ler `{nome}`, que este comando publica, para conferir o texto. Grave o texto num arquivo e passe o caminho dele a partir da raiz do repositorio.")
    return [("comando", visivel, False), *partes]


def julgar_envio(comando: str, pastas: tuple[Path, ...], barra_escapa: bool = True) -> str:
    """Commit, push e PR/MR vão pelo `enviar.py`; o texto publicado por outra via é conferido aqui. `pastas`: a raiz e a atual.
    Devolve o que é decisão de pessoa, ou nada."""
    inteiro = normalizar(comando, barra_escapa)
    sem_corpos, corpos = separar_heredocs(inteiro)
    achado = DECISAO_DO_ENVIO.search(inteiro)
    decisao = "" if not achado else "liberar um achado de dado sensivel" if achado["liberar"] else "enviar direto para um ramo compartilhado, sem PR/MR,"
    for interprete, codigo in codigo_inline(sem_corpos) or []:
        if interprete in INTERPRETADORES_DE_SHELL | {"pwsh", "powershell"}:
            decisao = julgar_envio(codigo, pastas, interprete in INTERPRETADORES_DE_SHELL) or decisao
    for linha, corpo in corpos:
        if interpretador_da_linha(linha) in INTERPRETADORES_DE_SHELL:
            decisao = julgar_envio(corpo, pastas) or decisao
    publica = False
    for segmento in segmentos(sem_literais(sem_corpos, barra_escapa)):
        for candidato in comandos_do_segmento(segmento):
            if (direto := ENVIO_DIRETO.match(candidato)) and not SEM_ENVIO.search(candidato):
                passo = "commit -m \"<titulo>\" <arquivos>" if (direto["git"] or "").lower() == "commit" else "push" if direto["git"] else \
                    f"{'mr' if direto['mr'] else 'pr'} --titulo \"<titulo>\" --corpo-de <arquivo>"
                raise Bloqueio(f"o envio vai por `python .harness/enviar.py {passo}`, que confere credencial, hash, client id e dado pessoal no que "
                               "sobe, e so entao faz o passo. `python .harness/enviar.py conferir` mostra antes o que subiria.")
            if JUNTA_PROPOSTA.match(candidato):
                decisao = "juntar ou aprovar um PR/MR"
            achado = PUBLICA_TEXTO.match(candidato)
            publica |= bool(achado) and not LE_SO.match(candidato) and bool(achado["cli"] or SERVIDOR_DO_TIME.search(comando))
    if publica:
        conferir_publicacao(pastas[0], textos_do_comando(comando, bool(corpos), pastas))
    return decisao


def julgar_pacotes(raiz: Path, pedidos) -> str:
    """Recusa o pacote que não se instala e devolve o que é decisão de pessoa, ou nada. `pedidos`: do módulo para a lista."""
    conferidor = carregar_do_nucleo(raiz, "pacote_novo")
    if conferidor is None or not (novos := pedidos(conferidor)):
        return ""
    pareceres = conferidor.conferir_todos(novos, raiz)
    if recusados := [str(p) for p in pareceres if p.nivel == conferidor.RECUSA]:
        raise Bloqueio(f"pacote recusado antes de instalar. {' | '.join(recusados)}. Confira outro nome ou versao com `python .harness/seguranca.py --pacote <ecossistema>/<nome>`.")
    duvidas = [str(p) for p in pareceres if p.nivel == conferidor.DUVIDA]
    return f"trazer pacote com ressalva ({' | '.join(duvidas)})" if duvidas else ""


def pacotes_do_comando(comando: str, raiz: Path, cwd: Path, barra_escapa: bool) -> str:
    if not GERENCIADOR.search(comando):
        return ""
    sem_corpos, corpos = separar_heredocs(normalizar(comando, barra_escapa))
    trechos = [sem_corpos, *(corpo for linha, corpo in corpos if interpretador_da_linha(linha) in INTERPRETADORES_DE_SHELL)]
    return julgar_pacotes(raiz, lambda m: [p for t in trechos for p in m.do_comando(t, barra_escapa, (raiz, cwd))])


def pacotes_do_arquivo(ferramenta: str, argumentos: dict, alvo: Path, raiz: Path) -> str:
    if not ARQUIVO_DE_PACOTES.search(alvo.name):
        return ""
    antes = alvo.read_text(encoding="utf-8-sig", errors="replace") if alvo.is_file() else ""
    return julgar_pacotes(raiz, lambda m: m.mudou_no_arquivo(alvo.name, antes, depois_da_edicao(ferramenta, argumentos, alvo)))


def perguntar(decisao: str) -> None:
    if decisao:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                                 "permissionDecisionReason": f"portao do harness: {decisao} e decisao de uma pessoa"}}, ensure_ascii=False))


def textos_da_ferramenta(valor, onde: str = "texto", arquivo: bool = False) -> list[tuple[str, str, bool]]:
    """Cada texto dos argumentos. O conteúdo de um arquivo leva o caminho dele, que diz como lê-lo."""
    if isinstance(valor, str):  # o nome do argumento vai junto: `sha: 3f2a…` é um commit, `password: …` é uma senha
        return [(onde, valor if arquivo else f"{onde}: {valor}", arquivo)] if valor.strip() else []
    if isinstance(valor, list):
        return [t for item in valor for t in textos_da_ferramenta(item, onde, arquivo)]
    if not isinstance(valor, dict):
        return []
    caminho = next((valor[c] for c in ("path", "file_path", "filePath", "filename", "file_name") if isinstance(valor.get(c), str)), "")
    return [t for chave, item in valor.items()
            for t in (textos_da_ferramenta(item, caminho, True) if caminho and chave in ("content", "contents", "text", "data") else textos_da_ferramenta(item, chave))]


def julgar_shell(comando: str, temporarias: list[Path] | None = None, barra_escapa: bool = True) -> None:
    comando = normalizar(comando, barra_escapa)
    sem_corpos, corpos = separar_heredocs(comando)
    inline = codigo_inline(sem_corpos)
    if inline is None:
        raise Bloqueio("comando com codigo inline (-c/-e) que o portao nao consegue ler (aspas sem fechar). "
                       "Use um heredoc ou Write/Edit.")
    for interprete, codigo in inline:
        if interprete in INTERPRETADORES_DE_SHELL | {"pwsh", "powershell"}:
            julgar_shell(codigo, temporarias, interprete in INTERPRETADORES_DE_SHELL)
        elif achado := ESCRITA_EM_SCRIPT.search(codigo):
            raise Bloqueio(
                f"o codigo inline de {interprete} grava, apaga ou executa outro programa (`{achado.group(0)}`): o "
                "portao nao julga o alvo de dentro dele. Leia e analise a vontade; para escrever, use Write/Edit."
            )
    for segmento in segmentos(SAIDA_DESCARTADA.sub(" ", sem_literais(sem_corpos, barra_escapa))):
        alvos = ALVO_DE_REDIRECIONAMENTO.findall(segmento)
        so_temporarios = bool(alvos) and bool(temporarias) and all(
            Path(a).is_absolute() and dentro_de(Path(a), temporarias) for a in alvos)
        if DOTNET_IO.search(segmento) or (REDIRECIONAMENTO.search(segmento) and not so_temporarios):
            raise Bloqueio(
                "escrita em arquivo pelo shell (redirecionamento ou IO.File). "
                "Use Write/Edit: so eles passam pelo portao. Redirecionar para /dev/null, para a pasta temporaria da "
                "sessao (caminho absoluto) ou para heredoc sem alvo de arquivo e liberado."
            )
        for candidato in comandos_do_segmento(segmento):
            if COMANDOS_DE_ESCRITA.match(candidato):
                raise Bloqueio(
                    f"comando de escrita pelo shell bloqueado: {candidato.split()[0]}. Use Write/Edit."
                )
    for linha, corpo in corpos:
        interprete = interpretador_da_linha(linha)
        if interprete in INTERPRETADORES_DE_SHELL:
            julgar_shell(corpo, temporarias)
        elif interprete in INTERPRETADORES_DE_SCRIPT and (achado := ESCRITA_EM_SCRIPT.search(corpo)):
            raise Bloqueio(
                f"o script lido do stdin ({interprete}) grava, apaga ou executa outro programa (`{achado.group(0)}`): "
                "o portao nao julga o alvo de dentro dele. Leia e analise por heredoc a vontade; para escrever, use "
                "Write/Edit."
            )


def texto_resultante(ferramenta: str, argumentos: dict, alvo: Path) -> str | None:
    """O texto que Write/Edit/MultiEdit deixa num trabalho do /reuso: o portão julga a mudança de veredito."""
    if not RE_CAMINHO_TRABALHO.search(str(alvo)) or ferramenta not in ("Write", "Edit", "MultiEdit"):
        return None
    return depois_da_edicao(ferramenta, argumentos, alvo)


def depois_da_edicao(ferramenta: str, argumentos: dict, alvo: Path) -> str:
    if ferramenta == "Write":
        return argumentos.get("content") or ""
    try:
        texto = alvo.read_text(encoding="utf-8", errors="replace")
    except OSError:
        texto = ""
    for edicao in (argumentos.get("edits") if ferramenta == "MultiEdit" else [argumentos]) or []:
        velho, novo = edicao.get("old_string") or "", edicao.get("new_string") or ""
        if velho:
            texto = texto.replace(velho, novo) if edicao.get("replace_all") else texto.replace(velho, novo, 1)
    return texto


RE_CAMINHO_TRABALHO = re.compile(r"[\\/]\.harness[\\/]trabalhos[\\/][^\\/]+\.md$")


def main() -> int:
    try:
        entrada = json.load(sys.stdin)
        ferramenta = entrada.get("tool_name", "")
        argumentos = entrada.get("tool_input") or {}
        cwd = Path(entrada.get("cwd") or ".")
        if ferramenta in FERRAMENTAS_DE_ESCRITA:
            caminho = argumentos.get("file_path") or argumentos.get("notebook_path")
            if not caminho:
                raise Bloqueio(f"{ferramenta} sem file_path: portao nao consegue julgar o alvo.")
            alvo = Path(caminho)
            alvo = alvo if alvo.is_absolute() else cwd / alvo
            raiz = resolver_raiz(cwd, alvo)
            decisao, motivo = julgar_escrita(alvo, raiz, pastas_temporarias(entrada),
                                             entrada.get("session_id"), texto_resultante(ferramenta, argumentos, alvo))
            if ressalva := pacotes_do_arquivo(ferramenta, argumentos, alvo, raiz):
                decisao, motivo = "ask", f"portao do harness: {ressalva} e decisao de uma pessoa"
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decisao,
                                                     "permissionDecisionReason": motivo}}, ensure_ascii=False))
        elif ferramenta in FERRAMENTAS_DE_SHELL:
            comando = argumentos.get("command", "")
            raiz, barra_escapa = resolver_raiz(cwd, None), ferramenta != "PowerShell"
            julgar_shell(comando, pastas_temporarias(entrada), barra_escapa)
            perguntar(" e ".join(filter(None, (julgar_envio(comando, (raiz, cwd), barra_escapa), pacotes_do_comando(comando, raiz, cwd, barra_escapa)))))
        elif FERRAMENTA_QUE_PUBLICA.match(ferramenta):
            conferir_publicacao(resolver_raiz(cwd, None), textos_da_ferramenta(argumentos))
            perguntar("juntar ou aprovar um PR/MR" if FERRAMENTA_QUE_JUNTA.search(ferramenta) else "")
        return 0
    except Bloqueio as erro:
        print(f"portao do harness: {erro}", file=sys.stderr)
        return 2
    except Exception as erro:  # falha fechada: portao quebrado nao libera escrita
        print(f"portao do harness falhou ({erro.__class__.__name__}: {erro}); escrita negada", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
