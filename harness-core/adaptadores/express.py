"""Detecção conservadora de rotas Express com receptor e rota literais."""
from __future__ import annotations

import re

from .contrato import ContextoAdaptador, EndpointDetectado, ResultadoAdaptador, iterar_nos, texto_no


_IMPORT_EXPRESS = re.compile(r"(?:from\s*['\"]express['\"]|require\(\s*['\"]express['\"]\s*\)|\bexpress\s*\()")
_IMPORT_FASTIFY = re.compile(r"(?:from\s*['\"]fastify['\"]|require\(\s*['\"]fastify['\"]\s*\)|\bFastify\s*\()")
_BIND_EXPRESS = re.compile(r"\b(app|router)\b(?:\s*:\s*[^=;\n]+)?\s*=\s*(?:express\s*\(|express\.Router\s*\(|Router\s*\()")
_ROTA = re.compile(
    r"\b(?P<receptor>app|router)\s*\.\s*(?P<verbo>get|post|put|delete|patch)\s*"
    r"\(\s*(?P<q>['\"])(?P<rota>(?:\\.|(?!\3).)*)\3\s*,\s*"
    r"(?P<handler>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?|(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>))",
    re.S,
)


class AdaptadorExpress:
    nome = "express"

    def detectar(self, contexto: ContextoAdaptador) -> ResultadoAdaptador:
        fonte = contexto.fonte
        nos = list(iterar_nos(contexto.raiz_ast))
        executaveis = [(no, texto_no(no, fonte)) for no in nos
                       if getattr(no, "type", "") in ("import_statement", "call_expression")]
        if not any(_IMPORT_EXPRESS.search(trecho) for _, trecho in executaveis):
            return ResultadoAdaptador()
        misto = any(_IMPORT_FASTIFY.search(trecho) for _, trecho in executaveis)
        vinculados = set()
        for no in nos:
            if getattr(no, "type", "") == "variable_declarator":
                m = _BIND_EXPRESS.search(texto_no(no, fonte))
                if m:
                    vinculados.add(m.group(1))
        endpoints = []
        for no, trecho in executaveis:
            if getattr(no, "type", "") != "call_expression":
                continue
            m = _ROTA.search(trecho)
            if not m or (misto and m.group("receptor") not in vinculados):
                continue
            handler = m.group("handler").strip()
            if "=>" in handler or handler.startswith(("function", "async function")):
                handler = "<inline>"
            endpoints.append(EndpointDetectado(
                framework=self.nome,
                verbo=m.group("verbo").upper(),
                rota=m.group("rota"),
                linha=no.start_point[0] + 1,
                receptor=m.group("receptor"),
                handler=handler,
                evidencia=trecho[:180],
            ))
        return ResultadoAdaptador(endpoints=endpoints).ordenar()
