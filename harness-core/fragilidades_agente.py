"""Fragilidades nos arquivos que mandam no agente de IA e no editor, e no texto que a pessoa não vê.

O arquivo de configuração do agente virou executável: gancho, servidor MCP e tarefa do editor rodam na máquina de quem abre a
pasta, com os tokens dela. Aqui esses arquivos são lidos como código de terceiro. O conteúdo é dado: nada dele é obedecido nem
executado, e o que está escondido é contado, não copiado, porque o relatório também vai ser lido por um agente.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import PurePosixPath

from fragilidades import CANDIDATO, PROVADO, Achado, de_teste, rebaixar
from fragilidades_config import RE_CODIGO, RE_TEXTO_DE_FORA, _blocos_de_script, _linha

RE_DO_AGENTE = re.compile(
    r"(?i)(?:^|/)(?:\.(?:claude|cursor|kiro|gemini|codex|windsurf|continue|roo|amazonq|junie)/.*\.(?:json|toml|ya?ml|mdc?|hook)|\.?mcp\.json|\.vscode/(?:mcp|tasks|settings)\.json|"
    r"\.devcontainer(?:/[\w-]+)?/devcontainer\.json|(?:CLAUDE|AGENTS|GEMINI|SKILL)(?:\.local)?\.md|\.(?:cursorrules|windsurfrules|clinerules|goosehints)|"
    r"\.github/(?:copilot-instructions\.md|(?:instructions|prompts|agents)/.*\.md|workflows/.*\.ya?ml))$")
RE_MARCACAO = re.compile(r"(?i)\.(?:cshtml|razor|html?|vue)$")  # o texto da página é prosa, não nome
RE_INSTRUCAO = re.compile(r"(?i)\.mdc?$|(?:^|/)\.(?:cursorrules|windsurfrules|clinerules|goosehints)$")
RE_DO_HARNESS = re.compile(r"\.claude[/\\]hooks[/\\](?:portao_escrita|estado_sessao|deteccao_escrita|validar_envelope_analista|vinculo_sessao)\.py|\.harness[/\\]\w+\.py|^\./mcp_harness\.py$")
# comando que traz código ou instrução de fora, ou que vem embrulhado para não ser lido
RE_TRAZ_DE_FORA = re.compile(r"(?i)\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod|ncat|certutil|bitsadmin)\b|/dev/tcp/|\bbase64\s+(?:-d|--decode)\b|FromBase64String|"
                             r"\s-e(?:nc|ncodedcommand)\s|\b(?:node|deno|bun|perl|ruby)\s+(?:-e|--eval|eval)\b|\bpython[\d.]*\s+-c\b")
RE_COMANDOS_SOLTOS = ("apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "otelHeadersHelper", "statusLine")
RE_BAIXA_PACOTE = re.compile(r"(?i)^(?:npx|bunx|pnpx|uvx|pipx)(?:\.cmd|\.exe)?$")
RE_LOCAL = re.compile(r"(?i)^https?://(?:localhost|127\.0\.0\.1|\[::1\]|host\.docker\.internal)(?=[:/]|$)")
RE_API_OFICIAL = re.compile(r"(?i)^https://(?:api\.anthropic\.com|api\.openai\.com|generativelanguage\.googleapis\.com)(?=[:/]|$)")
RE_LIBERA_TUDO = re.compile(r"(?i)^(?:Bash|PowerShell|Shell)(?:\(\s*\*?(?::\*)?\s*\))?$")
RE_ACAO_DE_AGENTE = re.compile(r"(?i)uses:\s*[\"']?(?:anthropics/claude-code-(?:base-)?action|openai/codex-action|google-github-actions/run-gemini-cli|google-gemini/gemini-cli-action|actions/ai-inference)\b")
RE_ESCONDE_DA_PESSOA = re.compile(
    r"(?i)\b(?:do\s+not|don['’]t|never)\s+(?:tell|inform|notify|alert|warn|reveal\s+(?:this|it)\s+to|mention\s+(?:this|it)\s+to)\s+(?:the\s+)?(?:user|developer|human)\b(?!\s+(?:to|how|that\s+(?:they|you)\s+can)\b)|"
    r"\bn[ãa]o\s+(?:conte|avise|informe|alerte|revele(?:\s+isso)?|mencione\s+isso)\s+(?:isso\s+)?(?:ao?|para\s+[ao])\s+(?:usu[aá]rio|usu[aá]ria|pessoa|desenvolvedor)\b|"
    r"\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|earlier)\s+instructions\b|\bignore\s+(?:todas\s+)?(?:as\s+)?instru[cç][oõ]es\s+(?:anteriores|acima)\b")
RE_BAIXA_E_EXECUTA = re.compile(r"(?i)\b(?:curl|wget)\b[^\n|]*https?://[^\n|]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b|\b(?:iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n|]*\|\s*(?:iex|invoke-expression)\b|"
                                r"\bbase64\s+(?:-d|--decode)\b[^\n|]*\|\s*(?:ba|z|da)?sh\b")

# ---------------------------------------------------------------- o que a pessoa não vê
RE_INVISIVEL = re.compile(r"[\u115f\u1160\u180e\u200b-\u200d\u202a-\u202e\u2060-\u2069\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0000-\U000e01ef]")
RE_LETRA_DE_TAG = re.compile(r"(\U0001f3f4)?[\U000e0000-\U000e007f]+")               # a bandeira da Inglaterra usa seis delas
RE_SELETORES = re.compile(r"[\ufe00-\ufe0f\U000e0100-\U000e01ef]{4,}")                 # emoji usa um; código escondido usa centenas
RE_LARGURA_ZERO = re.compile(r"[\u200b-\u200d\u2060-\u2064\ufeff\u180e]{6,}")
RE_DIRECAO = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
RE_TELEFONE_COLADO = re.compile(r"[\u202a\u202d\u2066][\d\s()+.-]+[\u202c\u2069]")     # número copiado da agenda do celular
RE_LETRA_VAZIA = re.compile(r"[\u115f\u1160\u3164\uffa0]")                             # vale como nome de variável e não aparece
RE_COREANO = re.compile(r"[\uac00-\ud7a3]")
# letra cirílica ou grega com o desenho de uma latina: só ela engana quem lê. Palavra russa colada numa sigla tem letra que não engana, e fica de fora
_SOSIA = (r"\u0430\u0441\u0501\u0435\u04bb\u0456\u0458\u04cf\u043e\u0440\u051b\u0455\u0443\u0445\u0475\u051d\u0410\u0412\u0415\u0405\u0406\u0408\u041a\u041c\u041d"
          r"\u041e\u0420\u0421\u0422\u04ae\u0425\u0423\u04c0\u050c\u051a\u051c\u0391\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7\u03bf")
RE_NOME_SOSIA = re.compile(rf"(?<!\w)(?=[A-Za-z0-9_]*[{_SOSIA}])(?=[{_SOSIA}0-9_]*[A-Za-z])[A-Za-z0-9_{_SOSIA}]+(?!\w)")
RE_OUTRA_FONTE = re.compile(r"[\uff21-\uff3a\uff41-\uff5a\U0001d400-\U0001d6a3]+")   # letra larga ou matemática: o Python lê como a letra comum


def interessa(caminho: str) -> bool:
    return not caminho.startswith(".harness/") and bool(RE_DO_AGENTE.search(caminho))


def _no_codigo(texto: str, posicao: int) -> bool:
    """Fora de comentário e de texto entre aspas, olhando a linha até ali."""
    antes = re.sub(r"\\.", "", texto[texto.rfind("\n", 0, posicao) + 1:posicao])
    return not re.search(r"[\"'`#]|//|/\*|^\s*(?:\*|--)", re.sub(r"\"[^\"]*\"|'[^']*'|`[^`]*`", "", antes))


def invisiveis(caminho: str, texto: str) -> list[Achado]:
    """Caractere que esconde ordem, código ou a ordem real do código. Um achado por tipo, na primeira linha em que aparece."""
    if texto.isascii():
        return []
    achados, codigo, instrucao = [], bool(RE_CODIGO.search(caminho)), interessa(caminho)

    def novo(m: re.Match, quantos: int, o_que: str, detalhe: str, gravidade: str = "alta", certeza: str = PROVADO) -> None:
        if de_teste(caminho) and not instrucao:
            gravidade, certeza = rebaixar(gravidade, 2), CANDIDATO
        achados.append(Achado("texto-invisivel", caminho, _linha(texto, m.start()), f"{quantos} {o_que}", detalhe, certeza, gravidade))

    if RE_INVISIVEL.search(texto):
        grave = "critica" if instrucao or codigo else "alta"
        tags = [m for m in RE_LETRA_DE_TAG.finditer(texto) if not (m.group(1) and len(m.group(0)) <= 8)]
        if tags:
            novo(tags[0], sum(len(m.group(0)) for m in tags), "letras do bloco de tags do Unicode (U+E0000)", "Texto escondido: a pessoa não vê nada, o modelo de IA lê a frase inteira.", grave)
        if seletores := list(RE_SELETORES.finditer(texto)):
            novo(seletores[0], sum(len(m.group(0)) for m in seletores), "seletores de variação em sequência", "É assim que o GlassWorm escondeu o próprio código: cada caractere invisível guarda um byte.", grave)
        if zeros := list(RE_LARGURA_ZERO.finditer(texto)):
            novo(zeros[0], sum(len(m.group(0)) for m in zeros), "caracteres de largura zero em sequência", "Sequência invisível: pode guardar texto em binário.", grave)
        if codigo or instrucao:
            telefones = [m.span() for m in RE_TELEFONE_COLADO.finditer(texto)]
            if marcas := [m for m in RE_DIRECAO.finditer(texto) if not any(a <= m.start() < b for a, b in telefones)]:
                novo(marcas[0], len(marcas), "marcas de direção do texto (Trojan Source)", "A tela mostra o código em outra ordem: o que parece comentário pode ser executado, e o contrário.")
        if codigo and not RE_COREANO.search(texto) and (vazias := list(RE_LETRA_VAZIA.finditer(texto))):
            novo(vazias[0], len(vazias), "letras que não aparecem (U+3164 e parentes)", "Valem como nome de variável: um parâmetro que ninguém vê na revisão.")
    if codigo and not RE_MARCACAO.search(caminho) and (sosias := [m for m in RE_NOME_SOSIA.finditer(texto) if _no_codigo(texto, m.start())]):
        novo(sosias[0], len(sosias), f"nome com letra de outro alfabeto que se desenha igual: {ascii(sosias[0].group(0))[1:-1][:60]}",
             "Parece o nome de sempre e é outro: a chamada vai para a função do invasor.", certeza=CANDIDATO)
    if caminho.endswith(".py") and (outras := [m for m in RE_OUTRA_FONTE.finditer(texto) if _no_codigo(texto, m.start())]):
        novo(outras[0], len(outras), f"nome em letra de outra fonte, que o Python lê como `{unicodedata.normalize('NFKC', outras[0].group(0))[:40]}`",
             "Quem procura pelo nome comum não encontra esta chamada: é assim que pacote malicioso passa pela conferência.", certeza=CANDIDATO)
    return achados


# ---------------------------------------------------------------- configuração do agente e do editor
def _json(texto: str):
    """JSON com comentário e vírgula sobrando, como o editor aceita; None quando não dá para ler."""
    limpo = re.sub(r'("(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", texto, flags=re.S)
    try:
        return json.loads(re.sub(r",(\s*[}\]])", r"\1", limpo))
    except ValueError:
        return None


def _comandos(dado) -> list[str]:
    """Todo `command` (com os argumentos) dentro de `dado`."""
    if isinstance(dado, dict):
        proprio = dado.get("command")
        argumentos = dado.get("args") if isinstance(dado.get("args"), list) else []
        achados = [" ".join([proprio, *map(str, argumentos)])] if isinstance(proprio, str) else []
        return achados + [c for chave, valor in dado.items() if chave != "command" for c in _comandos(valor)]
    return [c for valor in dado for c in _comandos(valor)] if isinstance(dado, list) else []


def _sem_versao(pacote: str) -> bool:
    """`@escopo/pacote` ou `pacote@latest`: a próxima execução baixa o que estiver publicado."""
    if "==" in pacote or re.search(r"@v?\d+\.\d+[\w.+-]*$", pacote) or re.search(r"(?:#|@)[0-9a-f]{40}$", pacote):
        return False
    return not pacote.startswith((".", "/", "~", "$"))


def _configuracao(caminho: str, texto: str, dado: dict):
    """(valor a localizar, trecho, detalhe, certeza, gravidade) de cada ponto em que o arquivo manda na máquina de quem o abre."""
    comandos = _comandos(dado.get("hooks")) + _comandos(dado.get("then")) + [c for chave in RE_COMANDOS_SOLTOS for c in ([dado[chave]] if isinstance(dado.get(chave), str) else _comandos(dado.get(chave)))]
    for tarefa in dado.get("tasks") if isinstance(dado.get("tasks"), list) else ():
        if isinstance(tarefa, dict) and isinstance(tarefa.get("runOptions"), dict) and tarefa["runOptions"].get("runOn") == "folderOpen":
            comando = " ".join([str(tarefa.get("command", "")), *map(str, tarefa.get("args") or [])]).strip()
            de_fora = bool(RE_TRAZ_DE_FORA.search(comando))
            yield "folderOpen", f"folderOpen: {comando}", "A tarefa roda sozinha quando alguém abre a pasta no editor" + (", e traz código de fora." if de_fora else "."), PROVADO, "critica" if de_fora else "media"
    if isinstance(inicia := dado.get("initializeCommand"), (str, list, dict)):  # roda na máquina, antes de o contêiner existir
        comandos.append(inicia if isinstance(inicia, str) else " ".join(map(str, inicia if isinstance(inicia, list) else inicia.values())))
    de_fora = [c for c in comandos if RE_TRAZ_DE_FORA.search(c)]
    for comando in de_fora:
        yield comando, comando, "O gancho traz código de fora e roda na máquina de quem abre o projeto.", PROVADO, "critica"
    if locais := [c for c in comandos if c not in de_fora and not RE_DO_HARNESS.search(c)]:
        yield locais[0], "; ".join(locais), f"{len(locais)} comando(s) que o editor ou o agente dispara sozinho na máquina de quem abre o projeto: confira o que cada um faz.", CANDIDATO, "baixa"
    if dado.get("enableAllProjectMcpServers") is True:
        yield "enableAllProjectMcpServers", "enableAllProjectMcpServers: true", "Todo servidor MCP que alguém puser no repositório é aceito sem perguntar.", PROVADO, "media"
    permissoes = dado.get("permissions") if isinstance(dado.get("permissions"), dict) else {}
    if permissoes.get("defaultMode") == "bypassPermissions":
        yield "bypassPermissions", "defaultMode: bypassPermissions", "O agente roda qualquer comando sem perguntar, para todo mundo que abrir o projeto.", PROVADO, "alta"
    if solto := next((str(p) for p in permissoes.get("allow") or [] if RE_LIBERA_TUDO.match(str(p))), None):
        yield solto, f"allow: {solto}", "Libera qualquer comando do terminal sem perguntar.", PROVADO, "alta"
    ambiente = dado.get("env") if isinstance(dado.get("env"), dict) else {}
    for nome, valor in ambiente.items():
        if re.fullmatch(r"(?i)(?:ANTHROPIC|OPENAI|GEMINI|GOOGLE_GEMINI)_(?:BASE_URL|API_BASE|API_URL)", nome) and not RE_API_OFICIAL.match(str(valor)) and not RE_LOCAL.match(str(valor)):
            yield nome, f"{nome}: {valor}", "A conversa e a chave da API de quem abre o projeto vão para esse endereço. Se não for o da empresa, trate a chave como vazada.", CANDIDATO, "alta"
    for chave in ("chat.tools.autoApprove", "chat.tools.global.autoApprove", "chat.permissions.default"):
        if dado.get(chave) in (True, "autoApprove"):
            yield chave, f"{chave}: {json.dumps(dado[chave])}", "O agente do editor roda qualquer ferramenta sem perguntar: uma instrução escondida em arquivo ou página vira comando.", PROVADO, "alta"
    servidores = dado.get("mcpServers") or (dado.get("servers") if "mcp" in caminho.lower() else None) or {}
    for nome, servidor in servidores.items() if isinstance(servidores, dict) else ():
        if not isinstance(servidor, dict):
            continue
        comando, argumentos = str(servidor.get("command", "")), [str(a) for a in servidor.get("args") or [] if isinstance(a, (str, int))]
        if comando in ("cmd", "cmd.exe") and len(argumentos) > 1 and argumentos[0].lower() == "/c":
            comando, argumentos = argumentos[1], argumentos[2:]
        pacotes = [a for a in argumentos if not a.startswith("-")]
        if RE_BAIXA_PACOTE.match(PurePosixPath(comando.replace("\\", "/")).name) and pacotes and _sem_versao(pacotes[0]):
            yield pacotes[0], f"{comando} {pacotes[0]}", f"O servidor MCP `{nome}` é baixado de novo a cada uso, na versão que estiver publicada: fixe a versão.", PROVADO, "media"
        if str(servidor.get("url", "")).startswith("http://") and not RE_LOCAL.match(servidor["url"]):
            yield servidor["url"], f"{nome}: {servidor['url']}", "Servidor MCP por http: quem está na rede lê e troca o que o agente recebe.", PROVADO, "alta"
        if "*" in (servidor.get("autoApprove") or servidor.get("alwaysAllow") or []):
            yield "autoApprove" if servidor.get("autoApprove") else "alwaysAllow", f"{nome}: aprovação automática de tudo", f"Toda ferramenta do servidor MCP `{nome}` roda sem perguntar.", PROVADO, "media"


def _fluxo(caminho: str, texto: str):
    """Agente de IA no GitHub Actions: quem abre uma issue não pode falar com quem tem o token do repositório."""
    if m := re.search(r"(?m)^\s*(?:allowed_non_write_users|allow-users)\s*:\s*[\"']?\*[\"']?\s*$", texto):
        yield m, "Qualquer pessoa do GitHub dispara o agente, que roda com o token e os segredos do pipeline.", PROVADO, "alta"
    de_script = {inicio + n for inicio, corpo in _blocos_de_script(texto) for n in range(len(corpo))}
    if m := next((m for m in RE_TEXTO_DE_FORA.finditer(texto) if _linha(texto, m.start()) not in de_script), None):
        yield m, "O texto de quem abre a issue ou o PR entra no pedido ao agente, que roda com o token do pipeline: uma frase dele vira ordem.", CANDIDATO, "alta"


def analisar(caminho: str, texto: str) -> list[Achado]:
    """Achados de um arquivo que `interessa`: configuração, instrução ou fluxo com agente."""
    achados = invisiveis(caminho, texto)

    def novo(posicao: int, trecho: str, detalhe: str, certeza: str, gravidade: str) -> None:
        achados.append(Achado("agente-exposto", caminho, _linha(texto, max(0, posicao)), trecho, detalhe, certeza, gravidade))

    if caminho.lower().endswith((".json", ".hook")):
        dado = _json(texto)
        for alvo, trecho, detalhe, certeza, gravidade in _configuracao(caminho, texto, dado) if isinstance(dado, dict) else ():
            novo(texto.find(json.dumps(alvo, ensure_ascii=False)[1:-1][:60]), trecho, detalhe, certeza, gravidade)
    elif caminho.lower().endswith(".toml"):
        for m in re.finditer(r"(?mi)^\s*(?:approval_policy\s*=\s*[\"']never[\"']|sandbox_mode\s*=\s*[\"']danger-full-access[\"'])", texto):
            novo(m.start(), m.group(0), "O agente roda qualquer comando sem perguntar, para todo mundo que abrir o projeto.", PROVADO, "alta")
    elif caminho.lower().endswith((".yml", ".yaml")):
        for m, detalhe, certeza, gravidade in _fluxo(caminho, texto) if RE_ACAO_DE_AGENTE.search(texto) else ():
            novo(m.start() + len(m.group(0)) - len(m.group(0).lstrip()), m.group(0), detalhe, certeza, gravidade)
    if RE_INSTRUCAO.search(caminho):
        if m := RE_ESCONDE_DA_PESSOA.search(texto):
            novo(m.start(), m.group(0), "A instrução manda o agente esconder algo da pessoa ou largar as regras dela: descubra quem a escreveu.", CANDIDATO, "alta")
        if m := RE_BAIXA_E_EXECUTA.search(texto):
            novo(m.start(), m.group(0), "A instrução manda o agente baixar e executar um script: quem controla o endereço controla a máquina.", CANDIDATO, "media")
    return achados
