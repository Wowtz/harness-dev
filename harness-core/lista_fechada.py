#!/usr/bin/env python3
"""A conferência que fecha o valor: depois de `if (!Colunas.Contains(ordem)) return …;`, `ordem` só pode ser item da lista.

Nome de coluna, de arquivo ou de destino tirado de lista fechada é o conserto que as regras pedem: quem confere assim não é acusado.
A pergunta é uma só, em C#, TypeScript e Python: neste ponto do código, o valor só pode ser texto escrito no projeto (ou vazio, número,
nome sem símbolo)? Valem a saída antecipada, o ramo do `if`, o ternário e o filtro pela lista. Não valem lista que veio de fora, sentido
trocado, conferência junto de outra condição nem valor trocado depois. Conferência que mora noutro arquivo vira dúvida, não prova.
"""
from __future__ import annotations

import ast
import re

from fragilidades import CONFIG, DESCONHECIDA, ENTRADA

NAO, TALVEZ, SIM = range(3)
NADA, DUVIDA = ("prova", None), ("talvez",)
# Só o nome do método diz que ele confere: o que ele aceita, uma pessoa lê.
RE_PARECE_CONFERIR = re.compile(r"(?i)valid|permit|permis|allow|aceit|accept|segur|safe|proib|forbid|bloque|block|suspeit|conhecid|known|suport|support")
ACHOU = {(">=", "0"), (">", "-1"), ("!=", "-1"), ("!==", "-1")}  # Array.IndexOf(Lista, x) >= 0
NAO_ACHOU = {("<", "0"), ("<=", "-1"), ("==", "-1"), ("===", "-1")}
_DE_TEXTO = r"(?:[?!]?\.(?:To(?:Lower|Upper)(?:Invariant)?|Trim|ToString|to(?:Lower|Upper)Case|trim|toString|lower|upper|strip)\([^()]*\))*!?"


def fecha(condicao: tuple, vale: bool) -> int:
    """Com a condição valendo `vale`, o valor é da lista? Nós: ("nao", x), ("e" ou "ou", a, b, …), ("prova", quando) e ("talvez",)."""
    operador, *partes = condicao
    if operador == "nao":
        return fecha(partes[0], not vale)
    if operador in ("e", "ou"):
        return (max if (operador == "e") == vale else min)(fecha(p, vale) for p in partes)
    return TALVEZ if operador == "talvez" else SIM if partes[0] is vale else NAO


def so_nome(padrao: str, folga: bool, inteiro: bool = False) -> bool:
    """A expressão regular, presa nas duas pontas, só aceita letra, número e `_` (com `folga`, também `-`, `.` e espaço)?"""
    padrao = re.sub(r"^\(\?i\)", "", padrao)
    if not inteiro and not (re.match(r"\^|\\A", padrao) and re.search(r"(?:\$|\\[zZ])$", padrao)):
        return False
    miolo = re.sub(r"^(?:\^|\\A)|(?:\$|\\[zZ])$", "", padrao)
    solto = r"(?!-[^\]])"  # em `[A-z]` o traço faz faixa, e entram `[`, `\` e `^`
    miolo = re.sub(rf"\[(?:[A-Z]-[A-Z]|[a-z]-[a-z]|\d-\d|[À-ÿ]-[À-ÿ]|\\[wd]|[A-Za-zÀ-ÿ\d_]{solto}" +
                   (rf"|\\[-.]|[. ]{solto}|-(?=\])|(?<=\[)-|(?<=\\[wd])-" if folga else "") + r")+\]", "w", miolo)
    miolo = re.sub(r"\\[wd]" + (r"|\\[-.]|[- ]" if folga else ""), "w", miolo)
    miolo = re.sub(r"(?<!\()[+*?]|\{\d+(?:,\d*)?\}", "", miolo)
    while (menor := re.sub(r"\((?:\?:)?[\w|]*\)", "w", miolo)) != miolo:
        miolo = menor
    return bool(re.fullmatch(r"\w+", miolo))


class _Conferencia:
    """O que as três linguagens têm em comum: quem é o valor, o que é lista do projeto e o que cada chamada prova."""

    def __init__(self, fonte):
        self.f, self._prontos, self._listas = fonte, {}, {}

    def texto(self, no) -> str:
        return re.sub(r"\s+", " ", self.f.t(no)).strip()

    def e(self, no, alvo: str) -> bool:
        return no is not None and bool(re.fullmatch(re.escape(alvo) + _DE_TEXTO, self.texto(no)))

    def _de_onde(self, no) -> int:
        """A origem da lista, calculada uma vez. Quem volta a ela no meio da conta (`x = x.Where(…)`) recebe "não sei"."""
        chave = self.onde(no)
        if chave not in self._listas:
            self._listas[chave] = DESCONHECIDA
            self._listas[chave] = self.f.origem(no, prof=1)
        return self._listas[chave]

    def lista(self, no) -> bool:
        return no is not None and self._de_onde(no) <= CONFIG

    def na_lista(self, no) -> tuple:
        """O valor foi procurado em `no`: lista do projeto prova; de origem incerta, é dúvida; a que veio de fora não confere nada."""
        origem = self._de_onde(no) if no is not None else ENTRADA
        return ("prova", True) if origem <= CONFIG else NADA if origem == ENTRADA else DUVIDA

    def nivel(self, no, alvo: str, folga: bool) -> int:
        """SIM, TALVEZ ou NAO: o valor `alvo`, usado em `no`, já foi conferido numa lista fechada."""
        chave = (self.onde(no), alvo, folga)
        if chave not in self._prontos:
            self._prontos[chave] = NAO  # quem perguntar de novo no meio do caminho não entra em círculo
            maior, desde = max(self.guardas(no, re.sub(r"\s+", " ", alvo), folga), default=(NAO, 0))
            self._prontos[chave] = maior if maior and not self.trocado(no, alvo, desde) else NAO
        return self._prontos[chave]


class _Arvore(_Conferencia):
    """C# e TypeScript, lidos pelo tree-sitter."""
    SE = BLOCO = SAI = PARA = ()
    ATRIBUI = ("assignment_expression", "augmented_assignment_expression")

    def onde(self, no):
        return no.start_byte, no.end_byte

    def campo(self, no, nome: str):
        return no.child_by_field_name(nome)

    def operador(self, no) -> str:
        return self.f.t(self.campo(no, "operator"))

    def guardas(self, no, alvo: str, folga: bool):
        """(o que cada `if` no caminho garante, a posição de onde passa a valer)."""
        filho, atual = no, no.parent
        while atual is not None and atual.type not in self.PARA:
            if atual.type in self.SE:
                if (condicao := self.campo(atual, "condition")) != filho:
                    yield fecha(self.condicao(condicao, alvo, folga), self.campo(atual, "alternative") != filho), filho.start_byte
            elif atual.type == "binary_expression" and self.operador(atual) in ("&&", "||") and self.campo(atual, "right") == filho:
                yield fecha(self.condicao(self.campo(atual, "left"), alvo, folga), self.operador(atual) == "&&"), filho.start_byte
            elif atual.type in self.BLOCO:
                for antes in atual.named_children:
                    if antes.start_byte >= filho.start_byte:
                        break
                    antes = antes.named_children[0] if antes.type == "global_statement" and antes.named_children else antes
                    if antes.type == "expression_statement" and self.repoe(antes, alvo):
                        yield SIM, antes.end_byte
                    if antes.type == "if_statement" and self.campo(antes, "alternative") is None and self.sai(self.campo(antes, "consequence"), alvo):
                        yield fecha(self.condicao(self.campo(antes, "condition"), alvo, folga), False), antes.end_byte
            filho, atual = atual, atual.parent

    def repoe(self, no, alvo: str) -> bool:
        """`x = "id";` ou `x = Lista.Contains(x) ? x : "id";`: daqui em diante o valor é do projeto."""
        no = no.named_children[0] if no.type == "expression_statement" and no.named_children else no
        return no.type == "assignment_expression" and self.operador(no) in ("", "=") and self.e(self.campo(no, "left"), alvo) and self.lista(self.campo(no, "right"))

    def sai(self, no, alvo: str) -> bool:
        """O ramo abandona o caminho, ou troca o valor por um do projeto."""
        while no is not None and no.type in ("block", "statement_block") and no.named_children:
            no = no.named_children[-1]
        return no is not None and (no.type in self.SAI or self.repoe(no, alvo))

    def trocado(self, no, alvo: str, desde: int) -> bool:
        return any(self.e(self.campo(a, "left"), alvo) and desde <= a.start_byte and a.end_byte <= no.start_byte and not self.lista(self.campo(a, "right"))
                   for tipo in self.ATRIBUI for a in self.f.nos[tipo])

    def condicao(self, no, alvo: str, folga: bool, prof: int = 0) -> tuple:
        """A condição como `fecha` lê, do ponto de vista de `alvo`."""
        if no is None or prof > 8:
            return NADA
        seguir = lambda n: self.condicao(n, alvo, folga, prof + 1)
        if no.type in ("parenthesized_expression", "await_expression") and no.named_children:
            return seguir(no.named_children[0])
        if no.type in ("prefix_unary_expression", "unary_expression"):
            return ("nao", seguir(no.named_children[0])) if self.f.t(no)[:1] == "!" else NADA
        if no.type == "binary_expression":
            a, operador, b = self.campo(no, "left"), self.operador(no), self.campo(no, "right")
            if operador in ("&&", "||"):
                return ("e" if operador == "&&" else "ou", seguir(a), seguir(b))
            if operador == "in" and self.e(a, alvo):
                return self.na_lista(b)
            if self.procura(a, alvo):
                par = (operador, self.f.t(b))
                return ("prova", True) if par in ACHOU else ("prova", False) if par in NAO_ACHOU else NADA
            for valor, outro in ((a, b), (b, a)):
                texto = self.f.t(outro)
                if operador[:2] in ("==", "!="):
                    if texto in ("true", "false"):
                        return seguir(valor) if (texto == "true") == (operador[0] == "=") else ("nao", seguir(valor))
                    if self.e(valor, alvo) and self.lista(outro):
                        return ("prova", operador[0] == "=")
            return NADA
        return self.prova(no, alvo, folga, prof)

    def cada_item(self, nome: str, predicado, folga: bool, prof: int, todos: tuple, algum: tuple) -> tuple:
        """`colunas.All(Lista.Contains)` prova quando é verdade; `colunas.Any(c => !Lista.Contains(c))`, quando é mentira."""
        if nome in todos:
            return ("prova", True) if self.predicado(predicado, folga, True, prof) == SIM else NADA
        return ("prova", False) if nome in algum and self.predicado(predicado, folga, False, prof) == SIM else NADA

    def funcao_do_arquivo(self, funcao, valores: list, nome: str, alvo: str, folga: bool, prof: int) -> tuple:
        """O predicado do próprio arquivo é lido; o de fora só conta pelo nome."""
        posicao = next((i for i, v in enumerate(valores) if self.e(v, alvo)), None)
        if posicao is None:
            return NADA
        if funcao is not None and posicao < len(nomes := self.parametros(funcao)):
            retornos = self.retornos(funcao)
            provas = [max(fecha(self.condicao(r, nomes[posicao], folga, prof + 1), True), self.nivel(r, nomes[posicao], folga)) for r in retornos if self.f.t(r) != "false"]
            if provas and min(provas) == SIM:
                return ("prova", True)
        return DUVIDA if RE_PARECE_CONFERIR.search(nome) else NADA


class EmCs(_Arvore):
    SE, BLOCO = ("if_statement", "conditional_expression"), ("block", "compilation_unit", "switch_section")
    SAI = ("return_statement", "throw_statement", "continue_statement", "break_statement")
    PARA = ("class_declaration", "record_declaration", "struct_declaration", "interface_declaration")
    CONVERTEM = {"int", "long", "short", "decimal", "double", "float", "bool", "Guid", "DateTime", "DateTimeOffset", "DateOnly", "TimeOnly", "TimeSpan", "Enum", "Ulid", "byte"}
    _ITEM = r"(?:§|[A-Z]\w*(?:\.\w+)+)"
    RE_UM_DE = re.compile(rf"\(*\s*{_ITEM}(?:\s*\bor\b\s*{_ITEM})*\s*\)*")
    RE_NENHUM_DE = re.compile(rf"not\s*{_ITEM}(?:\s*and\s+not\s*{_ITEM})*|not\s*\(\s*{_ITEM}(?:\s*or\s*{_ITEM})*\s*\)")

    def procura(self, no, alvo: str) -> bool:
        """`Array.IndexOf(Lista, x)` ou `Lista.IndexOf(x)`."""
        if no.type != "invocation_expression" or self.f.chamada(no)[1] != "IndexOf":
            return False
        valores = [v for _, v in self.f.argumentos(no)]
        return len(valores) > 1 and self.e(valores[1], alvo) and self.lista(valores[0]) or bool(valores) and self.e(valores[0], alvo) and self.lista(self.base(no))

    def base(self, no):
        funcao = self.campo(no, "function")
        return self.campo(funcao, "expression") if funcao is not None and funcao.type == "member_access_expression" else None

    def _padrao(self, expressao, padrao, alvo: str, folga: bool, prof: int) -> tuple:
        """`x is null`, `x is not ("a" or "b")`, `Lista.Contains(x) is false`. O leitor deixa `|| resto` dentro do padrão constante."""
        negado = padrao.type == "negated_pattern"
        interno = padrao.named_children[0] if negado and padrao.named_children else padrao
        dentro = interno.named_children[0] if interno.type == "constant_pattern" and interno.named_children else None

        def um(texto: str) -> tuple:
            if texto in ("true", "false"):
                verdade = self.condicao(expressao, alvo, folga, prof + 1)
                return verdade if (texto == "true") != negado else ("nao", verdade)
            texto = re.sub(r'\$?@?"(?:[^"\\]|\\.)*"|\'[^\']*\'|\bnull\b|\b\d+\b', "§", ("not " if negado else "") + texto)
            if not self.e(expressao, alvo):
                return NADA
            return ("prova", True) if self.RE_UM_DE.fullmatch(texto) else ("prova", False) if self.RE_NENHUM_DE.fullmatch(texto) else NADA

        def solta(n) -> tuple:
            if n.type == "binary_expression" and self.operador(n) in ("&&", "||"):
                return ("e" if self.operador(n) == "&&" else "ou", solta(self.campo(n, "left")), self.condicao(self.campo(n, "right"), alvo, folga, prof + 1))
            return um(self.texto(n))
        return solta(dentro) if dentro is not None else um(self.texto(interno))

    def prova(self, no, alvo: str, folga: bool, prof: int) -> tuple:
        f = self.f
        if no.type == "is_pattern_expression":
            return self._padrao(self.campo(no, "expression"), self.campo(no, "pattern"), alvo, folga, prof)
        if no.type != "invocation_expression":
            return NADA
        (receptor, nome), base, valores = f.chamada(no), self.base(no), [v for _, v in f.argumentos(no)]
        primeiro, simples = valores[0] if valores else None, receptor.split(".")[-1].rstrip("?!")
        if nome in ("IsNullOrEmpty", "IsNullOrWhiteSpace"):
            return ("prova", True) if self.e(primeiro, alvo) else NADA
        if nome in ("Contains", "ContainsKey", "TryGetValue") and self.e(primeiro, alvo):
            return self.na_lista(base)
        if nome == "Equals":
            lados = ([base] if base is not None and base.type != "predefined_type" else []) + valores[:2]
            return ("prova", True) if any(self.e(a, alvo) and self.lista(b) for a in lados for b in lados if a != b) else NADA
        if simples in self.CONVERTEM and nome in ("TryParse", "TryParseExact", "IsDefined"):
            return ("prova", True) if any(self.e(v, alvo) for v in valores) else NADA
        if nome == "IsMatch" and self.e(primeiro, alvo):
            declarada = f.constante(valores[1]) if simples == "Regex" and len(valores) > 1 else self._expressao(base)
            literal = re.search(r'@?"((?:[^"\\]|\\.)*)"', declarada)
            return ("prova", True) if literal and "Multiline" not in declarada + f.t(no) and so_nome(literal.group(1), folga) else NADA
        if nome in ("All", "Any", "Exists", "TrueForAll") and base is not None:
            if nome == "Any" and not valores and base.type == "invocation_expression" and f.chamada(base)[1] == "Except":
                fora = [v for _, v in f.argumentos(base)]
                return ("prova", False) if self.e(self.base(base), alvo) and fora and self.lista(fora[0]) else NADA
            if self.e(base, alvo):
                return self.cada_item(nome, primeiro, folga, prof, ("All", "TrueForAll"), ("Any", "Exists"))
            corpo = self._lambda(primeiro)[1]
            return ("prova", True) if nome in ("Any", "Exists") and corpo is not None and self.lista(base) and fecha(self.condicao(corpo, alvo, folga, prof + 1), True) == SIM else NADA
        classe = f.classe(no)
        do_arquivo = f.metodo_do_arquivo(nome) if base is None or receptor == "this" or classe is not None and simples == f.t(self.campo(classe, "name")) else None
        return self.funcao_do_arquivo(do_arquivo, valores, nome, alvo, folga, prof)

    def _expressao(self, base) -> str:
        """O texto de onde a `Regex` nasce: `new(@"…")` do campo ou `[GeneratedRegex(@"…")]`."""
        nome = self.f.t(base).split("(")[0].split(".")[-1]
        gerada = re.search(rf"GeneratedRegex\(([^\]]*)\]\s*(?:\w+\s+)*partial\s+Regex\s+{re.escape(nome)}\b", self.f.codigo)
        return gerada.group(1) if gerada else self.f.constante(base) if base is not None and base.type == "identifier" else ""

    def _lambda(self, no) -> tuple:
        """(parâmetro, corpo) de `c => expressão`."""
        if no is None or no.type != "lambda_expression":
            return "", None
        parametros, corpo = self.f.parametros(no), self.campo(no, "body")
        return (parametros[0][1] if parametros else ""), corpo if corpo is not None and corpo.type != "block" else None

    def predicado(self, no, folga: bool, vale: bool, prof: int = 0) -> int:
        """`c => Lista.Contains(c)` ou `Lista.Contains`: com o resultado `vale`, o item é da lista?"""
        if no is not None and no.type == "member_access_expression" and self.f.t(self.campo(no, "name")) in ("Contains", "ContainsKey"):
            return fecha(self.na_lista(self.campo(no, "expression")), vale)
        parametro, corpo = self._lambda(no)
        return fecha(self.condicao(corpo, parametro, folga, prof + 1), vale) if corpo is not None and parametro else NAO

    def filtra(self, no, folga: bool) -> bool:
        """`colunas.Where(Lista.Contains)`, `colunas.Intersect(Lista)`, `Lista.First(c => c == x)`: só sobra o que está na lista."""
        nome, base, valores = self.f.chamada(no)[1], self.base(no), [v for _, v in self.f.argumentos(no)]
        if base is None or not valores or nome not in ("Where", "FindAll", "Intersect", "First", "FirstOrDefault", "Single", "SingleOrDefault", "Last", "LastOrDefault", "Find"):
            return False
        if self.lista(base):
            return len(valores) == 1 or self.lista(valores[1])
        return self.lista(valores[0]) if nome == "Intersect" else self.predicado(valores[0], folga, True) == SIM

    def parametros(self, funcao) -> list[str]:
        return [nome for _, nome, _ in self.f.parametros(funcao)]

    def retornos(self, funcao) -> list:
        corpo = self.campo(funcao, "body")
        if corpo is None or corpo.type != "block":
            return corpo.named_children[:1] if corpo is not None else []
        return [r.named_children[0] for r in self.f.nos["return_statement"] if corpo.start_byte <= r.start_byte < corpo.end_byte and r.named_children]


class EmTs(_Arvore):
    SE, BLOCO = ("if_statement", "ternary_expression"), ("statement_block", "program", "switch_case")
    SAI = ("return_statement", "throw_statement", "continue_statement", "break_statement")

    def texto(self, no) -> str:
        texto = re.sub(r"\s+as\s+[\w<>\[\]|'\". ]+$", "", super().texto(no))
        while m := re.fullmatch(r"String\((.*)\)|\((.*)\)", texto):
            texto = re.sub(r"\s+as\s+[\w<>\[\]|'\". ]+$", "", m.group(1) or m.group(2) or "")
        return re.sub(r"[?!](?=\.)", "", texto)

    def procura(self, no, alvo: str) -> bool:
        valores = self.f.argumentos(no) if no.type == "call_expression" else []
        return bool(valores) and self.f.nome_da_chamada(no).endswith(".indexOf") and self.e(valores[0], alvo) and self.lista(self.base(no))

    def base(self, no):
        funcao = self.campo(no, "function")
        return self.campo(funcao, "object") if funcao is not None and funcao.type == "member_expression" else None

    def _expressao(self, no) -> str:
        """O texto da expressão regular, direto ou da constante; "" com a opção `m`, em que `^` e `$` valem por linha."""
        if no is not None and no.type == "identifier":
            no = next((v for nomes in self.f.locais.values() for v in nomes.get(self.f.t(no), []) if v.type == "regex"), None)
        partes = re.fullmatch(r"/(.*)/([a-z]*)", self.f.t(no), re.S) if no is not None and no.type == "regex" else None
        return partes.group(1) if partes and "m" not in partes.group(2) else ""

    def prova(self, no, alvo: str, folga: bool, prof: int) -> tuple:
        f = self.f
        if no.type in ("identifier", "member_expression", "subscript_expression"):
            return ("prova", False) if self.e(no, alvo) else NADA  # `if (!x)`: vazio não faz mal
        if no.type != "call_expression":
            return NADA
        nome, base, valores = f.nome_da_chamada(no), self.base(no), f.argumentos(no)
        simples, primeiro = nome.rsplit(".", 1)[-1], valores[0] if valores else None
        if nome == "Object.hasOwn" and len(valores) > 1:
            return self.na_lista(valores[0]) if self.e(valores[1], alvo) else NADA
        if simples in ("includes", "has", "hasOwnProperty") and self.e(primeiro, alvo):
            return self.na_lista(base)
        if simples in ("test", "match"):
            valor, expressao = (primeiro, base) if simples == "test" else (base, primeiro)
            return ("prova", True) if self.e(valor, alvo) and so_nome(self._expressao(expressao), folga) else NADA
        if simples in ("some", "every") and base is not None:
            if self.e(base, alvo):
                return self.cada_item(simples, primeiro, folga, prof, ("every",), ("some",))
            corpo = self._seta(primeiro)[1]
            return ("prova", True) if simples == "some" and corpo is not None and self.lista(base) and fecha(self.condicao(corpo, alvo, folga, prof + 1), True) == SIM else NADA
        return self.funcao_do_arquivo(self._funcao(nome) if base is None else None, valores, simples, alvo, folga, prof)

    def _funcao(self, nome: str):
        declarada = next((n for n in self.f.nos["function_declaration"] if self.f.t(self.campo(n, "name")) == nome), None)
        return declarada or next((v for nomes in self.f.locais.values() for v in nomes.get(nome, []) if v.type in ("arrow_function", "function_expression")), None)

    def _seta(self, no) -> tuple:
        if no is None or no.type != "arrow_function":
            return "", None
        nomes, corpo = self.parametros(no), self.campo(no, "body")
        return (nomes[0] if nomes else ""), corpo if corpo is not None and corpo.type != "statement_block" else None

    def predicado(self, no, folga: bool, vale: bool, prof: int = 0) -> int:
        parametro, corpo = self._seta(no)
        return fecha(self.condicao(corpo, parametro, folga, prof + 1), vale) if corpo is not None and parametro else NAO

    def filtra(self, no, folga: bool) -> bool:
        """`colunas.filter(c => LISTA.includes(c))` e `LISTA.find(c => c === x)`."""
        simples, base, valores = self.f.nome_da_chamada(no).rsplit(".", 1)[-1], self.base(no), self.f.argumentos(no)
        return base is not None and bool(valores) and simples in ("filter", "find") and (self.lista(base) or self.predicado(valores[0], folga, True) == SIM)

    def parametros(self, funcao) -> list[str]:
        return [nomes[0] if nomes else "" for nomes, _, _ in self.f.parametros(funcao)]

    def retornos(self, funcao) -> list:
        corpo = self.campo(funcao, "body")
        if corpo is None or corpo.type != "statement_block":
            return [corpo] if corpo is not None else []
        return [r.named_children[0] for r in self.f.nos["return_statement"] if corpo.start_byte <= r.start_byte < corpo.end_byte and r.named_children]


class EmPy(_Conferencia):
    """Python, lido pelo `ast` do próprio interpretador."""

    def texto(self, no) -> str:
        texto = super().texto(no)
        while m := re.fullmatch(r"(?:str|set|list|frozenset|tuple)\((.*)\)|\((.*)\)", texto):
            texto = m.group(1) or m.group(2) or ""
        return texto

    def onde(self, no):
        return no.lineno, no.col_offset, no.end_lineno, no.end_col_offset

    def guardas(self, no, alvo: str, folga: bool):
        f, filho, atual = self.f, no, self.f.pai.get(no)
        while atual is not None and not isinstance(atual, ast.ClassDef):
            if isinstance(atual, (ast.If, ast.IfExp, ast.While)) and filho is not atual.test:
                senao = atual.orelse if isinstance(atual.orelse, list) else [atual.orelse]
                yield fecha(self.condicao(atual.test, alvo, folga), not any(filho is s for s in senao)), filho.lineno
            for bloco in (b for b in (getattr(atual, "body", None), getattr(atual, "orelse", None), getattr(atual, "finalbody", None)) if isinstance(b, list) and any(filho is s for s in b)):
                for antes in bloco[:next(i for i, s in enumerate(bloco) if s is filho)]:
                    if isinstance(antes, ast.Assign) and self.e(antes.targets[0], alvo) and self.lista(antes.value):
                        yield SIM, antes.end_lineno
                    if isinstance(antes, ast.If) and not antes.orelse and self.sai(antes.body[-1], alvo):
                        yield fecha(self.condicao(antes.test, alvo, folga), False), antes.end_lineno
            filho, atual = atual, f.pai.get(atual)

    def sai(self, no, alvo: str) -> bool:
        if isinstance(no, ast.Assign):
            return self.e(no.targets[0], alvo) and self.lista(no.value)
        return isinstance(no, (ast.Return, ast.Raise, ast.Continue, ast.Break)) or \
            isinstance(no, ast.Expr) and isinstance(no.value, ast.Call) and bool(re.search(r"(?:^|\.)(?:abort|exit|fail)$", self.f.nome(no.value.func)))

    def trocado(self, no, alvo: str, desde: int) -> bool:
        return any(desde < a.lineno and a.end_lineno < no.lineno and any(self.e(t, alvo) for t in getattr(a, "targets", None) or [a.target]) and not self.lista(a.value)
                   for tipo in (ast.Assign, ast.AugAssign) for a in self.f.nos[tipo])

    def condicao(self, no, alvo: str, folga: bool, prof: int = 0) -> tuple:
        if no is None or prof > 8:
            return NADA
        seguir = lambda n: self.condicao(n, alvo, folga, prof + 1)
        if isinstance(no, ast.UnaryOp):
            return ("nao", seguir(no.operand)) if isinstance(no.op, ast.Not) else NADA
        if isinstance(no, ast.BoolOp):
            return ("e" if isinstance(no.op, ast.And) else "ou", *map(seguir, no.values))
        if isinstance(no, ast.Compare) and len(no.ops) == 1:
            a, operador, b = no.left, no.ops[0], no.comparators[0]
            if isinstance(operador, (ast.In, ast.NotIn)) and self.e(a, alvo) or isinstance(operador, ast.LtE) and self.e(a, alvo):
                achou = self.na_lista(b)
                return ("nao", achou) if isinstance(operador, ast.NotIn) else achou
            if isinstance(operador, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)):
                for valor, outro in ((a, b), (b, a)):
                    if self.e(valor, alvo) and self.lista(outro):
                        return ("prova", isinstance(operador, (ast.Eq, ast.Is)))
            return NADA
        if isinstance(no, ast.BinOp) and isinstance(no.op, ast.Sub):  # `if set(colunas) - PERMITIDAS:`
            return ("nao", self.na_lista(no.right)) if self.e(no.left, alvo) else NADA
        if isinstance(no, (ast.Name, ast.Attribute, ast.Subscript)):
            return ("prova", False) if self.e(no, alvo) else NADA
        return self.prova(no, alvo, folga, prof) if isinstance(no, ast.Call) else NADA

    def prova(self, no, alvo: str, folga: bool, prof: int) -> tuple:
        f, nome = self.f, self.f.nome(no.func)
        simples, base, primeiro = nome.rsplit(".", 1)[-1], getattr(no.func, "value", None), no.args[0] if no.args else None
        if simples in ("isalnum", "isdigit", "isdecimal", "isnumeric", "isidentifier", "isalpha") and self.e(base, alvo):
            return ("prova", True)
        if simples == "issubset" and self.e(base, alvo):
            return self.na_lista(primeiro)
        if simples in ("fullmatch", "match") and no.args:
            valor, padrao = (no.args[1], no.args[0]) if nome.startswith("re.") and len(no.args) > 1 else (primeiro, self._compilada(base))
            literal = padrao.value if isinstance(padrao, ast.Constant) and isinstance(padrao.value, str) else ""
            multilinha = re.search(r"\bre\.M(?:ULTILINE)?\b", f.t(no))
            return ("prova", True) if self.e(valor, alvo) and literal and not multilinha and so_nome(literal, folga, simples == "fullmatch") else NADA
        if simples in ("all", "any") and isinstance(primeiro, (ast.GeneratorExp, ast.ListComp)):
            gerador = primeiro.generators[0]
            if not self.e(gerador.iter, alvo) or not isinstance(gerador.target, ast.Name):
                return NADA
            item = self.condicao(primeiro.elt, gerador.target.id, folga, prof + 1)
            return ("prova", simples == "all") if fecha(item, simples == "all") == SIM else NADA
        posicao = next((i for i, a in enumerate(no.args) if self.e(a, alvo)), None)
        if posicao is None:
            return NADA
        funcao = next((d for tipo in (ast.FunctionDef, ast.AsyncFunctionDef) for d in f.nos[tipo] if d.name == nome), None)
        if funcao is not None and posicao < len(funcao.args.args):
            parametro = funcao.args.args[posicao].arg
            retornos = [r.value for r in ast.walk(funcao) if isinstance(r, ast.Return) and r.value is not None and f.t(r.value) != "False"]
            provas = [max(fecha(self.condicao(r, parametro, folga, prof + 1), True), self.nivel(r, parametro, folga)) for r in retornos]
            if provas and min(provas) == SIM:
                return ("prova", True)
        return DUVIDA if RE_PARECE_CONFERIR.search(simples) else NADA

    def _compilada(self, base):
        valor = next((v for nomes in self.f.locais.values() for v in nomes.get(self.f.t(base), [])), None) if base is not None else None
        return valor.args[0] if isinstance(valor, ast.Call) and self.f.nome(valor.func) == "re.compile" and valor.args and "re.M" not in self.f.t(valor) else None

    def filtra(self, no, folga: bool) -> bool:
        """`[c for c in colunas if c in PERMITIDAS]`."""
        gerador = no.generators[0]
        return isinstance(gerador.target, ast.Name) and any(fecha(self.condicao(i, gerador.target.id, folga), True) == SIM for i in gerador.ifs)
