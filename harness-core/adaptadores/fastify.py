"""Detecção conservadora de rotas Fastify com receptor e rota literais."""
from __future__ import annotations

import re

from .contrato import ContextoAdaptador, EndpointDetectado, ResultadoAdaptador, iterar_nos, texto_no


_IMPORT_FASTIFY = re.compile(r"(?:from\s*['\"]fastify['\"]|require\(\s*['\"]fastify['\"]\s*\)|\b(?:Fastify|fastify)\s*\()")
_IMPORT_EXPRESS = re.compile(r"(?:from\s*['\"]express['\"]|require\(\s*['\"]express['\"]\s*\)|\bexpress\s*\()")
_BIND_FASTIFY = re.compile(r"\b(app|router|fastify)\b(?:\s*:\s*[^=;\n]+)?\s*=\s*(?:Fastify|fastify)\s*\(")
_PLUGIN_FASTIFY = re.compile(
    r"(?:function\s+\w*\s*|\w+\s*=\s*(?:async\s*)?)\(\s*"
    r"(?P<receptor>fastify|app|router)(?:\s*:\s*FastifyInstance)?\b"
)
_ROTA = re.compile(
    r"\b(?P<receptor>app|router|fastify)\s*\.\s*(?P<verbo>get|post|put|delete|patch)\s*"
    r"\(\s*(?P<q>['\"])(?P<rota>(?:\\.|(?!\3).)*)\3\s*,\s*"
    r"(?:\{.*?\}\s*,\s*)?"
    r"(?P<handler>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?|(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>))",
    re.S,
)
_ROUTE_CONFIG = re.compile(r"\b(?P<receptor>app|router|fastify)\s*\.\s*route\s*\(\s*\{(?P<corpo>.*)\}\s*\)", re.S)
_CAMPO_METODO = re.compile(r"\bmethod\s*:\s*(['\"])(GET|POST|PUT|DELETE|PATCH)\1", re.I)
_CAMPO_URL = re.compile(r"\b(?:url|path)\s*:\s*(['\"])((?:\\.|(?!\1).)*)\1", re.S)
_CAMPO_HANDLER = re.compile(
    r"\bhandler\s*:\s*(?P<handler>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?|(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>))",
    re.S,
)


def _receptores_plugin(fonte: str) -> set[str]:
    receptores = set()
    for achado in _PLUGIN_FASTIFY.finditer(fonte):
        receptor = achado.group("receptor")
        if receptor == "fastify" or "FastifyInstance" in achado.group(0):
            receptores.add(receptor)
    return receptores


def _handler_normalizado(handler: str) -> str:
    handler = handler.strip()
    if "=>" in handler or handler.startswith(("function", "async function")):
        return "<inline>"
    return handler


class AdaptadorFastify:
    nome = "fastify"

    def detectar(self, contexto: ContextoAdaptador) -> ResultadoAdaptador:
        fonte = contexto.fonte
        nos = list(iterar_nos(contexto.raiz_ast))
        executaveis = [(no, texto_no(no, fonte)) for no in nos
                       if getattr(no, "type", "") in ("import_statement", "call_expression")]
        plugins = _receptores_plugin(fonte)
        if not plugins and not any(_IMPORT_FASTIFY.search(trecho) for _, trecho in executaveis):
            return ResultadoAdaptador()
        misto = any(_IMPORT_EXPRESS.search(trecho) for _, trecho in executaveis)
        vinculados = set(plugins)
        for no in nos:
            if getattr(no, "type", "") == "variable_declarator":
                m = _BIND_FASTIFY.search(texto_no(no, fonte))
                if m:
                    vinculados.add(m.group(1))
        endpoints = []
        for no, trecho in executaveis:
            if getattr(no, "type", "") != "call_expression":
                continue
            m = _ROTA.search(trecho)
            if m and (not misto or m.group("receptor") in vinculados):
                endpoints.append(EndpointDetectado(
                    framework=self.nome,
                    verbo=m.group("verbo").upper(),
                    rota=m.group("rota"),
                    linha=no.start_point[0] + 1,
                    receptor=m.group("receptor"),
                    handler=_handler_normalizado(m.group("handler")),
                    evidencia=trecho[:180],
                ))
                continue
            configurada = _ROUTE_CONFIG.search(trecho)
            if not configurada or (misto and configurada.group("receptor") not in vinculados):
                continue
            corpo = configurada.group("corpo")
            metodo = _CAMPO_METODO.search(corpo)
            rota = _CAMPO_URL.search(corpo)
            handler = _CAMPO_HANDLER.search(corpo)
            if not metodo or not rota or not handler:
                continue
            endpoints.append(EndpointDetectado(
                framework=self.nome,
                verbo=metodo.group(2).upper(),
                rota=rota.group(2),
                linha=no.start_point[0] + 1,
                receptor=configurada.group("receptor"),
                handler=_handler_normalizado(handler.group("handler")),
                evidencia=trecho[:180],
            ))
        return ResultadoAdaptador(endpoints=endpoints).ordenar()
