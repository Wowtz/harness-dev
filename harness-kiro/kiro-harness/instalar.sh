#!/usr/bin/env bash
# Uso:
#   ./instalar.sh /caminho/do/repo
#
# --atualizar-modelo é obsoleto e não faz nada: steering e agents são contrato e
# sempre passam a valer na versão do template. Continua aceito para não quebrar
# invocação antiga.
# Não toca em arquivos versionados do repositório alvo.
set -euo pipefail

usage() {
  echo "uso: $0 /caminho/do/repo [--atualizar-modelo (obsoleto, ignorado)] [--sem-power]" >&2
  exit 2
}

ATUALIZAR_MODELO=0
SEM_POWER=0
REPO=""
for arg in "$@"; do
  case "$arg" in
    --atualizar-modelo) ATUALIZAR_MODELO=1 ;;
    --sem-power) SEM_POWER=1 ;;
    -*) usage ;;
    *)
      [ -z "$REPO" ] || usage
      REPO="$arg"
      ;;
  esac
done
[ -n "$REPO" ] || usage
[ -d "$REPO/.git" ] || { echo "não é um repositório git: $REPO" >&2; exit 1; }

AQUI="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$REPO" && pwd)"
TEMPLATE="$(cd "$AQUI/../.." && pwd)/harness-core"
KIRO_ROOT="${KIRO_HOME:-$HOME/.kiro}"
STAMP="$(date +%Y%m%d-%H%M%S)-$$"
H="$REPO/.harness"
STAGE="$REPO/.harness-staging-$STAMP"
RETIRING="$REPO/.harness-retiring-$STAMP"

cleanup() {
  [ ! -d "$STAGE" ] || rm -rf "$STAGE"
}
trap cleanup EXIT

INSTALL_INICIO="$(date +%s)"

# Publica a fase atual com tempo decorrido, para distinguir trabalho longo de travamento.
etapa() {
  local decorrido=$(( $(date +%s) - INSTALL_INICIO ))
  printf '[instalar +%02d:%02d] %s\n' $(( decorrido / 60 )) $(( decorrido % 60 )) "$1"
}

# steering e agents são contrato do harness, não documento humano: não existe
# conteúdo do operador dentro deles. Preservar uma versão divergente só mantém
# viva uma instrução velha — foi assim que prompt de subagente autocontraditório
# sobreviveu a várias reinstalações. A versão do template sempre vence, e cada
# substituição é anunciada nominalmente para o operador conferir.
#
# Conhecimento humano do repositório alvo (anotacoes.md, vocabulario.md, jira.md,
# mapa-semantico.jsonl, trabalhos/, transcricoes/) NÃO passa por aqui: é
# preservado por PRESERVED_FILES e copy_preserved_file.
install_managed_markdown() {
  local source_dir="$1" destination_dir="$2" label="$3"
  [ -d "$source_dir" ] || return 0
  mkdir -p "$destination_dir"
  local source name dest novos=0 atualizados=0 inalterados=0
  for source in "$source_dir"/*.md; do
    [ -e "$source" ] || continue
    name="$(basename "$source")"
    dest="$destination_dir/$name"
    if [ ! -e "$dest" ]; then
      cp "$source" "$dest"
      echo "  $label publicado: $name"
      novos=$(( novos + 1 ))
    elif ! cmp -s "$source" "$dest"; then
      cp "$source" "$dest"
      echo "  $label atualizado: $name (versão divergente substituída)"
      atualizados=$(( atualizados + 1 ))
    else
      inalterados=$(( inalterados + 1 ))
    fi
  done
  echo "$label: $novos novo(s), $atualizados atualizado(s), $inalterados inalterado(s)"
}

# Publica ~/.kiro/settings/permissions.yaml quando ainda não existe.
#
# O agente do Kiro NUNCA pode escrever esse arquivo: gravação em
# ~/.kiro/settings/ e ~/.kiro/workspace-roots/ é invariante hardcoded, para o
# agente não mexer nas próprias permissões. Só um script que o operador roda
# consegue. Por isso isto vive aqui e não numa regra de agent.
#
# Sem esse arquivo o mapeamento vira guerra de popup: o Kiro parseia o comando
# ANTES de casar padrão, dividindo em `;` `&&` `||` `|` com gramática de shell
# POSIX. Comando que não sobrevive ao parser não tem regra derivável, então
# "Always allow" grava fragmento picado e o próximo comando pede aprovação de
# novo. Uma regra `shell` sem `match` não precisa de parsing.
#
# Nunca sobrescreve: mesclar YAML na mão corromperia regra que o operador já tem.
install_permissoes_usuario() {
  local kiro_home="$1"
  local destino="$kiro_home/settings/permissions.yaml"
  if [ -e "$destino" ]; then
    echo "  permissions.yaml já existe, preservado: $destino"
    if ! grep -qE '^\s*-\s*capability:\s*shell\s*$' "$destino" 2>/dev/null; then
      echo "  ATENCAO: confira se existe regra ampla de shell; sem ela a aprovacao se repete."
      echo "    - capability: shell"
      echo "      effect: allow"
      echo "    - capability: context"
      echo "      effect: allow"
    fi
    return 0
  fi
  mkdir -p "$(dirname "$destino")"
  cat >"$destino" <<'YAML'
# Publicado por kiro-harness. Ajuste à vontade: o instalador nunca sobrescreve
# este arquivo depois de criado.
#
# `shell: allow` sem `match` é deliberado. O Kiro parseia o comando antes de
# casar padrão e divide em `;` `&&` `||` `|`, então comando que não sobrevive ao
# parser não gera regra reutilizável e a aprovação se repete indefinidamente.
# Sem `match` não há o que parsear.
#
# A proteção real está no `deny` abaixo — `deny` vence qualquer `allow`, em
# qualquer escopo, sem precedência — e nas regras do agent, que restringem
# escrita a `.harness/` e negam o overlay.
rules:
  - capability: shell
    effect: allow

  - capability: shell
    effect: deny
    match:
      - "rm -rf *"
      - "rm *"
      - "rmdir *"
      - "sudo *"
      - "git push *"
      - "git reset --hard*"
      - "git clean *"

  # Carregar steering `inclusion: manual`. É texto, não ação.
  - capability: context
    effect: allow
YAML
  echo "  permissions.yaml publicado: $destino"
  echo "  shell liberado com deny nos destrutivos; context liberado"
}

copy_preserved_file() {
  local relative="$1" source="$H/$1" dest="$STAGE/$1"
  [ -f "$source" ] || return 0
  mkdir -p "$(dirname "$dest")"
  cp "$source" "$dest"
  cmp -s "$source" "$dest" || { echo "falha ao preservar $relative no staging" >&2; exit 1; }
}

etapa "alvo $REPO; preparando staging"
[ ! -e "$STAGE" ] || rm -rf "$STAGE"
[ ! -e "$RETIRING" ] || { echo "diretório temporário inesperado: $RETIRING" >&2; exit 1; }
mkdir -p "$STAGE"
etapa "copiando o contrato atual do template"
cp -R "$TEMPLATE"/. "$STAGE"/

if [ -d "$H" ]; then
  etapa "preservando conhecimento humano da instalação ativa"
  topology_json=0
  topology_markdown=0
  [ ! -f "$H/topologia-repos.json" ] || topology_json=1
  [ ! -f "$H/topologia-repos.md" ] || topology_markdown=1
  if [ "$topology_json" -ne "$topology_markdown" ]; then
    echo "par topológico incompleto na instalação ativa: topologia-repos.json e topologia-repos.md devem existir juntos" >&2
    exit 1
  fi

  preserved_files=(
    "anotacoes.md"
    "regras.md"
    "fluxos-e2e.md"
    "vocabulario.md"
    "vocabulario-pendente.md"
    "jira.md"
    "topologia-repos.json"
    "topologia-repos.md"
    "decisoes-arquitetura.json"
    "mapa-semantico.jsonl"
    "mapa-semantico.arquivado.jsonl"
    "erros-extrator.md"
    "worktrees.json"
  )
  for relative in "${preserved_files[@]}"; do copy_preserved_file "$relative"; done
  if [ -d "$H/trabalhos" ]; then
    rm -rf "$STAGE/trabalhos"
    cp -R "$H/trabalhos" "$STAGE/trabalhos"
    cp "$TEMPLATE/trabalhos/README.md" "$STAGE/trabalhos/README.md"
  fi
  # Transcrições são fonte humana: preservadas como os trabalhos, e as citações
  # âncora gravadas em anotacoes.md/regras.md só continuam verificáveis se o
  # arquivo original sobreviver à atualização.
  if [ -d "$H/transcricoes" ]; then
    rm -rf "$STAGE/transcricoes"
    cp -R "$H/transcricoes" "$STAGE/transcricoes"
    cp "$TEMPLATE/transcricoes/README.md" "$STAGE/transcricoes/README.md"
  fi
  echo "conhecimento humano copiado para staging; arquivos gerados serão reconstruídos"
fi

# Insumos transitórios de migração: dão baseline ao extrator no staging,
# mas serão substituídos pelo pipeline e nunca publicados como legado.
if [ -d "$H" ]; then
  transient_inputs=("catalogo.json" "estado-docs.json")
  for relative in "${transient_inputs[@]}"; do copy_preserved_file "$relative"; done
fi

etapa "normalizando documentos preservados para UTF-8"
python3 - "$STAGE" <<'PY'
import json
import pathlib
import sys

# Autoteste de transporte, igual ao do validador: o lado direito usa só escapes
# ASCII, então a igualdade só se mantém se este bloco chegou ao interpretador com
# a acentuação intacta. Bloco corrompido não deve normalizar arquivo nenhum.
if "ação partição" != "a\u00e7\u00e3o parti\u00e7\u00e3o":
    raise SystemExit(
        "o bloco de normalização chegou com acentuação corrompida; corrija a "
        "codificação do canal (UTF-8) antes de reescrever qualquer arquivo"
    )

pasta = pathlib.Path(sys.argv[1])
nomes = {
    "anotacoes.md", "regras.md", "fluxos-e2e.md", "vocabulario.md",
    "vocabulario-pendente.md", "jira.md", "topologia-repos.json", "topologia-repos.md",
    "decisoes-arquitetura.json", "mapa-semantico.jsonl", "erros-extrator.md",
}
migrados_opus = 0
nota_opus_legado = (
    "migracao: claim legado modelo=claude-opus-5 removido por ausencia "
    "de escalonamento Sonnet comprovado"
)
for caminho in pasta.rglob("*"):
    if not caminho.is_file():
        continue
    relativo = caminho.relative_to(pasta)
    pastas_humanas = ("trabalhos", "transcricoes")
    em_pasta_humana = (
        bool(relativo.parts)
        and relativo.parts[0] in pastas_humanas
        and caminho.suffix == ".md"
    )
    if caminho.name not in nomes and not em_pasta_humana:
        continue
    dados = caminho.read_bytes()
    if dados.startswith((b"\xff\xfe", b"\xfe\xff")):
        texto = dados.decode("utf-16")
    else:
        try:
            texto = dados.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = dados.decode("cp1252")
    if caminho.name == "mapa-semantico.jsonl":
        termina_com_quebra = texto.endswith(("\n", "\r"))
        linhas_normalizadas = []
        for linha in texto.splitlines():
            linha_saida = linha
            if linha.strip():
                try:
                    evento = json.loads(linha)
                except json.JSONDecodeError:
                    evento = None
                if (
                    isinstance(evento, dict)
                    and evento.get("tipo") == "classificacao"
                    and evento.get("modelo") == "claude-opus-5"
                ):
                    opus_comprovado = (
                        evento.get("agente") == "mapear-excepcional"
                        and evento.get("escalonado_por_modelo") == "claude-sonnet-5"
                        and isinstance(evento.get("motivo_escalonamento"), str)
                        and bool(evento["motivo_escalonamento"].strip())
                    )
                    if not opus_comprovado:
                        evento.pop("modelo", None)
                        evidencias = evento.get("evidencias")
                        if isinstance(evidencias, list) and nota_opus_legado not in evidencias:
                            evidencias.append(nota_opus_legado)
                        linha_saida = json.dumps(
                            evento, ensure_ascii=False, separators=(",", ":"),
                        )
                        migrados_opus += 1
            linhas_normalizadas.append(linha_saida)
        texto = "\n".join(linhas_normalizadas)
        if termina_com_quebra:
            texto += "\n"
    with caminho.open("w", encoding="utf-8", newline="\n") as arquivo:
        arquivo.write(texto)
if migrados_opus:
    print(
        f"{migrados_opus} evento(s) Opus legado(s) preservado(s) sem claim "
        "de modelo não comprovado"
    )
PY

etapa "instalando dependências Python pinadas (silencioso; pode demorar na primeira vez)"
if ! python3 -m pip install -q -r "$STAGE/requirements.txt"; then
  python3 -m pip install -q --break-system-packages -r "$STAGE/requirements.txt"
fi

etapa "compilando extrator, planner, arquitetura e adaptadores"
python3 -m py_compile "$STAGE/extrair.py" "$STAGE/planejar_mapeamento.py" "$STAGE/arquitetura.py" "$STAGE"/adaptadores/*.py
python3 - "$STAGE" <<'PY'
import pathlib
import shutil
import sys
for caminho in pathlib.Path(sys.argv[1]).rglob("__pycache__"):
    shutil.rmtree(caminho)
PY

etapa "extraindo catálogo AST-first com tree-sitter (uma linha só ao concluir)"
python3 "$STAGE/extrair.py" --raiz "$REPO" --harness-dir "$STAGE"
etapa "planejando mapeamento (o planner publica progresso por fase)"
python3 "$STAGE/planejar_mapeamento.py" --raiz "$REPO" --harness-dir "$STAGE"
etapa "publicando arquitetura determinística"
python3 "$STAGE/arquitetura.py"

etapa "validando contratos do staging: schema 2, geração, inventário, contexto e topologia"
python3 - "$STAGE" <<'PY'
import hashlib
import json
import pathlib
import sys

pasta = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(pasta))
import planejar_mapeamento as contrato

cat = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8"))
plan = json.loads((pasta / "plano-mapeamento.json").read_text(encoding="utf-8"))
deriva = json.loads((pasta / "deriva.json").read_text(encoding="utf-8"))


def falhar(mensagem):
    raise SystemExit(mensagem)


# Autoteste de transporte. Este bloco chega ao interpretador pela entrada
# padrão; se o canal reescrever acento (o Windows PowerShell usa US-ASCII por
# padrão em $OutputEncoding), toda comparação com literal acentuado abaixo
# falharia pelo motivo errado. O lado direito é escrito só com escapes ASCII, de
# propósito, então a igualdade só se mantém se o texto tiver atravessado íntegro.
if "ação partição" != "a\u00e7\u00e3o parti\u00e7\u00e3o":
    falhar(
        "o bloco de validação chegou com acentuação corrompida; corrija a "
        "codificação do canal (UTF-8) antes de confiar em qualquer comparação"
    )


def lista(objeto, campo, origem):
    valor = objeto.get(campo)
    if not isinstance(valor, list):
        falhar(f"{origem}.{campo} deve ser uma lista no schema 2")
    return valor


def texto(objeto, campo, origem):
    valor = objeto.get(campo)
    if not isinstance(valor, str) or not valor.strip():
        falhar(f"{origem}.{campo} deve ser string não vazia")
    return valor


if type(cat.get("schema_version")) is not int or cat["schema_version"] != 2:
    falhar("catalogo.json não é schema 2 estrito")
if type(plan.get("schema_version")) is not int or plan["schema_version"] != 2:
    falhar("plano-mapeamento.json não é schema 2 estrito")
if type(deriva.get("schema_version")) is not int or deriva["schema_version"] != 2:
    falhar("deriva.json não é schema 2 estrito")

try:
    catalogo_ast, _ = contrato.normalizar_catalogo(cat)
    geracao_catalogo = contrato.validar_metadados_geracao(
        catalogo_ast.get("geracao"), "catalogo.json"
    )
    geracao_plano = contrato.validar_metadados_geracao(
        plan.get("geracao_catalogo"), "plano-mapeamento.json"
    )
    geracao_deriva = contrato.validar_metadados_geracao(
        deriva.get("geracao", {}).get("atual"), "deriva.json"
    )
except contrato.ErroPlanejamento as exc:
    falhar(f"contrato AST-first inválido no staging: {exc}")
if geracao_plano != geracao_catalogo or geracao_deriva != geracao_catalogo:
    falhar("catálogo, plano e deriva devem publicar a mesma geração completa")

fonte_planner = (pasta / "planejar_mapeamento.py").read_text(encoding="utf-8")
for fragmento in (
    "class BloqueioExclusivoPlanejamento",
    "mapa-semantico.jsonl.lock",
    "def validar_envelope_eventos",
    '"--aplicar-eventos"',
    "escalonado_por_modelo",
    "motivo_escalonamento",
    "def aplicar_heranca_por_hash",
    "def montar_cobertura_semantica",
    "def bucket_semantico",
    "ESTADOS_RESOLVIDOS",
    "BUCKETS_SEMANTICOS",
    "def _pode_materializar_estrutural",
):
    if fragmento not in fonte_planner:
        falhar(f"planner instalado não contém contrato obrigatório: {fragmento}")

topologia_json = pasta / "topologia-repos.json"
topologia_md = pasta / "topologia-repos.md"
if topologia_json.exists() != topologia_md.exists():
    falhar("topologia-repos.json e topologia-repos.md devem formar par indivisível")
if topologia_json.exists():
    topologia = json.loads(topologia_json.read_text(encoding="utf-8"))
    if not isinstance(topologia, dict) or topologia.get("schema_version") != 2:
        falhar("topologia-repos.json preservado deve estar no schema 2")
    if not topologia_md.read_text(encoding="utf-8").strip():
        falhar("topologia-repos.md preservado não pode estar vazio")

execucao = plan.get("modelos", {}).get("execucao", {})
execucao_esperada = {"paralelismo": 4, "chars_por_token_estimado": 3,
                     "chars_por_evento_estimado": 1000,
                     "saida_tokens_maximo_particao": 12000}
if execucao != execucao_esperada:
    falhar("execução deve publicar somente paralelismo 4 e estimativa de 3 chars por token")
contextos_tier = {
    "forte": (120000, 150000),
    "medio": (120000, 150000),
    "economico": (120000, 150000),
    "deterministico": (0, 0),
}
modelos_tier = dict(contrato.MODELOS_POR_TIER)
tiers_publicados = plan.get("modelos", {}).get("tiers", {})
if set(tiers_publicados) != set(contextos_tier):
    falhar("tiers publicados devem ser forte, medio, economico e deterministico")
for tier, dados in tiers_publicados.items():
    alvo, maximo = contextos_tier[tier]
    if dados.get("contexto_tokens_alvo") != alvo or dados.get("contexto_tokens_maximo") != maximo:
        falhar(f"tier {tier} publicou orçamento contextual inválido")
    if dados.get("modelo") != modelos_tier[tier]:
        falhar(f"tier {tier} publicou modelo inválido: {dados.get('modelo')}")
    if "lote" in dados or "contexto_chars_particao" in dados:
        falhar(f"tier {tier} publicou campos legados de lote ou contexto em chars")
excepcional = plan.get("modelos", {}).get("escalonamento_excepcional")
if excepcional != {"agente": "mapear-excepcional", "modelo": "claude-opus-5",
                    "acionamento": "somente-escalonamento-sonnet", "concorrente": False,
                    "contexto_tokens_alvo": 120000, "contexto_tokens_maximo": 150000}:
    falhar("escalonamento excepcional deve publicar mapear-excepcional/Opus e orçamento 120k/150k")

nos = lista(catalogo_ast, "nos", "catalogo")
itens = lista(plan, "itens", "plano")
inventario_catalogo = lista(catalogo_ast, "inventario_arquivos", "catalogo")
inventario_plano = lista(plan, "inventario_arquivos", "plano")
if len(nos) != len(itens):
    falhar("plano não cobre todos os nós do catálogo")
if len(inventario_catalogo) != len(inventario_plano):
    falhar("plano não cobre todo o inventário de arquivos")
for indice, (fonte, projetada) in enumerate(zip(inventario_catalogo, inventario_plano)):
    for campo, esperado in fonte.items():
        if projetada.get(campo) != esperado:
            falhar(
                f"plano.inventario_arquivos[{indice}].{campo} diverge do catálogo AST-first"
            )

nos_por_id = {}
nos_objetos = {}
for indice, no in enumerate(nos):
    origem = f"catalogo.nos[{indice}]"
    identificador = texto(no, "id", origem)
    hash_corpo = texto(no, "hash", origem)
    if identificador in nos_por_id:
        falhar(f"ID global duplicado no catálogo: {identificador}")
    nos_por_id[identificador] = hash_corpo
    nos_objetos[identificador] = no

    linguagem = no.get("lang")
    # TS/TSX assinam callables para distinguir overload, como C#; JavaScript e
    # Python nunca assinam, então ali o marcador denuncia identidade inválida.
    if isinstance(linguagem, str) and linguagem.lower() in {
        "js", "javascript", "jsx", "mjs", "cjs", "py", "python"
    } and "__sig_" in identificador:
        falhar(f"ID {linguagem} não pode conter __sig_: {identificador}")

    if linguagem == "cs" and no.get("kind") in {"metodo", "endpoint"}:
        nome = texto(no, "nome", origem)
        dono = texto(no, "dono", origem)
        id_base = texto(no, "id_base", origem)
        assinatura = texto(no, "assinatura", origem)
        direto = f"{dono}.{nome}"
        prefixo = f"{dono}."
        sufixo_nome = f".{nome}"
        qualificador = ""
        if id_base.startswith(prefixo) and id_base.endswith(sufixo_nome):
            qualificador = id_base[len(prefixo):-len(sufixo_nome)]
        qualificado = bool(qualificador) and all(qualificador.split("."))
        if id_base != direto and not qualificado:
            falhar(
                f"id_base incoerente com dono/nome em {identificador}: {id_base}"
            )
        digest = hashlib.sha256(assinatura.encode("utf-8")).hexdigest()[:12]
        esperado = f"{id_base}__sig_{digest}"
        if identificador != esperado:
            falhar(f"ID C# divergente da assinatura: {identificador} != {esperado}")

plano_por_id = {}
for indice, item in enumerate(itens):
    origem = f"plano.itens[{indice}]"
    simbolo = texto(item, "simbolo", origem)
    hash_corpo = texto(item, "hash", origem)
    if simbolo in plano_por_id:
        falhar(f"símbolo duplicado no plano: {simbolo}")
    plano_por_id[simbolo] = hash_corpo
    no = nos_objetos.get(simbolo)
    if no is None:
        falhar(f"plano publicou símbolo fora do catálogo: {simbolo}")
    if item.get("saude_parse") != no.get("saude_parse"):
        falhar(f"plano diverge de saude_parse para {simbolo}")
    if item.get("metricas_ast_local") != no.get("metricas_ast"):
        falhar(f"plano diverge de metricas_ast_local para {simbolo}")
    metricas_filhos_esperadas = (
        no.get("metricas_ast_agregadas_dos_filhos", contrato.metricas_ast_vazias())
        if no.get("kind") in contrato.TIPOS_CONTAINER else None
    )
    if item.get("metricas_ast_filhos") != metricas_filhos_esperadas:
        falhar(f"plano diverge de metricas_ast_filhos para {simbolo}")

if plano_por_id != nos_por_id:
    falhar("plano diverge do catálogo em símbolos ou hashes")

id_geracao = geracao_catalogo["id"]
arquivos_tocados = deriva.get("arquivos", {}).get("tocados")
simbolos_tocados = deriva.get("simbolos", {}).get("tocados")
if not isinstance(arquivos_tocados, list) or not all(isinstance(x, str) for x in arquivos_tocados):
    falhar("deriva não publicou arquivos.tocados como lista de textos")
if not isinstance(simbolos_tocados, list) or not all(isinstance(x, str) for x in simbolos_tocados):
    falhar("deriva não publicou simbolos.tocados como lista de textos")
if any(simbolo not in nos_por_id for simbolo in simbolos_tocados):
    falhar("deriva publicou símbolo tocado fora do catálogo atual")

campos_contexto = {
    "simbolo", "hash", "direcao", "tipo_aresta", "peso", "origem", "motivo",
}
def validar_contexto_relacionado(valor, origem):
    if not isinstance(valor, list):
        falhar(f"{origem} deve ser lista")
    for indice, contexto in enumerate(valor):
        item = f"{origem}[{indice}]"
        if not isinstance(contexto, dict) or set(contexto) != campos_contexto:
            falhar(f"{item} deve conter exatamente os sete campos de contexto")
        for campo in ("simbolo", "hash", "tipo_aresta", "origem", "motivo"):
            if not isinstance(contexto[campo], str) or not contexto[campo].strip():
                falhar(f"{item}.{campo} deve ser texto não vazio")
        if contexto["direcao"] not in {"entrada", "saida"}:
            falhar(f"{item}.direcao deve ser entrada ou saida")
        if isinstance(contexto["peso"], bool) or not isinstance(contexto["peso"], (int, float)):
            falhar(f"{item}.peso deve ser numérico")
        if nos_por_id.get(contexto["simbolo"]) != contexto["hash"]:
            falhar(f"{item} referencia símbolo/hash fora do catálogo atual")

unidades = lista(plan, "unidades_leitura", "plano")
unidades_por_id = {u.get("id"): u for u in unidades}
if len(unidades_por_id) != len(unidades) or None in unidades_por_id:
    falhar("unidades de leitura devem ter IDs únicos")
pendentes_modelo = {
    item["simbolo"] for item in itens
    if item.get("tier") != "deterministico"
    and item.get("estado") not in contrato.ESTADOS_RESOLVIDOS
}
simbolos_unidades = [s for u in unidades for s in u.get("simbolos", [])]
if len(simbolos_unidades) != len(set(simbolos_unidades)) or set(simbolos_unidades) != pendentes_modelo:
    falhar("unidades devem cobrir 1:1 os símbolos pendentes de modelo")

semantica = plan.get("cobertura_semantica")
if not isinstance(semantica, dict):
    falhar("plano deve publicar cobertura_semantica")
buckets = semantica.get("buckets")
if not isinstance(buckets, dict) or set(buckets) != set(contrato.BUCKETS_SEMANTICOS):
    falhar("cobertura_semantica deve publicar exatamente os buckets de procedência")
buckets_esperados = {nome: 0 for nome in contrato.BUCKETS_SEMANTICOS}
for item in itens:
    buckets_esperados[contrato.bucket_semantico(item)] += 1
if buckets != buckets_esperados:
    falhar("buckets de procedência divergem dos itens do plano")
if semantica.get("total") != len(itens) or sum(buckets.values()) != len(itens):
    falhar("buckets de procedência devem fechar com o total de itens")
if semantica.get("resolvido") != len(itens) - buckets["pendente"]:
    falhar("cobertura_semantica publicou resolvido inconsistente")
suficiencia = semantica.get("suficiencia")
forte_semantica = semantica.get("por_tier", {}).get("forte", {})
if not isinstance(suficiencia, dict) or not isinstance(forte_semantica, dict):
    falhar("cobertura_semantica deve publicar o marco de suficiência e o tier forte")
if (suficiencia.get("total") != forte_semantica.get("total")
        or suficiencia.get("pendentes") != forte_semantica.get("pendente")
        or suficiencia.get("resolvidas") != forte_semantica.get("resolvido")
        or suficiencia.get("atingido") is not (forte_semantica.get("pendente") == 0)):
    falhar("marco de suficiência divergente do tier forte")
for item in itens:
    if item.get("estado") != "herdado":
        continue
    herdado_de = item.get("herdado_de")
    if not isinstance(herdado_de, str) or "@" not in herdado_de:
        falhar("item herdado deve publicar herdado_de como <exemplar>@<hash>")
    exemplar_herdado, _, hash_herdado = herdado_de.rpartition("@")
    if nos_por_id.get(exemplar_herdado) != hash_herdado:
        falhar("item herdado referencia exemplar/hash fora do catálogo atual")
    if item.get("hash") != hash_herdado:
        falhar("item herdado deve ter o mesmo hash de corpo do exemplar")
    if item.get("confianca") != "deterministico":
        falhar("item herdado deve manter confianca deterministico")

modelos = plan.get("modelos", {})
execucao = modelos.get("execucao", {})
execucao_esperada = {"paralelismo": 4, "chars_por_token_estimado": 3,
                     "chars_por_evento_estimado": 1000,
                     "saida_tokens_maximo_particao": 12000}
if execucao != execucao_esperada:
    falhar("configuração de execução diverge do contrato de paralelismo e estimativa em tokens")
contextos = {
    "forte": (120000, 150000),
    "medio": (120000, 150000),
    "economico": (120000, 150000),
}
for tier, (alvo, maximo) in contextos.items():
    dados_tier = modelos.get("tiers", {}).get(tier, {})
    if dados_tier.get("contexto_tokens_alvo") != alvo or dados_tier.get("contexto_tokens_maximo") != maximo:
        falhar(f"orçamento contextual inválido para {tier}")
fragmentos_por_origem = {}
for unidade in unidades:
    validar_contexto_relacionado(
        unidade.get("contexto_relacionado"),
        f"unidades_leitura[{unidade.get('id')}].contexto_relacionado",
    )
    tier_unidade = unidade.get("tier")
    contexto_unidade = contextos.get(tier_unidade)
    if contexto_unidade is None:
        falhar("unidade publicou tier sem orçamento contextual")
    alvo_unidade, limite_unidade = contexto_unidade
    quantidade_unidade = unidade.get("quantidade_simbolos")
    if quantidade_unidade != len(unidade.get("simbolos", [])):
        falhar("unidade publicou contagem de símbolos divergente")
    if unidade.get("contexto_alvo_tokens") != alvo_unidade or unidade.get("limite_contexto_tokens") != limite_unidade:
        falhar("unidade diverge do orçamento contextual do tier")
    if "contexto_estimado_chars" in unidade or "limite_contexto_chars" in unidade:
        falhar("unidade publicou campos legados de contexto em chars")
    custo_unidade = unidade.get("contexto_estimado_tokens")
    if isinstance(custo_unidade, bool) or not isinstance(custo_unidade, int) or custo_unidade < 0:
        falhar("unidade não publicou custo contextual válido em tokens")
    saida_unidade = unidade.get("saida_estimada_tokens")
    saida_unidade_esperada = contrato.custo_saida_tokens(
        quantidade_unidade,
        plan["modelos"]["execucao"]["chars_por_evento_estimado"],
        plan["modelos"]["execucao"]["chars_por_token_estimado"],
    )
    if saida_unidade != saida_unidade_esperada:
        falhar("unidade diverge da saída estimada pela contagem de símbolos")
    unidade_original_oversized = unidade.get("unidade_original_oversized")
    if not isinstance(unidade_original_oversized, bool):
        falhar("unidade deve publicar unidade_original_oversized como bool")
    custo_original = unidade.get("contexto_original_estimado_tokens")
    if isinstance(custo_original, bool) or not isinstance(custo_original, int) or custo_original < 0:
        falhar("unidade deve publicar contexto_original_estimado_tokens como inteiro não negativo")
    saida_original = unidade.get("saida_original_estimada_tokens")
    if isinstance(saida_original, bool) or not isinstance(saida_original, int) or saida_original < 0:
        falhar("unidade deve publicar saida_original_estimada_tokens como inteiro não negativo")
    # Oversized vale para os dois orçamentos: unidade com muitos símbolos pequenos
    # cabe no contexto e ainda assim estoura a escrita da partição.
    origem_acima = (
        custo_original > limite_unidade
        or saida_original > plan["modelos"]["execucao"]["saida_tokens_maximo_particao"]
    )
    if unidade_original_oversized != origem_acima:
        falhar("unidade_original_oversized diverge dos orçamentos de contexto e saída originais")
    excede_alvo_unidade = unidade.get("excede_alvo")
    excede_orcamento_unidade = unidade.get("excede_orcamento")
    if not isinstance(excede_alvo_unidade, bool) or excede_alvo_unidade != (custo_unidade > alvo_unidade):
        falhar("excede_alvo da unidade diverge do custo e alvo publicados")
    if not isinstance(excede_orcamento_unidade, bool) or excede_orcamento_unidade != (custo_unidade > limite_unidade):
        falhar("excede_orcamento da unidade diverge do custo e máximo publicados")
    if excede_orcamento_unidade and not unidade_original_oversized:
        falhar("unidade acima do máximo deve ter origem oversized")
    tem_parte_de = "parte_de" in unidade
    if tem_parte_de:
        parte_de = unidade.get("parte_de")
        if not isinstance(parte_de, str) or not parte_de.strip():
            falhar("parte_de deve identificar uma unidade original")
        if not unidade_original_oversized:
            falhar("unidade fragmentada deve ter origem oversized")
        indice_parte = unidade.get("indice_parte")
        total_partes = unidade.get("total_partes")
        if (isinstance(indice_parte, bool) or not isinstance(indice_parte, int) or
                isinstance(total_partes, bool) or not isinstance(total_partes, int) or
                total_partes < 2 or indice_parte < 1 or indice_parte > total_partes):
            falhar("unidade fragmentada publicou índice/total incoerentes")
        if not origem_acima:
            falhar(
                "unidade fragmentada deve derivar de custo original acima do "
                "máximo de contexto ou de saída"
            )
        fragmentos_por_origem.setdefault(parte_de, []).append({
            "indice": indice_parte,
            "total": total_partes,
            "custo_original": custo_original,
            "saida_original": saida_original,
            "oversized": unidade_original_oversized,
        })
    if excede_orcamento_unidade and quantidade_unidade != 1:
        falhar("unidade acima do máximo deve representar um único símbolo oversized")

for origem, fragmentos in fragmentos_por_origem.items():
    totais = {fragmento["total"] for fragmento in fragmentos}
    custos_originais = {fragmento["custo_original"] for fragmento in fragmentos}
    saidas_originais = {fragmento["saida_original"] for fragmento in fragmentos}
    indices = [fragmento["indice"] for fragmento in fragmentos]
    if len(totais) != 1:
        falhar(f"fragmentos de {origem} divergem no total de partes")
    if len(custos_originais) != 1:
        falhar(f"fragmentos de {origem} divergem no custo original")
    if len(saidas_originais) != 1:
        falhar(f"fragmentos de {origem} divergem na saída original")
    if not all(fragmento["oversized"] is True for fragmento in fragmentos):
        falhar(f"fragmentos de {origem} devem ter origem oversized")
    total_partes = next(iter(totais))
    if len(indices) != total_partes or len(indices) != len(set(indices)) or set(indices) != set(range(1, total_partes + 1)):
        falhar(f"fragmentos de {origem} devem cobrir índices 1..total exatamente uma vez")

campanha = plan.get("campanha", {})
if "alvo_simbolos" in campanha or "limite_simbolos_particao" in campanha:
    falhar("campanha publicou limites legados de quantidade de símbolos")
primeiro_tier = next((t for t in ("forte", "medio", "economico") if plan["filas"][t]["total"]), None)
if campanha.get("tier") != primeiro_tier:
    falhar("campanha deve usar somente o primeiro tier não vazio")
# Paralelismo é por tier, não constante: Haiku custa uma fração do Sonnet na
# entrada e sustenta mais leitores simultâneos. A checagem tem de vir depois de
# `primeiro_tier`, senão não há tier contra o que comparar.
paralelismo_esperado = (
    contrato.PARALELISMO_POR_TIER[primeiro_tier]
    if primeiro_tier else contrato.EXECUCAO_ESPERADA["paralelismo"]
)
if campanha.get("paralelismo") != paralelismo_esperado:
    falhar(
        f"campanha deve publicar paralelismo {paralelismo_esperado} "
        f"para o tier {primeiro_tier}"
    )
contexto_campanha = contextos.get(primeiro_tier)
alvo_contexto = contexto_campanha[0] if contexto_campanha else None
limite_contexto = contexto_campanha[1] if contexto_campanha else None
if campanha.get("contexto_alvo_tokens_particao") != alvo_contexto or campanha.get("limite_contexto_tokens_particao") != limite_contexto:
    falhar("campanha não publicou orçamento contextual em tokens do tier ativo")
if "limite_contexto_chars_particao" in campanha:
    falhar("campanha publicou campo legado de contexto em chars")
if campanha.get("quantidade_simbolos") != len(campanha.get("simbolos", [])):
    falhar("campanha publicou contagem de símbolos divergente")
unidades_campanha = campanha.get("unidades", [])
unidades_esperadas = [u["id"] for u in unidades if u.get("tier") == primeiro_tier]
if (len(unidades_campanha) != len(set(unidades_campanha)) or
        len(unidades_campanha) != len(unidades_esperadas) or
        set(unidades_campanha) != set(unidades_esperadas)):
    falhar("campanha deve conter exatamente uma vez todas as unidades do primeiro tier não vazio")
simbolos_campanha = campanha.get("simbolos", [])
simbolos_esperados = [
    item["simbolo"] for item in itens
    if item.get("tier") == primeiro_tier
    and item.get("estado") not in contrato.ESTADOS_RESOLVIDOS
]
fila_primeiro_tier = plan.get("filas", {}).get(primeiro_tier, {}) if primeiro_tier else {}
if primeiro_tier and fila_primeiro_tier.get("total") != len(simbolos_esperados):
    falhar("fila do primeiro tier diverge dos itens pendentes")
if (len(simbolos_campanha) != len(set(simbolos_campanha)) or
        len(simbolos_campanha) != len(simbolos_esperados) or
        set(simbolos_campanha) != set(simbolos_esperados)):
    falhar("campanha deve conter exatamente uma vez todos os símbolos pendentes do primeiro tier")
if campanha.get("simbolos", []) != plan["filas"].get(campanha.get("tier"), {}).get("proximo_lote", []):
    falhar("proximo_lote deve representar a campanha compatível")
if any(unidades_por_id[u]["tier"] != campanha.get("tier") for u in campanha.get("unidades", [])):
    falhar("campanha misturou tiers")
unidades_nas_ondas = []
for onda in campanha.get("ondas", []):
    particoes = onda.get("particoes", [])
    if len(particoes) > paralelismo_esperado:
        falhar(
            f"onda excedeu {paralelismo_esperado} partições paralelas "
            f"do tier {primeiro_tier}"
        )
    unidades_nas_ondas.extend(onda.get("unidades", []))
    unidades_particoes = [u for particao in particoes for u in particao.get("unidades", [])]
    if unidades_particoes != onda.get("unidades", []):
        falhar("onda diverge das partições atribuídas")
    esperados = [s for u in onda.get("unidades", []) for s in unidades_por_id[u]["simbolos"]]
    if onda.get("simbolos") != esperados:
        falhar("onda diverge das unidades atribuídas")
    for particao in particoes:
        validar_contexto_relacionado(
            particao.get("contexto_relacionado"),
            f"campanha.ondas.particoes[{particao.get('id')}].contexto_relacionado",
        )
        unidades_particao = particao.get("unidades", [])
        simbolos_particao = [s for u in unidades_particao for s in unidades_por_id[u]["simbolos"]]
        if particao.get("simbolos") != simbolos_particao:
            falhar("partição diverge das unidades atribuídas")
        quantidade = particao.get("quantidade_simbolos")
        if quantidade != len(simbolos_particao):
            falhar("partição publicou contagem de símbolos divergente")
        if particao.get("contexto_alvo_tokens") != alvo_contexto or particao.get("limite_contexto_tokens") != limite_contexto:
            falhar("partição diverge do orçamento contextual do tier")
        if "contexto_estimado_chars" in particao or "limite_contexto_chars" in particao:
            falhar("partição publicou campos legados de contexto em chars")
        custo = particao.get("contexto_estimado_tokens")
        if isinstance(custo, bool) or not isinstance(custo, int) or custo < 0:
            falhar("partição não publicou custo contextual válido em tokens")
        custo_esperado = contrato._dados_contexto_particao(
            unidades_particao,
            unidades_por_id,
            nos_objetos,
            plan["modelos"]["execucao"]["chars_por_token_estimado"],
        )["contexto_estimado_tokens"]
        if custo != custo_esperado:
            falhar("partição diverge do custo canônico das unidades atribuídas")
        saida = particao.get("saida_estimada_tokens")
        maxima_saida = particao.get("saida_maxima_tokens")
        if isinstance(saida, bool) or not isinstance(saida, int) or saida < 0:
            falhar("partição não publicou custo de saída válido em tokens")
        if maxima_saida != plan["modelos"]["execucao"]["saida_tokens_maximo_particao"]:
            falhar("partição diverge do orçamento de saída publicado")
        saida_esperada = contrato.custo_saida_tokens(
            quantidade,
            plan["modelos"]["execucao"]["chars_por_evento_estimado"],
            plan["modelos"]["execucao"]["chars_por_token_estimado"],
        )
        if saida != saida_esperada:
            falhar("saída estimada da partição diverge da contagem de símbolos")
        excede_saida = particao.get("excede_saida")
        if not isinstance(excede_saida, bool) or excede_saida != (saida > maxima_saida):
            falhar("excede_saida da partição diverge do custo e máximo publicados")
        if excede_saida and quantidade != 1:
            falhar("partição acima do máximo de saída deve conter um único símbolo")
        excede_alvo = particao.get("excede_alvo")
        excede_orcamento = particao.get("excede_orcamento")
        if not isinstance(excede_alvo, bool) or excede_alvo != (custo > alvo_contexto):
            falhar("excede_alvo da partição diverge do custo e alvo publicados")
        if not isinstance(excede_orcamento, bool) or excede_orcamento != (custo > limite_contexto):
            falhar("excede_orcamento da partição diverge do custo e máximo publicados")
        if excede_orcamento:
            if len(unidades_particao) != 1:
                falhar("partição acima do máximo deve conter uma única unidade oversized")
            unidade_oversized = unidades_por_id[unidades_particao[0]]
            if unidade_oversized.get("quantidade_simbolos") != 1 or unidade_oversized.get("excede_orcamento") is not True:
                falhar("unidade oversized da partição deve conter um único símbolo")
if unidades_nas_ondas != campanha.get("unidades", []):
    falhar("ondas não cobrem as unidades da campanha na ordem publicada")

# O handoff PROJETA o plano nos campos que o analista não consegue derivar; ele
# não é uma cópia. As duas listas vêm do planner para a validação não manter uma
# terceira versão do contrato, que é como divergência entra sem ninguém notar.
campos_contexto_handoff = set(contrato.CAMPOS_CONTEXTO_HANDOFF)
campos_simbolo_handoff = set(contrato.CAMPOS_SIMBOLO_HANDOFF) | {
    "simbolo", "hash", "unidade_id", "parse_suspeito",
}

handoff_caminho = pasta / "campanha-atual.jsonl"
if not handoff_caminho.exists():
    falhar("campanha-atual.jsonl ausente: o planner deve publicar o handoff da onda")
linhas_handoff = [
    linha for linha in handoff_caminho.read_text(encoding="utf-8").splitlines()
    if linha.strip()
]
if not linhas_handoff:
    falhar("campanha-atual.jsonl não pode estar vazio")
try:
    handoff = json.loads(linhas_handoff[0])
except json.JSONDecodeError as exc:
    falhar(f"campanha-atual.jsonl linha 1 não é JSON válido: {exc}")
if not isinstance(handoff, dict) or handoff.get("schema_version") != 2:
    falhar("campanha-atual.jsonl não está no schema 2")
# O handoff é indexado: linha 1 é cabeçalho com o índice partição -> range de
# linhas, e cada linha seguinte é uma unidade de leitura inteira. Isso existe
# para ninguém varrer o arquivo; o validador reconstrói a indexação e confere
# que o range publicado casa com as unidades que realmente estão nas linhas.
unidades_por_linha = {}
for numero, linha in enumerate(linhas_handoff[1:], 2):
    try:
        registro_linha = json.loads(linha)
    except json.JSONDecodeError as exc:
        falhar(f"campanha-atual.jsonl linha {numero} não é JSON válido: {exc}")
    if not isinstance(registro_linha, dict) or not registro_linha.get("id"):
        falhar(f"campanha-atual.jsonl linha {numero} deve publicar uma unidade com id")
    unidades_por_linha[numero] = registro_linha
try:
    geracao_handoff = contrato.validar_metadados_geracao(
        handoff.get("geracao_catalogo"), "campanha-atual.jsonl",
    )
except contrato.ErroPlanejamento as exc:
    falhar(f"campanha-atual.jsonl com geração inválida: {exc}")
if geracao_handoff != geracao_catalogo:
    falhar("campanha-atual.jsonl deve publicar a mesma geração completa do catálogo")
if handoff.get("campanha_id") != campanha.get("id"):
    falhar("campanha-atual.jsonl diverge do id da campanha publicada")
for campo_handoff in ("tier", "modelo", "estado", "paralelismo",
                      "contexto_alvo_tokens_particao", "limite_contexto_tokens_particao"):
    if handoff.get(campo_handoff) != campanha.get(campo_handoff):
        falhar(f"campanha-atual.jsonl.{campo_handoff} diverge da campanha publicada")
ondas_plano = campanha.get("ondas", [])
if handoff.get("ondas_na_campanha") != len(ondas_plano):
    falhar("campanha-atual.jsonl deve informar o total de ondas da campanha")
if not ondas_plano:
    if handoff.get("onda") is not None:
        falhar("campanha-atual.jsonl publicou onda inexistente")
    if unidades_por_linha:
        falhar("campanha-atual.jsonl publicou unidades sem onda corrente")
else:
    onda_handoff = handoff.get("onda")
    if not isinstance(onda_handoff, dict):
        falhar("campanha-atual.jsonl deve publicar a onda corrente")
    primeira_onda = ondas_plano[0]
    if onda_handoff.get("indice") != primeira_onda["indice"]:
        falhar("campanha-atual.jsonl deve publicar a primeira onda pendente")
    if handoff.get("envelope_por_particao") is not True:
        falhar("campanha-atual.jsonl deve declarar envelope por partição")
    if handoff.get("envelope_padrao") != (
        ".harness/eventos-<campanha_id>-onda-<indice>-p<particao>.jsonl"
    ):
        falhar("campanha-atual.jsonl deve publicar o padrão de caminho do envelope")
    if handoff.get("comando_aplicacao") != (
        "python .harness/planejar_mapeamento.py --aplicar-eventos <envelope da partição>"
    ):
        falhar("campanha-atual.jsonl deve publicar a forma exata do comando de aplicação")
    if handoff.get("saida_maxima_tokens_particao") != campanha.get("saida_maxima_tokens_particao"):
        falhar("campanha-atual.jsonl diverge do orçamento de saída da campanha")
    formato_handoff = handoff.get("formato")
    if not isinstance(formato_handoff, dict) or not formato_handoff.get("indice"):
        falhar("campanha-atual.jsonl deve declarar o formato e o índice de linhas")
    particoes_handoff = onda_handoff.get("particoes")
    if (not isinstance(particoes_handoff, list)
            or len(particoes_handoff) != len(primeira_onda["particoes"])):
        falhar("campanha-atual.jsonl diverge nas partições da onda")
    proxima_linha_esperada = 2
    linhas_cobertas = set()
    for particao_plano, particao_handoff in zip(primeira_onda["particoes"], particoes_handoff):
        # `unidades` no índice é lista de IDs; os objetos moram nas linhas.
        ids_handoff = particao_handoff.get("unidades")
        if not isinstance(ids_handoff, list) or ids_handoff != particao_plano["unidades"]:
            falhar("campanha-atual.jsonl diverge nas unidades de uma partição")
        inicial = particao_handoff.get("linha_inicial")
        final = particao_handoff.get("linha_final")
        if not isinstance(inicial, int) or not isinstance(final, int):
            falhar("campanha-atual.jsonl deve publicar linha_inicial e linha_final por partição")
        if inicial != proxima_linha_esperada or final != inicial + len(ids_handoff) - 1:
            falhar("campanha-atual.jsonl publicou range de linhas incoerente com as unidades")
        proxima_linha_esperada = final + 1
        simbolos_handoff = []
        for deslocamento, unidade_id in enumerate(ids_handoff):
            numero = inicial + deslocamento
            unidade_handoff = unidades_por_linha.get(numero)
            if unidade_handoff is None:
                falhar(f"campanha-atual.jsonl não publicou unidade na linha {numero}")
            linhas_cobertas.add(numero)
            if unidade_handoff.get("id") != unidade_id:
                falhar("campanha-atual.jsonl publicou unidade fora da ordem do índice")
            if unidade_handoff.get("particao") != particao_handoff.get("indice"):
                falhar("campanha-atual.jsonl publicou unidade com partição divergente")
            unidade_plano = unidades_por_id[unidade_id]
            contexto_handoff = unidade_handoff.get("contexto_relacionado")
            contexto_plano = unidade_plano.get("contexto_relacionado") or []
            if (not isinstance(contexto_handoff, list)
                    or len(contexto_handoff) != len(contexto_plano)):
                falhar("campanha-atual.jsonl diverge no contexto relacionado da unidade")
            # Comparação por projeção, não por igualdade: o handoff publica um
            # subconjunto do item do plano. O que aparece tem de bater exato; o
            # que não está na lista é campo fora do contrato.
            for item_handoff, item_plano in zip(contexto_handoff, contexto_plano):
                if not isinstance(item_handoff, dict):
                    falhar("campanha-atual.jsonl publicou contexto relacionado inválido")
                fora = set(item_handoff) - campos_contexto_handoff
                if fora:
                    falhar(
                        "campanha-atual.jsonl publicou campo fora do contrato no "
                        f"contexto relacionado: {sorted(fora)}"
                    )
                for campo, valor in item_handoff.items():
                    if item_plano.get(campo) != valor:
                        falhar(
                            f"campanha-atual.jsonl alterou `{campo}` do contexto relacionado"
                        )
                # `resumo_vizinho` vazio é omitido de propósito. Ausência não
                # pode encobrir um resumo que o plano tem: isso esconderia do
                # analista que o vizinho já foi lido.
                if (not item_handoff.get("resumo_vizinho")
                        and item_plano.get("resumo_vizinho")):
                    falhar("campanha-atual.jsonl omitiu resumo_vizinho preenchido no plano")
            for registro in unidade_handoff.get("simbolos", []):
                if nos_por_id.get(registro.get("simbolo")) != registro.get("hash"):
                    falhar("campanha-atual.jsonl referencia símbolo/hash fora do catálogo")
                if registro.get("unidade_id") != unidade_id:
                    falhar("campanha-atual.jsonl publicou provenance incompleto por símbolo")
                # Campanha e geração são herdadas do cabeçalho: repetir por
                # símbolo é justamente o que inflava o handoff.
                if "campanha_id" in registro or "geracao_catalogo" in registro:
                    falhar("campanha-atual.jsonl repetiu provenance herdada no símbolo")
                # A classificação preliminar do planner (`evidencias`, `resumo`,
                # `motivo_tier`) e as métricas AST não vão ao handoff: o analista
                # as substitui pelas dele, e copiá-las foi como nasceu evento com
                # `revisado=true` sem uma referência a arquivo:linha.
                fora = set(registro) - campos_simbolo_handoff
                if fora:
                    falhar(
                        "campanha-atual.jsonl publicou campo fora do contrato no "
                        f"símbolo: {sorted(fora)}"
                    )
                simbolos_handoff.append(registro.get("simbolo"))
        if simbolos_handoff != particao_plano["simbolos"]:
            falhar("campanha-atual.jsonl diverge nos símbolos de uma partição")
    if linhas_cobertas != set(unidades_por_linha):
        falhar("campanha-atual.jsonl publicou unidade fora do índice de partições")
PY

# Troca por rename no mesmo volume. Qualquer falha restaura a pasta anterior.
etapa "trocando .harness atomicamente"
if [ -d "$H" ]; then
  mv "$H" "$RETIRING"
  if ! mv "$STAGE" "$H"; then
    mv "$RETIRING" "$H"
    exit 1
  fi
  if ! rm -rf "$RETIRING"; then
    rm -rf "$H"
    mv "$RETIRING" "$H"
    echo "não foi possível remover a pasta substituída; atualização revertida" >&2
    exit 1
  fi
  echo ".harness atualizado atomicamente; conhecimento humano preservado"
else
  mv "$STAGE" "$H"
  echo ".harness criado atomicamente com o contrato atual"
fi

etapa "publicando steering e agents em $KIRO_ROOT"
if [ "$ATUALIZAR_MODELO" -eq 1 ]; then
  echo "  aviso: --atualizar-modelo é obsoleto e ignorado; steering e agents já são sempre atualizados"
fi
install_managed_markdown "$AQUI/steering" "$KIRO_ROOT/steering" "steering"
install_managed_markdown "$AQUI/agents" "$KIRO_ROOT/agents" "agent"
install_permissoes_usuario "$KIRO_ROOT"

etapa "configurando exclude local e hooks do clone"
grep -qx ".harness/" "$REPO/.git/info/exclude" 2>/dev/null || echo ".harness/" >> "$REPO/.git/info/exclude"
grep -qx ".kiroignore" "$REPO/.git/info/exclude" 2>/dev/null || echo ".kiroignore" >> "$REPO/.git/info/exclude"

# .kiroignore: mantém as ferramentas de BUSCA do agente fora dos gerados grandes.
#
# Sem isto, `grep_search` varre `.harness/` inteiro. Num repo real isso são
# dezenas de MB — `plano-mapeamento.json` sozinho passa de 50 MB — com linhas de
# vários megabytes. O tool devolve duas linhas de contexto por acerto, então
# alguns acertos despejam megabytes no contexto do agente. Ele engasga por
# minutos e, como as tool calls serializam na sessão, as outras partições da onda
# param sem nenhum diálogo aparecer.
#
# Não afeta o servidor MCP `@harness`: ele lê os arquivos direto em Python, fora
# da camada de ferramentas do Kiro.
#
# O agente não pode criar este arquivo (invariante do Kiro), então quem publica é
# este script. Nunca sobrescreve: se existe, o operador é o dono.
if [ -e "$REPO/.kiroignore" ]; then
  echo "  .kiroignore já existe, preservado"
else
  cat >"$REPO/.kiroignore" <<'KIROIGN'
# Publicado por kiro-harness. Mantém as ferramentas de busca do agente fora dos
# artefatos gerados grandes. O instalador nunca sobrescreve este arquivo.
#
# O servidor MCP `@harness` NÃO é afetado: lê os arquivos direto em Python, fora
# da camada de ferramentas. `harness_buscar` e `harness_no` seguem respondendo
# sobre o catálogo completo — use-os em vez de grep.

# SÓ o que o agente nunca deveria grepar. Estes respondem por ~90% do peso de
# `.harness/` e nenhum é caminho documentado de consulta:
#   plano-mapeamento.json  o contrato proíbe abrir inteiro; use plano-mapeamento.md
#   catalogo.json          fonte dos scripts e do MCP; o resumo é catalogo.md
#   mapa-semantico.jsonl   overlay append-only; o plano já projeta o conteúdo
.harness/plano-mapeamento.json
.harness/catalogo.json
.harness/mapa-semantico.jsonl
.harness/telemetria-mapeamento.jsonl

# NÃO ignorados de propósito, porque o contrato manda consultá-los por texto:
#   catalogo.md          regra 1 do harness.md: "case os termos contra o catálogo
#                        com busca por texto"
#   plano-mapeamento.md  consulta dirigida, por trecho
#   anotacoes.md, regras.md, transversais.md, pendentes.md, fluxos-e2e.md,
#   vocabulario.md, arquitetura.md, trabalhos/  conhecimento humano e resumos

# Saída de build e cache de IDE: ruído para busca semântica
**/bin/
**/obj/
.vs/
KIROIGN
  echo "  .kiroignore publicado (fora do git via info/exclude)"
fi

hook_body='#!/bin/sh
# kiro-harness-managed: reextrai, replaneja e republica arquitetura
repo="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$repo" 2>/dev/null || exit 0
# worktree de parte do /reuso-granular (.git é arquivo): o pipeline roda só no checkout principal
[ -d .git ] || exit 0
if [ -f .harness/extrair.py ]; then
  log=".harness/.pipeline-hook-$$.log"
  falha=".harness/falha-pipeline.md"
  orfaos=".harness/eventos-orfaos.md"
  pendente=0
  for env in .harness/eventos-*.jsonl; do
    [ -f "$env" ] && pendente=1
  done
  if [ "$pendente" = "1" ]; then
    {
      printf "# Envelopes de mapeamento pendentes — pipeline automático não rodou\n\n"
      printf "Existe envelope de leitura gravado e ainda não aplicado. Replanejar agora trocaria a geração do catálogo e invalidaria esses eventos, descartando leitura de modelo já paga.\n\n"
      printf "Aplique cada envelope, ou apague o que for lixo, e só então rode o pipeline:\n\n"
      printf "\`\`\`text\n"
      for env in .harness/eventos-*.jsonl; do
        [ -f "$env" ] || continue
        printf "python .harness/planejar_mapeamento.py --aplicar-eventos %s\n" "$env"
      done
      printf "python .harness/extrair.py\n"
      printf "python .harness/planejar_mapeamento.py\n"
      printf "python .harness/arquitetura.py\n"
      printf "\`\`\`\n\n"
      printf "Envelope de campanha antiga é rejeitado por geração; nesse caso apague-o e refaça a onda.\n"
    } >"$orfaos"
    exit 0
  fi
  rm -f "$orfaos"
  if python3 .harness/extrair.py >"$log" 2>&1 &&
     python3 .harness/planejar_mapeamento.py >>"$log" 2>&1 &&
     python3 .harness/arquitetura.py >>"$log" 2>&1; then
    rm -f "$falha" "$log"
  else
    {
      printf "# Falha no pipeline automático\n\n"
      printf "O hook não concluiu \`extrair → planejar_mapeamento → arquitetura\`. Não confie nos artefatos como uma geração coerente até executar o pipeline manualmente.\n\n"
      printf "\`\`\`text\n"
      cat "$log"
      printf "\n\`\`\`\n"
    } >"$falha"
    rm -f "$log"
  fi
fi
exit 0
'
for hk in post-merge post-checkout post-rewrite; do
  hp="$REPO/.git/hooks/$hk"
  if [ ! -f "$hp" ] || grep -Eq 'kiro-harness-managed|# harness:' "$hp"; then
    printf '%s' "$hook_body" > "$hp"
    chmod +x "$hp"
  else
    echo "hook $hk já existe e não é gerenciado; acrescente manualmente extrair.py, planejar_mapeamento.py e arquitetura.py"
  fi
done

echo "agents: mapear (orquestrador, Sonnet 5 — roda o pipeline e aplica os envelopes)"
echo "        mapear-forte/mapear-medio (Sonnet 5), mapear-economico (Haiku 4.5), mapear-excepcional (Opus 5 sob escalonamento) — analistas read-only"
# ---- camada MCP (aditiva, não fatal). O servidor já foi publicado em .harness/ junto com o template.
if [ "${SEM_POWER:-0}" != "1" ] && [ -f "$AQUI/instalar-power.sh" ]; then
  etapa "camada MCP (@harness)"
  bash "$AQUI/instalar-power.sh" "$REPO" || echo "  aviso: camada MCP não instalou. O harness está completo; rode instalar-power.sh depois."
fi

etapa "instalação concluída"
echo "ok. git status deve estar limpo:"
git -C "$REPO" status --short | head -5
