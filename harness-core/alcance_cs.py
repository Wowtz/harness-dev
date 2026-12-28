#!/usr/bin/env python3
"""Até onde a entrada do usuário chega: o grafo de chamadas do C# e o caminho da porta até o ponto perigoso.

Um `RazorEngine.RunCompile(texto)` dentro de um serviço é só candidato. Ele vira crítico quando existe caminho em que um
endpoint aberto entrega o corpo da requisição àquele parâmetro. `Alcance.caminhos` refaz esse trajeto de trás para a frente,
argumento por argumento (chamada direta, interface → implementação, mediator → handler), e devolve a cadeia que o relatório
mostra. Sem o compilador, o destino de uma chamada sai do tipo declarado do receptor; receptor sem tipo à vista só casa com
nome raro no repositório.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Callable, NamedTuple

from fragilidades import CONFIG, DESCONHECIDA, ENTRADA, PARAMETRO, Achado
from fragilidades_cs import CLASSES, FonteCs, _sem_generico

ENVIAM = {"Send", "SendAsync", "Publish", "PublishAsync", "Dispatch", "DispatchAsync", "Enviar", "EnviarAsync", "Publicar", "PublicarAsync",
          "Execute", "ExecuteAsync", "InvokeAsync", "Request", "RequestAsync", "QueryAsync", "Enqueue", "Schedule"}
RE_TRATADOR = re.compile(r"^(?:\w+\.)*\w*(?:Handler|Consumer|Tratador|Manipulador|Behavior)\w*<\s*(?:\w+\.)*(\w+)")
RE_METODO_DE_TRATADOR = re.compile(r"^(?:Handle|Consume|Execute|Tratar|Processar|Run)")
# Nome da biblioteca padrão: com receptor sem tipo, não aponta para método do repositório.
COMUNS = {"Add", "AddRange", "Remove", "Contains", "ToString", "Equals", "GetHashCode", "Select", "Where", "First", "Single", "Any", "All", "Count", "ToList",
          "ToArray", "Create", "Dispose", "Get", "Set", "Invoke", "Run", "Start", "Stop", "Write", "Read", "Parse", "TryParse", "Format", "Join", "Split",
          "Replace", "Append", "Insert", "Clear", "Close", "Open", "Build", "Execute", "ExecuteAsync", "Send", "SendAsync", "Log", "Map", "Update", "Delete",
          "Find", "Load", "Save", "CopyTo", "Validate", "ValidateAsync", "Handle", "Next", "Trim", "Min", "Max", "Sum", "Skip", "Take", "OrderBy", "GroupBy"}
RE_FALA_DO_USUARIO = re.compile(
    r"\bUser\s*[?!]?\.\s*(?:Find|Claims|Identity|IsInRole|Get|Has|Obter)|ClaimsPrincipal|\.User\b(?!\w)|\b_?[iI]?(?:current|logged|usuario|session|sessao|user)"
    r"(?:User|Usuario|Usuário|Logado|Context|Contexto|Accessor|Provider|Service|Info|Atual)\b|(?i:tenant|inquilino)|AuthorizeAsync|"
    r"\b(?:User|Usuario|Owner|Dono|Investidor|Cliente|Account|Conta|Empresa|Customer|Buyer)(?:Id|Name|Guid|Cpf|Document\w*)\s*(?:==|\)|,|!=)|GetUserId|ObterUsuario|"
    r"ObterId(?:Do)?Usuario|GetUserIdentity")
# O tipo injetado diz mais do que o nome da variável: `usuario` pode ser a entidade ou quem está logado.
RE_TIPO_DE_QUEM_PEDE = re.compile(
    r"^(?:IUser|I?(?:Current|Logged|Authenticated)\w*User\w*|I?User(?:Context|Accessor|Identity|Session|Info|Principal)|I?IdentityService|"
    r"I?Usuario(?:Atual|Logado|Corrente|Autenticado|Contexto|Da\w+|De\w+)\w*|I?(?:Contexto|Sessao)\w*Usuario\w*|I?\w*(?:Tenant|Inquilino)\w*|ClaimsPrincipal|I?WorkContext)$")


class Chamada(NamedTuple):
    nome: str
    tipo: str                 # tipo do receptor, quando a declaração está à vista
    inicio: int
    fim: int
    linha: int
    mensagens: tuple[str, ...]


@dataclass
class Metodo:
    classe: str
    nome: str
    arquivo: str
    linha: int
    linha_final: int
    parametros: tuple[str, ...] = ()
    chamadas: list[Chamada] = field(default_factory=list)
    extensao: bool = False
    fala_do_usuario: bool = False

    @property
    def rotulo(self) -> str:
        return f"{self.classe}.{self.nome}" if self.classe else self.nome


class Caminho(NamedTuple):
    porta: object
    passos: tuple[str, ...]
    provado: bool             # cada argumento do trajeto foi conferido até a entrada


def _simples(tipo: str) -> str:
    return _sem_generico(tipo).split(".")[-1].rstrip("?! ")


def _elemento(tipo: str) -> str:
    achado = re.search(r"<\s*(?:\w+\.)*(\w+)\s*>\??$", tipo)
    return achado.group(1) if achado else ""


def _tipos_da_classe(f: FonteCs, classe) -> dict[str, str]:
    tipos = {nome: tipo for tipo, nome, _ in f.parametros(classe)}  # construtor primário
    corpo = classe.child_by_field_name("body")
    for membro in (corpo.children if corpo is not None else []):
        if membro.type == "property_declaration":
            tipos[f.t(membro.child_by_field_name("name"))] = f.t(membro.child_by_field_name("type"))
        elif membro.type == "field_declaration":
            declaracao = next((c for c in membro.children if c.type == "variable_declaration"), None)
            for d in (declaracao.named_children if declaracao is not None else []):
                if d.type == "variable_declarator":
                    tipos[f.t(d.child_by_field_name("name"))] = f.t(declaracao.child_by_field_name("type"))
    return tipos


def _tipos_das_lambdas(f: FonteCs, no) -> dict[str, str]:
    """Parâmetros com tipo das lambdas em volta do nó: `(CriarPedido comando, ISender envio) => envio.Send(comando)`."""
    tipos, atual = {}, no.parent
    while atual is not None and atual.type not in CLASSES:
        if atual.type == "lambda_expression":
            tipos = {**{n: t for t, n, _ in f.parametros(atual) if t}, **tipos}
        atual = atual.parent
    return tipos


def coletar_metodos(f: FonteCs) -> list[Metodo]:
    metodos: dict[int, Metodo] = {}
    tipos: dict[int, dict[str, str]] = {}
    por_classe: dict[int, dict[str, str]] = {}
    for tipo in ("method_declaration", "constructor_declaration", "property_declaration"):
        for no in f.nos[tipo]:
            classe = f.classe(no)
            if classe is None:
                continue
            if classe.id not in por_classe:
                por_classe[classe.id] = _tipos_da_classe(f, classe)
            parametros, texto = f.parametros(no) if tipo != "property_declaration" else [], f.t(no)
            quem_pede = {n for n, t in [*por_classe[classe.id].items(), *((n, t) for t, n, _ in parametros)] if RE_TIPO_DE_QUEM_PEDE.match(_simples(t))}
            metodos[no.id] = Metodo(f.t(classe.child_by_field_name("name")), f.t(no.child_by_field_name("name")), f.caminho, no.start_point[0] + 1,
                                    no.end_point[0] + 1, tuple(n for _, n, _ in parametros),
                                    extensao=bool(parametros) and "this " in f.t(parametros[0][2])[:40],
                                    fala_do_usuario=bool(RE_FALA_DO_USUARIO.search(texto)) or any(re.search(rf"\b{re.escape(n)}\b\s*[?!]?\.", texto) for n in quem_pede))
            tipos[no.id] = {**por_classe[classe.id], **{n: t for t, n, _ in parametros}}
    if f.nos["global_statement"]:
        metodos[f.raiz.id] = Metodo("", "Program", f.caminho, 1, f.raiz.end_point[0] + 1)
        tipos[f.raiz.id] = {}
    for d in f.nos["variable_declaration"]:
        escopo = f._raiz_do_escopo(d).id
        if escopo in tipos:
            tipo = f.t(d.child_by_field_name("type"))
            for v in (c for c in d.named_children if c.type == "variable_declarator"):
                valor = f.valor_declarado(v)
                if tipo == "var" and valor is not None and valor.type == "object_creation_expression":
                    tipos[escopo][f.t(v.child_by_field_name("name"))] = f.t(valor.child_by_field_name("type"))
                elif tipo != "var":
                    tipos[escopo][f.t(v.child_by_field_name("name"))] = tipo
    for laco in f.nos["foreach_statement"]:
        escopo = f._raiz_do_escopo(laco).id
        if escopo in tipos:
            declarado = f.t(laco.child_by_field_name("type"))
            tipos[escopo][f.t(laco.child_by_field_name("left"))] = declarado if declarado != "var" else \
                _elemento(tipos[escopo].get(f.t(laco.child_by_field_name("right")), ""))
    for no in f.nos["invocation_expression"]:
        escopo = f._raiz_do_escopo(no).id
        if escopo not in metodos and f.classe(no) is None:
            escopo = f.raiz.id  # lambda ou função local solta no Program.cs
        dono = metodos.get(escopo)
        if dono is None:
            continue
        receptor, nome = f.chamada(no)
        limpo, conhecidos = re.sub(r"^this\.|[?!]", "", receptor), {**tipos[escopo], **_tipos_das_lambdas(f, no)}
        if limpo in ("", "this", "base"):
            tipo = dono.classe
        else:
            tipo = _simples(conhecidos.get(limpo, "")) or (limpo.split(".")[-1] if re.fullmatch(r"(?:[A-Z]\w*\.)*[A-Z]\w*", limpo) else "")
        mensagens = []
        valores = [v for _, v in f.argumentos(no)]
        if nome in ENVIAM:
            for v in valores:
                if v.type == "object_creation_expression":
                    mensagens.append(_simples(f.t(v.child_by_field_name("type"))))
                elif v.type == "identifier" and conhecidos.get(f.t(v)):
                    mensagens.append(_simples(conhecidos[f.t(v)]))
        dono.chamadas.append(Chamada(nome, tipo, no.start_byte, no.end_byte, f.linha(no), tuple(mensagens)))
        for v in valores:  # `MapPost("/x", Handlers.Enviar)`, `itens.Select(Processar)`: método passado como valor
            if v.type == "identifier" and f.t(v)[:1].isupper():
                dono.chamadas.append(Chamada(f.t(v), dono.classe, 0, 0, f.linha(v), ()))
            elif v.type == "member_access_expression" and re.fullmatch(r"(?:\w+\.)*[A-Z]\w*\.[A-Z]\w*", f.t(v)):
                dono.chamadas.append(Chamada(f.t(v).split(".")[-1], f.t(v).split(".")[-2], 0, 0, f.linha(v), ()))
    return list(metodos.values())


class Alcance:
    def __init__(self, metodos: list[Metodo], classes: dict[str, tuple[list[str], list[str]]], tratam: dict[str, set[str]], portas: list,
                 ler: Callable[[str], FonteCs]):
        """`classes`: nome → (atributos, bases); `tratam`: mensagem → classes que a tratam; `ler`: arquivo → fonte parseada."""
        self.metodos, self.ler, self._familias = metodos, ler, {}
        self.bases = {nome: set(b) for nome, (_, b) in classes.items()}
        self.derivadas: dict[str, set[str]] = defaultdict(set)
        for nome, bases in self.bases.items():
            for base in bases:
                self.derivadas[base].add(nome)
        self.por_classe, self.por_nome, self.por_arquivo = defaultdict(list), defaultdict(list), defaultdict(list)
        for i, m in enumerate(metodos):
            self.por_classe[(m.classe, m.nome)].append(i)
            self.por_nome[m.nome].append(i)
            self.por_arquivo[m.arquivo].append(i)
        self.tratadores = {mensagem: [i for c in donos for i, m in enumerate(metodos) if m.classe == c and RE_METODO_DE_TRATADOR.match(m.nome)]
                           for mensagem, donos in tratam.items()}
        self.portas: dict[str, list] = defaultdict(list)
        for p in portas:
            self.portas[p.arquivo].append(p)
        self.vai: list[list[tuple[Chamada, tuple[int, ...]]]] = [[] for _ in metodos]
        self.vem: list[list[tuple[int, Chamada]]] = [[] for _ in metodos]
        for i, m in enumerate(metodos):
            for chamada in m.chamadas:
                destinos = self._destinos(chamada) - {i}
                if destinos:
                    self.vai[i].append((chamada, tuple(destinos)))
                    for d in destinos:
                        self.vem[d].append((i, chamada))

    def _familia(self, tipo: str) -> set[str]:
        """O tipo, quem o implementa ou deriva dele e as classes base."""
        if tipo not in self._familias:
            familia, pilha = {tipo}, [tipo]
            while pilha:
                atual = pilha.pop()
                novos = self.derivadas.get(atual, set()) - familia
                familia |= novos
                pilha += novos
            pilha = [tipo]
            while pilha:
                novos = self.bases.get(pilha.pop(), set()) - familia
                familia |= novos
                pilha += novos
            self._familias[tipo] = familia
        return self._familias[tipo]

    def _destinos(self, c: Chamada) -> set[int]:
        saida = {i for mensagem in c.mensagens for i in self.tratadores.get(mensagem, ())}
        if c.tipo:
            saida |= {i for tipo in self._familia(c.tipo) for i in self.por_classe.get((tipo, c.nome), ())}
        if not saida:
            candidatos = self.por_nome.get(c.nome, [])
            extensoes = [i for i in candidatos if self.metodos[i].extensao]
            if 0 < len(extensoes) <= 3:
                saida = set(extensoes)
            elif not c.tipo and c.nome not in COMUNS and len({self.metodos[i].classe for i in candidatos}) <= 2:
                saida = set(candidatos)
        return saida

    def metodo_em(self, arquivo: str, linha: int) -> int | None:
        dentro = [i for i in self.por_arquivo.get(arquivo, []) if self.metodos[i].linha <= linha <= self.metodos[i].linha_final]
        return min(dentro, key=lambda i: self.metodos[i].linha_final - self.metodos[i].linha, default=None)

    def portas_em(self, arquivo: str, linha: int) -> list:
        return [p for p in self.portas.get(arquivo, []) if p.linha <= linha <= max(p.linha_final, p.linha)]

    def alcancados(self, porta) -> set[int]:
        """Os métodos a que uma chamada nesta porta pode chegar, ela inclusive."""
        inicio = self.metodo_em(porta.arquivo, porta.linha)
        if inicio is None:
            return set()
        propria = self.metodos[inicio].nome == porta.nome
        visitados, pilha = {inicio} if propria else set(), []
        for chamada, destinos in self.vai[inicio]:
            if porta.linha <= chamada.linha <= max(porta.linha_final, porta.linha):
                pilha += destinos
        while pilha:
            atual = pilha.pop()
            if atual not in visitados:
                visitados.add(atual)
                pilha += [d for _, destinos in self.vai[atual] for d in destinos]
        return visitados

    def texto_alcancado(self, porta) -> str:
        """O código da porta e dos métodos a que ela chega, sem comentários: para perguntar se um assunto aparece. Um `\\f` separa cada um, a porta primeiro."""
        propria = (porta.arquivo, porta.linha, max(porta.linha_final, porta.linha))
        alcancados = {(m.arquivo, m.linha, m.linha_final) for m in map(self.metodos.__getitem__, self.alcancados(porta))} - {propria}
        return "\n\f\n".join("\n".join(self.ler.codigo(arquivo).splitlines()[inicio - 1:fim]) for arquivo, inicio, fim in [propria, *sorted(alcancados)])

    def _argumento(self, chamador: int, chamada: Chamada, alvo: int, parametros: tuple[str, ...]) -> tuple[int, tuple[str, ...]]:
        """(origem do que o chamador passa nos parâmetros que interessam, parâmetros do chamador de onde isso vem)."""
        if not parametros or not chamada.fim:
            return DESCONHECIDA, ()
        f, m = self.ler(self.metodos[chamador].arquivo), self.metodos[alvo]
        no = next((n for n in f.nos["invocation_expression"] if n.start_byte == chamada.inicio and n.end_byte == chamada.fim), None)
        if no is None:
            return DESCONHECIDA, ()
        if alvo in {i for mensagem in chamada.mensagens for i in self.tratadores.get(mensagem, ())}:
            campos = {p.partition(".")[2] for p in parametros}
            valores = [(v, campo) for _, v in f.argumentos(no) for campo in campos]
        else:
            valores = []
            for p in parametros:
                nome, _, campo = p.partition(".")
                posicao = m.parametros.index(nome) - m.extensao if nome in m.parametros else -1
                funcao = no.child_by_field_name("function")
                valores.append((f.argumento(no, posicao, nome) if posicao >= 0 else
                                funcao.child_by_field_name("expression") if funcao.type == "member_access_expression" else None, campo))
        origens = [f.origem_do_campo(v, campo) for v, campo in valores if v is not None]
        if not origens:
            return DESCONHECIDA, ()
        maior = max(o for o, _ in origens)
        return maior, tuple(sorted({p for o, nomes in origens if o == maior for p in nomes}))

    def caminhos(self, a: Achado, limite: int = 12) -> list[Caminho]:
        """Trajetos das portas até o achado. `provado` só quando cada argumento foi seguido até a entrada do usuário."""
        diretas = self.portas_em(a.arquivo, a.linha)
        inicio = self.metodo_em(a.arquivo, a.linha)
        if diretas:
            return [Caminho(p, (), a.origem == ENTRADA) for p in diretas[:limite]]
        if inicio is None:
            return []
        saida, vistos = [], {(inicio, a.parametros)}
        fila = deque([(inicio, tuple(a.parametros), (self.metodos[inicio].rotulo,), bool(a.parametros))])
        while fila and len(saida) < limite:
            atual, parametros, passos, provado = fila.popleft()
            for chamador, chamada in self.vem[atual] if len(passos) <= 9 else []:
                origem, novos = self._argumento(chamador, chamada, atual, parametros)
                if origem < DESCONHECIDA or (provado and origem == CONFIG):
                    continue  # quem chama passa texto fixo: por aqui o invasor não escolhe nada
                portas = self.portas_em(self.metodos[chamador].arquivo, chamada.linha)
                if portas:
                    saida += [Caminho(p, passos, provado and origem == ENTRADA) for p in portas]
                    continue
                segue = provado and origem == PARAMETRO
                estado = (chamador, novos if segue else ())
                if estado not in vistos:
                    vistos.add(estado)
                    fila.append((chamador, estado[1], (self.metodos[chamador].rotulo, *passos), segue))
        return sorted(saida, key=lambda c: (not c.provado, not c.porta.aberta, len(c.passos)))[:limite]
