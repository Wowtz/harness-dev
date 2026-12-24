#!/usr/bin/env python3
"""Testa harness-core/validar_entrega.py de verdade.

Integração .NET: monta num diretório temporário uma solução com biblioteca e
projeto xUnit (restaurada só do cache local do NuGet, sem rede) e percorre a
cascata inteira — build quebrado, teste falhando, cobertura abaixo, tudo verde —
e o teto de rodadas. Jest e tsc: os leitores são testados com saídas de exemplo.

Uso: python testar_validar_entrega.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NUCLEO = Path(__file__).resolve().parent.parent / "harness-core"
UTF8 = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}
CACHE_NUGET = Path(os.environ.get("NUGET_PACKAGES") or Path.home() / ".nuget" / "packages")
falhas = 0

for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


def checar(descricao: str, condicao: bool, detalhe: str = "") -> None:
    global falhas
    falhas += not condicao
    print(f"  [{'ok ' if condicao else 'FALHA'}] {descricao}" + (f"  → {detalhe}" if detalhe and not condicao else ""))


def versao_em_cache(pacote: str, preferidas: list[str]) -> str | None:
    pasta = CACHE_NUGET / pacote.lower()
    existentes = {p.name for p in pasta.iterdir()} if pasta.exists() else set()
    return next((v for v in preferidas if v in existentes), None)


CALCULADORA_OK = """namespace Calc;

public class Calculadora
{
    public int Somar(int a, int b) => a + b;

    public int Dividir(int a, int b)
    {
        if (b == 0)
            throw new System.DivideByZeroException();
        return a / b;
    }

    public string Classificar(int valor)
    {
        if (valor < 0)
            return "negativo";
        if (valor == 0)
            return "zero";
        return "positivo";
    }
}
"""

TESTES_PARCIAIS = """namespace Calc.Tests;

public class CalculadoraTests
{
    [Xunit.Fact]
    public void Soma() => Xunit.Assert.Equal(5, new Calculadora().Somar(2, 3));
}
"""

TESTES_COMPLETOS = """namespace Calc.Tests;

public class CalculadoraTests
{
    [Xunit.Fact]
    public void Soma() => Xunit.Assert.Equal(5, new Calculadora().Somar(2, 3));

    [Xunit.Fact]
    public void Divide() => Xunit.Assert.Equal(2, new Calculadora().Dividir(4, 2));

    [Xunit.Fact]
    public void DivideZero() => Xunit.Assert.Throws<System.DivideByZeroException>(() => new Calculadora().Dividir(1, 0));

    [Xunit.Theory]
    [Xunit.InlineData(-1, "negativo")]
    [Xunit.InlineData(0, "zero")]
    [Xunit.InlineData(7, "positivo")]
    public void Classifica(int valor, string esperado) => Xunit.Assert.Equal(esperado, new Calculadora().Classificar(valor));
}
"""


# Legado grande já commitado: intocado não é cobrado; tocado, sai no padrão (reforma), salvo
# decisão humana `reforma-adiada`, que o devolve ao "não piora".
LEGADO = "namespace Calc;\n\npublic class Legado\n{\n" + "".join(
    f"    public int Valor{i}() => {i};\n" for i in range(320)) + "}\n"

TRABALHO_PADRAO = "veredito: aprovado\n\n## Arquivos autorizados\n- `Calc/Calculadora.cs`\n- `Calc.Tests/CalculadoraTests.cs`\n"
TRABALHO_ESTRUTURA = TRABALHO_PADRAO + "- `Calc/Legado.cs`\n- `Calc/Util.cs`\n"


def montar_solucao(raiz: Path, versoes: dict) -> tuple[bool, str]:
    (raiz / "Calc").mkdir()
    (raiz / "Calc.Tests").mkdir()
    (raiz / "nuget.config").write_text(
        '<?xml version="1.0" encoding="utf-8"?><configuration><packageSources><clear />'
        f'<add key="cache" value="{CACHE_NUGET}" /></packageSources></configuration>\n', encoding="utf-8")
    (raiz / "Calc" / "Calc.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework>'
        "<Nullable>enable</Nullable></PropertyGroup></Project>\n", encoding="utf-8")
    (raiz / "Calc" / "Calculadora.cs").write_text(CALCULADORA_OK, encoding="utf-8")
    (raiz / "Calc" / "Legado.cs").write_text(LEGADO, encoding="utf-8")
    (raiz / ".gitignore").write_text("bin/\nobj/\n.harness/\n", encoding="utf-8")
    refs = "".join(f'<PackageReference Include="{p}" Version="{v}" />' for p, v in versoes.items())
    (raiz / "Calc.Tests" / "Calc.Tests.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework>'
        "<IsPackable>false</IsPackable></PropertyGroup>"
        f"<ItemGroup>{refs}</ItemGroup>"
        '<ItemGroup><ProjectReference Include="..\\Calc\\Calc.csproj" /></ItemGroup></Project>\n', encoding="utf-8")
    (raiz / "Calc.Tests" / "CalculadoraTests.cs").write_text(TESTES_PARCIAIS, encoding="utf-8")
    for comando in (["dotnet", "new", "sln", "-n", "Calc", "--format", "sln"],
                    ["dotnet", "sln", "Calc.sln", "add", "Calc/Calc.csproj", "Calc.Tests/Calc.Tests.csproj"],
                    ["dotnet", "restore", "Calc.sln"],
                    ["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
        r = subprocess.run(comando, cwd=raiz, **UTF8)
        if r.returncode:
            return False, f"{' '.join(comando)}: {(r.stdout + r.stderr)[-600:]}"
    h = raiz / ".harness"
    (h / "trabalhos").mkdir(parents=True)
    for script in ("validar_entrega.py", "estrutura_codigo.py", "regras_codigo.py", "arvore_trabalhos.py"):
        shutil.copy2(NUCLEO / script, h / script)
    (h / "trabalhos" / "calc.md").write_text(TRABALHO_PADRAO, encoding="utf-8")
    return True, ""


def integracao_dotnet() -> None:
    print("=== integração .NET (cascata real)")
    if not shutil.which("dotnet"):
        checar("dotnet disponível", False, "dotnet não está no PATH")
        return
    versoes = {
        "Microsoft.NET.Test.Sdk": versao_em_cache("microsoft.net.test.sdk", ["18.7.0", "17.6.0"]),
        "xunit": versao_em_cache("xunit", ["2.9.0"]),
        "xunit.runner.visualstudio": versao_em_cache("xunit.runner.visualstudio", ["2.8.2", "3.1.5"]),
        "coverlet.collector": versao_em_cache("coverlet.collector", ["6.0.2", "6.0.0"]),
    }
    if not all(versoes.values()):
        checar("pacotes de teste no cache do NuGet", False, str(versoes))
        return
    raiz = Path(tempfile.mkdtemp(prefix="validar-entrega-"))
    try:
        ok, erro = montar_solucao(raiz, versoes)
        checar("solução sintética restaurada só do cache", ok, erro)
        if not ok:
            return
        script = raiz / ".harness" / "validar_entrega.py"

        def validar(*args: str):
            r = subprocess.run([sys.executable, str(script), "--trabalho", "calc", "--unidade", "Calculadora", *args],
                               cwd=raiz, **UTF8)
            return r.returncode, r.stdout + r.stderr

        calc = raiz / "Calc" / "Calculadora.cs"
        testes = raiz / "Calc.Tests" / "CalculadoraTests.cs"

        # 1) build quebrado: dois erros, os dois de uma vez, com trecho
        calc.write_text(CALCULADORA_OK.replace("return a / b;", "return a / c;")
                        .replace('return "zero";', "return 0;"), encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("build quebrado sai com 1", codigo == 1, saida[-500:])
        checar("lista os 2 erros de compilação", "build quebrado (2)" in saida, saida[:600])
        checar("cita arquivo:linha", "Calc/Calculadora.cs:11:" in saida, saida[:600])
        checar("traz o trecho com a linha marcada", ">    11 |" in saida, saida[:800])
        checar("rodada 1 de 3", "rodada 1 de 3" in saida)
        checar("console bruto não vaza", "Build FAILED" not in saida and "Microsoft (R)" not in saida)

        # 2) build ok, teste falhando, com o frame do teste
        calc.write_text(CALCULADORA_OK, encoding="utf-8")
        testes.write_text(TESTES_PARCIAIS.replace("Equal(5,", "Equal(6,"), encoding="utf-8")
        codigo, saida = validar()
        checar("teste falhando sai com 2", codigo == 2, saida[-500:])
        checar("nomeia o teste reprovado", "Calc.Tests.CalculadoraTests.Soma" in saida, saida[:600])
        checar("aponta a linha do teste", "Calc.Tests/CalculadoraTests.cs:6:" in saida, saida[:800])
        checar("rodada 2 de 3", "rodada 2 de 3" in saida)
        checar("o vermelho veio da etapa dos testes da lista", "primeiro os testes da lista passam" in saida, saida[-400:])

        # 3) testes ok, cobertura abaixo da meta, só do arquivo autorizado de produção
        testes.write_text(TESTES_PARCIAIS, encoding="utf-8")
        codigo, saida = validar()
        checar("cobertura abaixo sai com 3", codigo == 3, saida[-500:])
        checar("mede o arquivo autorizado", "Calc/Calculadora.cs: linhas" in saida and "ABAIXO" in saida, saida[-600:])
        checar("lista as linhas sem teste", "linhas sem teste:" in saida)
        checar("não mede o arquivo de teste", "CalculadoraTests.cs: linhas" not in saida)

        # 4) teto de rodadas: a 4ª recusa sem rodar nada
        codigo, saida = validar()
        checar("4ª rodada bate no teto (4)", codigo == 4 and "TETO DE RODADAS" in saida, saida[-400:])

        # 5) estrutura: três violações de uma vez, sem rodar teste
        trabalho = raiz / ".harness" / "trabalhos" / "calc.md"
        trabalho.write_text(TRABALHO_ESTRUTURA, encoding="utf-8")
        calc.write_text(CALCULADORA_OK.rstrip().rstrip("}") +
                        "    public int Montar(int a, int b, int c, int d, int e, int f) => a + b + c + d + e + f;\n}\n",
                        encoding="utf-8")
        legado = raiz / "Calc" / "Legado.cs"
        legado.write_text(LEGADO.rstrip().rstrip("}") + "    public int Novo() => -1;\n}\n", encoding="utf-8")
        (raiz / "Calc" / "Util.cs").write_text("namespace Calc;\n\npublic class Ajudante\n{\n    public int Um() => 1;\n}\n",
                                               encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("estrutura fora do padrão sai com 6", codigo == 6, saida[-700:])
        checar("método novo com parâmetros demais", "Calculadora.Montar com 6 parâmetros" in saida, saida[:900])
        checar("legado tocado sai no padrão (reforma)", "arquivo tocado com" in saida and "reforma: 2 arquivo(s)" in saida,
               saida[:900])
        checar("arquivo novo com nome diferente do tipo", "Util.cs não tem tipo com o mesmo nome" in saida, saida[:900])
        checar("testes não rodam com estrutura quebrada", "teste(s)" not in saida)

        # 5b) reforma adiada por decisão humana: o legado volta ao "não piora"
        trabalho.write_text(TRABALHO_ESTRUTURA + "\n## Exceções estruturais\n"
                            "- `Calc/Legado.cs` — reforma-adiada — fora do escopo — decisão: Walter 2026-10-14\n",
                            encoding="utf-8")
        codigo, saida = validar()
        checar("reforma adiada: legado só não pode crescer", "arquivo acima do limite cresceu" in saida
               and "não piora, por decisão humana: Calc/Legado.cs" in saida, saida[:900])

        # 6) legado intocado não é cobrado; código ok: tudo verde
        trabalho.write_text(TRABALHO_PADRAO, encoding="utf-8")
        calc.write_text(CALCULADORA_OK, encoding="utf-8")
        legado.write_text(LEGADO, encoding="utf-8")
        (raiz / "Calc" / "Util.cs").unlink()
        testes.write_text(TESTES_COMPLETOS, encoding="utf-8")
        codigo, saida = validar()
        checar("tudo verde sai com 0", codigo == 0, saida[-600:])
        checar("estrutura ok reportada", "estrutura ok" in saida)
        checar("testes da lista rodaram antes da bateria completa",
               "testes direcionados (1 projeto(s), 1 classe(s)): 6, todos passando" in saida, saida[-700:])
        checar("cobertura ok reportada", "Calc/Calculadora.cs: linhas 100%" in saida and "tudo verde" in saida, saida[-600:])

        # 7) consumidor .NET com a régua ligada: gerado do EF (D15/D26), [ExcludeFromCodeCoverage] (D35),
        #    papel configurado (D5) e arquivo de teste da lista que não compila, com binário antigo (D11)
        corpo_longo = "".join(f"        a += {i};\n" for i in range(50))
        migr = raiz / "Calc" / "Migrations"
        migr.mkdir()
        (migr / "CalcContextModelSnapshot.cs").write_text(
            "namespace Calc.Migrations;\n\npublic partial class CalcContextModelSnapshot\n{\n"
            "    public int Modelo(int a)\n    {\n" + corpo_longo + "        return a;\n    }\n}\n", encoding="utf-8")
        extra = raiz / "Calc.Extra.Tests"
        extra.mkdir()
        (extra / "Calc.Extra.Tests.csproj").write_text(
            (raiz / "Calc.Tests" / "Calc.Tests.csproj").read_text(encoding="utf-8"), encoding="utf-8")
        teste_extra = extra / "ExtraTests.cs"
        teste_extra.write_text("namespace Calc.Extra.Tests;\n\npublic class ExtraTests\n{\n    [Xunit.Fact]\n"
                               "    public void Soma() => Xunit.Assert.Equal(5, new Calc.Calculadora().Somar(2, 3));\n}\n",
                               encoding="utf-8")
        for comando in (["git", "add", "-A"], ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "d"],
                        ["dotnet", "build", "Calc.Extra.Tests/Calc.Extra.Tests.csproj", "-nologo", "-v", "q"]):
            r = subprocess.run(comando, cwd=raiz, **UTF8)
            checar(f"preparo: {' '.join(comando[:2])}", r.returncode == 0, (r.stdout + r.stderr)[-400:])
        (migr / "CalcContextModelSnapshot.cs").write_text(
            "namespace Calc.Migrations;\n\npublic partial class CalcContextModelSnapshot\n{\n"
            "    public int Modelo(int a)\n    {\n" + corpo_longo * 7 + "        return a;\n    }\n}\n", encoding="utf-8")
        (migr / "20261016120000_Inicial.cs").write_text(
            "// <auto-generated />\nnamespace Calc.Migrations;\n\npublic partial class Inicial\n{\n"
            "    public int Up(int a, int b, int c, int d, int e, int f)\n    {\n" + corpo_longo + "        return a;\n    }\n}\n",
            encoding="utf-8")
        (migr / "20261016120000_Inicial.Designer.cs").write_text(
            "namespace Calc.Migrations;\n\npublic partial class Inicial\n{\n"
            "    public int Alvo(int a)\n    {\n" + corpo_longo + "        return a;\n    }\n}\n", encoding="utf-8")
        (raiz / "Calc" / "ClienteProxy.cs").write_text(
            "//------------------------------------------------------------------------------\n"
            "// <auto-generated>\n//     Gerado por ferramenta.\n// </auto-generated>\n"
            "//------------------------------------------------------------------------------\n"
            "namespace Calc;\n\npublic class Proxy\n{\n    public int Um(int a)\n    {\n" + corpo_longo
            + "        return a;\n    }\n    public int Dois() => 2;\n}\n", encoding="utf-8")
        (raiz / "Calc" / "Registro.cs").write_text(
            "using System.Diagnostics.CodeAnalysis;\n\nnamespace Calc;\n\n[ExcludeFromCodeCoverage]\n"
            "public class Registro\n{\n    public int Montar(int a) => a + 1;\n}\n", encoding="utf-8")
        (raiz / "Calc" / "ObterPedidoQuery.cs").write_text(
            "namespace Calc;\n\npublic class ObterPedidoQuery\n{\n    public int PorId(int id) => id;\n\n"
            "    public int Contar() => 0;\n}\n", encoding="utf-8")
        (raiz / "Calc.Tests" / "ObterPedidoQueryTests.cs").write_text(
            "namespace Calc.Tests;\n\npublic class ObterPedidoQueryTests\n{\n    [Xunit.Fact]\n"
            "    public void PorId() => Xunit.Assert.Equal(7, new Calc.ObterPedidoQuery().PorId(7));\n\n    [Xunit.Fact]\n"
            "    public void Contar() => Xunit.Assert.Equal(0, new Calc.ObterPedidoQuery().Contar());\n}\n",
            encoding="utf-8")
        teste_extra.write_text("namespace Calc.Extra.Tests;\n\npublic class ExtraTests\n{\n    [Xunit.Fact]\n"
                               "    public void Soma() => Xunit.Assert.Equal(5, new Calc.Calculadora().NaoExiste());\n}\n",
                               encoding="utf-8")
        trabalho.write_text(TRABALHO_PADRAO + "".join(f"- `{c}`\n" for c in (
            "Calc/Migrations/CalcContextModelSnapshot.cs", "Calc/Migrations/20261016120000_Inicial.cs",
            "Calc/Migrations/20261016120000_Inicial.Designer.cs", "Calc/ClienteProxy.cs", "Calc/Registro.cs",
            "Calc/ObterPedidoQuery.cs", "Calc.Tests/ObterPedidoQueryTests.cs", "Calc.Extra.Tests/ExtraTests.cs")),
            encoding="utf-8")
        (raiz / ".harness" / "validacao.json").write_text(json.dumps(
            {"estrutura": {"papeis": [{"papel": "multiplo", "sufixos": ["Query"]}]}}), encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("D11: teste da lista que não compila reprova o build, mesmo com binário antigo",
               codigo == 1 and "Calc.Extra.Tests/ExtraTests.cs:6:" in saida and "CS1061" in saida, saida[-700:])
        teste_extra.write_text("namespace Calc.Extra.Tests;\n\npublic class ExtraTests\n{\n    [Xunit.Fact]\n"
                               "    public void Soma() => Xunit.Assert.Equal(5, new Calc.Calculadora().Somar(2, 3));\n}\n",
                               encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("D15/D26: migration, Designer, snapshot que cresce e proxy gerado passam pela régua ligada",
               codigo == 0 and "estrutura ok" in saida, saida[-900:])
        checar("D15/D26: gerado anunciado e fora da cobertura",
               "gerado (fora da estrutura, do DRY e da cobertura): 4" in saida
               and "Migrations/20261016120000_Inicial.cs: linhas" not in saida
               and "ClienteProxy.cs: SEM DADOS" not in saida, saida[-900:])
        checar("D35: [ExcludeFromCodeCoverage] aparece como excluído por atributo e não reprova",
               "Calc/Registro.cs: excluído por atributo" in saida, saida[-900:])
        checar("D5: *Query configurada como multiplo não é acusada como dado",
               "é dado" not in saida and "Calc/ObterPedidoQuery.cs: linhas 100%" in saida, saida[-900:])
        (raiz / "Calc" / "Registro.cs").write_text(
            "namespace Calc;\n\npublic class Registro\n{\n    public int Montar(int a) => a + 1;\n}\n", encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("escrito à mão sem atributo e sem teste continua reprovando", codigo == 3
               and ("Calc/Registro.cs: SEM DADOS" in saida or "Calc/Registro.cs: linhas 0%" in saida), saida[-600:])

        # 8) estilo: com .editorconfig do time, o arquivo tocado passa pelo dotnet format (só ele)
        trabalho.write_text(TRABALHO_PADRAO, encoding="utf-8")
        (raiz / ".harness" / "validacao.json").unlink()
        (raiz / ".editorconfig").write_text("root = true\n\n[*.cs]\nindent_style = space\nindent_size = 4\n", encoding="utf-8")
        for comando in (["git", "add", "-A"], ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "passo 7"]):
            subprocess.run(comando, cwd=raiz, **UTF8)
        calc.write_text(CALCULADORA_OK.replace("    public int Somar", "  public int Somar"), encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("estilo: arquivo tocado fora do .editorconfig sai 6 pelo dotnet format, com linha",
               codigo == 6 and "estilo fora da configuração do time" in saida and "WHITESPACE" in saida
               and "Calc/Calculadora.cs:5" in saida, saida[-800:])
        calc.write_text(CALCULADORA_OK.replace("=> a + b;", "=> b + a;"), encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("estilo: arquivo no padrão do time segue a cascata",
               codigo in (0, 3) and "conferido(s) com dotnet format" in saida, saida[-600:])

        # 9) AOT: com o analisador ligado no projeto, aviso IL do arquivo tocado reprova o build; o do intocado não
        (raiz / "Calc" / "Calc.csproj").write_text(
            '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework>'
            "<Nullable>enable</Nullable><IsAotCompatible>true</IsAotCompatible></PropertyGroup></Project>\n", encoding="utf-8")
        (raiz / "Calc" / "Exportar.cs").write_text(
            "namespace Calc;\n\npublic static class Exportar\n{\n"
            "    public static string Json(object valor) => System.Text.Json.JsonSerializer.Serialize(valor);\n}\n",
            encoding="utf-8")
        for comando in (["git", "add", "-A"], ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "passo 8"]):
            subprocess.run(comando, cwd=raiz, **UTF8)
        calc.write_text(CALCULADORA_OK.replace(
            "=> a + b;\n", "=> b + a;\n\n    public string Texto(object valor) => System.Text.Json.JsonSerializer.Serialize(valor);\n"),
            encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("AOT: aviso IL do arquivo tocado reprova o build, com linha e o exemplo api-aot",
               codigo == 1 and "IL2026 (AOT/trimming)" in saida and "IL3050 (AOT/trimming)" in saida
               and "Calc/Calculadora.cs:7" in saida and "harness_exemplo api-aot" in saida, saida[-900:])
        checar("AOT: aviso do arquivo intocado não é cobrado", "Exportar.cs" not in saida, saida[-900:])
        calc.write_text(CALCULADORA_OK.replace("=> a + b;", "=> b + a;"), encoding="utf-8")
        codigo, saida = validar("--nova-unidade")
        checar("AOT: sem aviso no tocado, a cascata segue", codigo in (0, 3) and "IL2026" not in saida, saida[-600:])
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


def leitores() -> None:
    print("\n=== leitores (Jest, tsc, classificação de arquivo)")
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    tmp = Path(tempfile.mkdtemp(prefix="validar-leitores-"))
    try:
        fonte = tmp / "src" / "app"
        fonte.mkdir(parents=True)
        spec_ts = fonte / "pedido.service.spec.ts"
        spec_ts.write_text("\n".join(f"linha {n}" for n in range(1, 30)) + "\n", encoding="utf-8")
        relatorio = tmp / "jest.json"
        relatorio.write_text(json.dumps({"numTotalTests": 3, "testResults": [{"name": str(spec_ts), "status": "failed",
            "assertionResults": [
                {"status": "passed", "fullName": "PedidoService soma"},
                {"status": "failed", "fullName": "PedidoService calcula desconto",
                 "failureMessages": ["\x1b[31mError: expect(received).toBe(expected)\x1b[39m\n\nExpected: 90\nReceived: 100\n"
                                     f"    at Object.<anonymous> ({tmp}/node_modules/jest/x.js:1:1)\n"
                                     f"    at Object.<anonymous> ({spec_ts}:12:5)"]}]}]}), encoding="utf-8")
        falhas_js, total = v.falhas_jest(relatorio, tmp)
        checar("jest: só o teste reprovado", len(falhas_js) == 1 and total == 3)
        checar("jest: mensagem sem ANSI", falhas_js and "\x1b" not in falhas_js[0]["titulo"])
        checar("jest: pula node_modules e acha a linha do spec",
               falhas_js and falhas_js[0].get("linha") == 12 and falhas_js[0]["arquivo"] == spec_ts.resolve())

        erros = v.erros_de_build(
            "src/app/pedido.service.ts(14,7): error TS2322: Type 'string' is not assignable to type 'number'.\n"
            "src/app/pedido.service.ts:20:3 - error TS2304: Cannot find name 'x'.\n", tmp)
        checar("tsc: os dois formatos de erro", len(erros) == 2 and erros[0]["linha"] == 14 and erros[1]["linha"] == 20)
        duplicado = "C:\\r\\A.cs(3,5): error CS1002: ; expected [C:\\r\\A.csproj]\n" * 2
        checar("msbuild: erro repetido conta uma vez", len(v.erros_de_build(duplicado, tmp)) == 1)
        aviso = ("/r/App/Program.cs(3,19): warning IL2026: Using member 'X' which has 'RequiresUnreferencedCodeAttribute' "
                 "can break functionality when trimming application code. JSON might break. [/r/App/App.csproj]\n"
                 "C:\\r\\Lib\\A.cs(4,49): warning IL3050: Using member 'Y' can break AOT. [C:\\r\\Lib\\Lib.csproj]\n"
                 "/r/App/B.cs(2,1): warning CS8618: Non-nullable property [/r/App/App.csproj]\n")
        achados = [(m["cod"], m["lin"]) for m in v.RE_AVISO_IL.finditer(aviso)]
        checar("msbuild: aviso IL2xxx/IL3xxx lido com linha, CS fica de fora",
               achados == [("IL2026", "3"), ("IL3050", "4")], str(achados))
        checar("msbuild: aviso IL não vira erro de build pelo leitor de erro", v.erros_de_build(aviso, tmp) == [])
        aot = tmp / "aot"
        (aot / "src" / "App").mkdir(parents=True)
        (aot / "Directory.Build.props").write_text(
            "<Project><PropertyGroup><IsTrimmable>true</IsTrimmable></PropertyGroup></Project>", encoding="utf-8")
        app = aot / "src" / "App" / "App.csproj"
        app.write_text('<Project Sdk="Microsoft.NET.Sdk"/>', encoding="utf-8")
        checar("AOT: analisador ligado pelo Directory.Build.props", v.analisador_aot_ligado(app, aot))
        app.write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><IsTrimmable>false</IsTrimmable>'
                       "</PropertyGroup></Project>", encoding="utf-8")
        checar("AOT: o .csproj manda sobre o Directory.Build.props", not v.analisador_aot_ligado(app, aot))
        (aot / "Directory.Build.props").unlink()
        app.write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
                       "<PublishAot Condition=\"'$(Configuration)' == 'Release'\">true</PublishAot></PropertyGroup></Project>",
                       encoding="utf-8")
        checar("AOT: PublishAot com Condition liga", v.analisador_aot_ligado(app, aot))
        app.write_text('<Project Sdk="Microsoft.NET.Sdk"/>', encoding="utf-8")
        checar("AOT: projeto comum não liga (sem rebuild extra)", not v.analisador_aot_ligado(app, aot))

        for caminho, teste in (("Calc/Calculadora.cs", False), ("Calc.Tests/CalculadoraTests.cs", True),
                               ("src/Versao/Latest.cs", False), ("src/Promo/Contest.cs", False),
                               ("src/Pedidos/PedidoTest.cs", True),
                               ("src/app/pedido.service.ts", False), ("src/app/pedido.service.spec.ts", True),
                               ("src/Requests/RequestHandler.cs", False), ("tests/unit/helper.ts", True)):
            checar(f"classificação: {caminho} é {'teste' if teste else 'produção'}",
                   bool(v.RE_TESTE.search(caminho)) == teste)
        checar("faixas de linha compactas", v.faixas([3, 4, 5, 9, 11, 12]) == "3-5, 9, 11-12")

        spec_e = importlib.util.spec_from_file_location("estrutura_codigo", NUCLEO / "estrutura_codigo.py")
        e = importlib.util.module_from_spec(spec_e)
        spec_e.loader.exec_module(e)
        gigante = "namespace A;\npublic class G\n{\n    public int F(int x)\n    {\n" + "        x++;\n" * 60 + "        return x;\n    }\n}\n"
        checar("estrutura: legado gigante intocado não é cobrado", e.avaliar("A/G.cs", gigante, gigante, {}) == [])
        # código sem comentário: novo e tocado saem limpos; diretiva de ferramenta fica; intocado não é medido
        comentado = ("// Calcula o prazo\nnamespace A;\n/// <summary>Prazo</summary>\npublic class Prazo\n{\n"
                     "    public int Dias(int x)\n    {\n        // ReSharper disable once Unused\n        return x; /* fim */\n    }\n}\n")
        titulos_c = lambda atual, anterior, cfg={}: [x["titulo"] for x in e.avaliar("A/Prazo.cs", atual, anterior, cfg)]
        checar("comentários: arquivo novo com //, /// e /* */ reprova, diretiva ReSharper não conta",
               any("3 comentário(s) no arquivo novo (linhas 1, 3, 9)" in x for x in titulos_c(comentado, None)),
               str(titulos_c(comentado, None)))
        checar("comentários: tocado sai sem os antigos também (reforma)",
               any("comentário(s) no arquivo tocado" in x for x in titulos_c(comentado, comentado.replace("x;", "x + 0;"))))
        checar("comentários: intocado não é medido", titulos_c(comentado, comentado) == [])
        checar("comentários: reforma-adiada só não pode aumentar",
               any("comentários aumentaram: 3 → 4" in x["titulo"] for x in
                   e.avaliar("A/Prazo.cs", comentado.replace("return x;", "// mais um\n        return x;"), comentado, {},
                             reformar=False)))
        checar("comentários: validacao.json → comentarios_permitidos amplia as diretivas",
               titulos_c(comentado, None, {"comentarios_permitidos": [r"^//", r"^/\*"]}) == [])
        diags = v.diagnosticos_dotnet_format(
            "/r/Calc/A.cs(5,3): error WHITESPACE: Fix whitespace formatting. Insert '\\s\\s'. [/r/Calc/Calc.csproj]\n"
            "/r/Calc/A.cs(5,3): error WHITESPACE: Fix whitespace formatting. Insert '\\s\\s'. [/r/Calc/Calc.csproj]\n"
            "/r/Calc/A.cs(7,9): warning IDE0007: use 'var' instead of explicit type [/r/Calc/Calc.csproj]\n", tmp)
        checar("estilo: leitor do dotnet format (dedup, código e linha)",
               [(d["linha"], d["titulo"].split(":")[0]) for d in diags] == [(5, "WHITESPACE"), (7, "IDE0007")], str(diags))
        saida_xunit = "".join(
            f"/r/Calc.Tests/T{i % 4}.cs({10 + i},9): warning xUnit1051: Calls to methods which accept CancellationToken should use "
            f"TestContext.Current.CancellationToken [/r/Calc.Tests/Calc.Tests.csproj]\n" for i in range(45))
        diags = v.diagnosticos_dotnet_format(saida_xunit + "/r/Calc/A.cs(7,9): warning IDE0007: use 'var' [/r/Calc/Calc.csproj]\n", tmp)
        manuais = [d for d in diags if d["manual"]]
        checar("estilo: xUnit1051 é de correção manual; IDE e WHITESPACE o formatador corrige",
               len(manuais) == 45 and [d["codigo"] for d in diags if not d["manual"]] == ["IDE0007"], str(diags[:2]))
        relatorio = "\n".join(v.relatorio_manuais(manuais, tmp))
        checar("estilo manual: lista as 45 ocorrências de uma vez, sem corte, e diz que é à mão",
               relatorio.count("T0.cs:") + relatorio.count("T1.cs:") + relatorio.count("T2.cs:") + relatorio.count("T3.cs:") == 45
               and "… e mais" not in relatorio and "MANUAL" in relatorio and "### xUnit1051 (45)" in relatorio, relatorio[:300])
        diags = v.diagnosticos_eslint('[{"filePath": "/r/src/a.ts", "messages": [{"line": 3, "ruleId": "no-unused-vars", '
                                      '"message": "x is unused", "severity": 2}]}]', tmp)
        checar("estilo: leitor do eslint em JSON", [(d["linha"], d["titulo"]) for d in diags] ==
               [(3, "no-unused-vars: x is unused")], str(diags))
        diags = v.diagnosticos_prettier("Checking formatting...\n[warn] src/a.ts\n[warn] Code style issues found in the "
                                        "above file. Run Prettier with --write to fix.\n", tmp)
        checar("estilo: leitor do prettier ignora o resumo", len(diags) == 1 and diags[0]["arquivo"].name == "a.ts", str(diags))
        checar("comentários: TypeScript também", any("comentário(s)" in v["titulo"] for v in e.avaliar(
            "src/app/prazo.service.ts", "export class PrazoService {\n  dias(x: number): number {\n    // soma\n    return x;\n  }\n}\n",
            None, {})))
        # D15/D26: gerado se reconhece pelo caminho (configurável) ou pelo cabeçalho <auto-generated
        for caminho, texto, esperado in (
                ("Data/Migrations/20261016_Inicial.cs", "", True), ("src/Api/Pedido.Designer.cs", "", True),
                ("Data/AppDbContextModelSnapshot.cs", "", True), ("src/Proxy.cs", "// <auto-generated />\nnamespace A;", True),
                ("src/Proxy.cs", "\n".join(["// x"] * 30) + "\n// <auto-generated>", False),
                ("src/Migrator.cs", "", False), ("src/MigrationsHelper.cs", "", False)):
            checar(f"gerado: {caminho} {'é' if esperado else 'não é'} gerado", e.gerado(caminho, texto) == esperado)
        checar("gerado: lista de padrões de validacao.json substitui a padrão",
               e.gerado("src/Gen/Cliente.cs", "", ["**/Gen/**"]) and not e.gerado("Data/Migrations/X.cs", "", ["**/Gen/**"]))
        # D5: papel configurado vence o sufixo padrão em todo o medidor
        query = "namespace A;\npublic class ObterPedidoQuery\n{\n    public int PorId(int id) => id;\n    public int Contar() => 0;\n}\n"
        acusa = lambda cfg: any("é dado" in v["titulo"] for v in e.avaliar("A/ObterPedidoQuery.cs", query, None, cfg))
        checar("papel: sem configuração, *Query é dado", acusa({}))
        checar("papel: Query em multiplo (lista) vence o padrão", not acusa({"papeis": [{"papel": "multiplo", "sufixos": ["Query"]}]}))
        checar("papel: Query em multiplo (mapa papel → sufixos) vence o padrão", not acusa({"papeis": {"multiplo": ["Query"]}}))
        checar("papel: configurar um sufixo não apaga os outros papéis padrão",
               e.papel_de("PedidoHandler", e.papeis_efetivos({"papeis": {"multiplo": ["Query"]}}))["papel"] == "tratador")
        # D35: [ExcludeFromCodeCoverage] no próprio arquivo ou no `partial class Program` do top-level
        checar("exclusão: atributo no tipo", e.excluido_da_cobertura(
            "using System.Diagnostics.CodeAnalysis;\n[ExcludeFromCodeCoverage]\npublic class Registro { public int X() => 1; }\n"))
        checar("exclusão: nome completo do atributo", e.excluido_da_cobertura(
            "[System.Diagnostics.CodeAnalysis.ExcludeFromCodeCoverageAttribute]\npublic class R { }\n"))
        checar("exclusão: atributo só num método não exclui o arquivo", not e.excluido_da_cobertura(
            "public class R\n{\n    [ExcludeFromCodeCoverage]\n    public int X() => 1;\n    public int Y() => 2;\n}\n"))
        checar("exclusão: top-level com `partial class Program` marcada no mesmo arquivo", e.excluido_da_cobertura(
            "var app = 1;\nSystem.Console.WriteLine(app);\n\n[ExcludeFromCodeCoverage]\npublic partial class Program;\n"))
        api = tmp / "Api"
        api.mkdir()
        (api / "Api.csproj").write_text("<Project Sdk=\"Microsoft.NET.Sdk.Web\" />\n", encoding="utf-8")
        (api / "Program.cs").write_text("var app = 1;\nSystem.Console.WriteLine(app);\n", encoding="utf-8")
        checar("exclusão: top-level sem marca em lugar nenhum segue medido",
               not v.excluido_por_atributo(api / "Program.cs", tmp))
        (api / "ProgramParcial.cs").write_text("using System.Diagnostics.CodeAnalysis;\n[ExcludeFromCodeCoverage]\n"
                                               "public partial class Program { }\n", encoding="utf-8")
        checar("exclusão: top-level com `partial class Program` marcada em outro arquivo do projeto",
               v.excluido_por_atributo(api / "Program.cs", tmp))
        checar("exclusão: comentário citando o atributo não exclui", not e.excluido_da_cobertura(
            "// [ExcludeFromCodeCoverage] fica para depois\npublic class R { public int X() => 1; }\n"))
        piorado = gigante.replace("        return x;", "        x++;\n        return x;")
        checar("estrutura: método gigante tocado é reformado (régua inteira)",
               any("método G.F com 65 linhas (limite 40)" in x["titulo"] for x in e.avaliar("A/G.cs", piorado, gigante, {})))
        checar("estrutura: com reforma adiada, método gigante que piora é cobrado",
               any("piorou" in x["titulo"] for x in e.avaliar("A/G.cs", piorado, gigante, {}, reformar=False)))
        checar("estrutura: \"legado\": \"nao_piorar\" no validacao.json vale para o repo",
               any("piorou" in x["titulo"] for x in e.avaliar("A/G.cs", piorado, gigante, {"legado": "nao_piorar"})))
        checar("estrutura: BOM sozinho não é toque", e.avaliar("A/G.cs", gigante, "\ufeff" + gigante, {}) == [])
        checar("estrutura: limite configurável", e.avaliar("A/G.cs", gigante, None, {"metodo_linhas": 100}) == [])

        def titulos(caminho, codigo, anterior=None):
            return " | ".join(x["titulo"] for x in e.avaliar(caminho, codigo, anterior, {}))

        ns_app = "namespace Loja.Svc.Application.Pedidos;\n"
        # dado (command/query/DTO): sem comportamento e imutável
        t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommand.cs",
                    ns_app + "public class CriarPedidoCommand { public decimal Valor { get; set; } public bool Valido() => Valor > 0; }")
        checar("fusão: command com método é recusado", "é dado (command/query/DTO)" in t, t)
        checar("fusão: command com set público é recusado", "deve ser imutável" in t, t)
        t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommand.cs",
                    ns_app + "public record CriarPedidoCommand { public decimal Valor { get; init; } }")
        checar("fusão: command imutável sem comportamento passa", t == "", t)
        # handler: 1 público; privados alcançáveis, inclusive como method group
        handler_ok = (ns_app + "public class CriarPedidoCommandHandler {\n"
                      "  public int Handle(int[] v) => v.Select(Dobrar).Sum() + Base();\n"
                      "  private int Dobrar(int x) => x * 2;\n  private int Base() => 1;\n}")
        t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommandHandler.cs", handler_ok)
        checar("fusão: handler com 1 público e privados usados passa", t == "", t)
        t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommandHandler.cs",
                    handler_ok.replace("private int Base() => 1;", "private int Base() => 1;\n  public int Outro() => 2;"))
        checar("fusão: handler com 2 públicos é recusado", "2 métodos públicos (papel tratador: máximo 1)" in t, t)
        t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommandHandler.cs",
                    handler_ok.replace("private int Base() => 1;", "private int Base() => 1;\n  private int Solto() => 3;"))
        checar("fusão: privado que nenhum ponto de entrada usa é recusado", "privado CriarPedidoCommandHandler.Solto" in t, t)
        # privado chamado em inicializador de propriedade/campo, em propriedade com corpo e em acessor é usado
        usos = ("public class Exemplo\n{\n    public int Valor { get; set; } = Padrao();\n    private int _outro = OutroPadrao();\n"
                "    public int Calculado => Derivado();\n    public int Lazy { get { return Acessor(); } }\n"
                "    public int Somar() => Valor + _outro;\n    private static int Padrao() => 1;\n"
                "    private static int OutroPadrao() => 2;\n    private static int Derivado() => Encadeado();\n"
                "    private static int Encadeado() => 3;\n    private static int Acessor() => 4;\n"
                "    private static int Morto() => 5;\n}\n")
        t = titulos("src/Loja.Svc.Application/Pedidos/Exemplo.cs", ns_app + usos)
        checar("privado usado em inicializador de propriedade, de campo, em propriedade com corpo e em acessor não é acusado",
               not any(f"Exemplo.{n} " in t for n in ("Padrao", "OutroPadrao", "Derivado", "Encadeado", "Acessor")), t)
        checar("privado sem nenhuma chamada continua acusado", "privado Exemplo.Morto" in t, t)
        # repository: vários públicos da mesma responsabilidade
        t = titulos("src/Loja.Svc.Data/Pedidos/PedidoRepository.cs",
                    "namespace Loja.Svc.Data.Pedidos;\npublic class PedidoRepository {\n" +
                    "".join(f"  public int M{i}() => {i};\n" for i in range(5)) + "}")
        checar("fusão: repository com 5 públicos passa", t == "", t)
        # controller fino
        corpo_gordo = "".join("    if (id == %d) return %d;\n" % (i, i) for i in range(6))
        t = titulos("src/Loja.Svc.Api/Pedidos/PedidosController.cs",
                    "namespace Loja.Svc.Api.Pedidos;\npublic class PedidosController {\n"
                    "  public int Obter(int id)\n  {\n" + corpo_gordo + "    return 0;\n  }\n}")
        checar("fusão: ação de controller com regra é recusada", "controller só despacha" in t, t)
        atributos = "".join(f"  [ProducesResponseType(\n    StatusCodes.Status{c})]\n" for c in (200, 400, 401, 403, 404, 500))
        t = titulos("src/Loja.Svc.Api/Pedidos/PedidosController.cs",
                    "namespace Loja.Svc.Api.Pedidos;\npublic class PedidosController {\n  [HttpGet(\"{id}\")]\n  [Route(\"x\")]\n"
                    + atributos + "  public async Task<IActionResult> Obter(int id)\n  {\n    var r = await mediator.Send(new ObterQuery(id));\n"
                    "    return Ok(r);\n  }\n}")
        checar("controller: 6 atributos de ação de 3 linhas não estouram o limite (conta só assinatura e corpo)",
               "controller só despacha" not in t and "linhas (limite" not in t, t)
        corpo_15 = "".join("    if (id == %d) return %d;\n" % (i, i) for i in range(14))
        t = titulos("src/Loja.Svc.Api/Pedidos/PedidosController.cs",
                    "namespace Loja.Svc.Api.Pedidos;\npublic class PedidosController {\n  [HttpGet]\n  public int Obter(int id)\n  {\n"
                    + corpo_15 + "    return 0;\n  }\n}")
        checar("controller: o corpo grande continua estourando o limite", "controller só despacha" in t, t)
        # camadas: dentro da solução, para dentro; lib compartilhada e Facade não contam
        t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommandHandler.cs",
                    "using Loja.Svc.Data.Repositorios;\n" + handler_ok)
        checar("fusão: aplicação usando infraestrutura é recusada", "camada aplicacao não pode depender de infraestrutura" in t, t)
        t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommandHandler.cs",
                    "using Loja.Svc.Facade.SignatureManager;\nusing Cadastro.Lib.Framework.Infra.Enums;\n" + handler_ok)
        checar("fusão: Facade e lib compartilhada não são violação de camada", t == "", t)
        t = titulos("src/Loja.Svc.Api/Program.cs",
                    "using Loja.Svc.Data.Repositorios;\nnamespace Loja.Svc.Api;\npublic class Program { public static void Main() { } }")
        checar("fusão: composition root pode ligar infraestrutura", "camada" not in t, t)
        # um tipo por arquivo, só para arquivo novo
        dois = ns_app + "public record ACommand;\npublic class ACommandHandler { public int Handle() => 1; }"
        checar("fusão: dois tipos em arquivo novo é recusado",
               "um por arquivo" in titulos("src/Loja.Svc.Application/Pedidos/ACommand.cs", dois))
        checar("fusão: legado com dois tipos intocado não é cobrado",
               titulos("src/Loja.Svc.Application/Pedidos/ACommand.cs", dois, dois) == "")
        # legado: não piora
        legado = (ns_app + "public class VelhoHandler {\n" + "".join(f"  public int M{i}() => {i};\n" for i in range(3)) + "}")
        checar("fusão: legado com 3 públicos intocado não é cobrado",
               titulos("src/Loja.Svc.Application/Pedidos/VelhoHandler.cs", legado, legado) == "")
        piorado = legado[:-1] + "  public int M9() => 9;\n}"
        checar("fusão: legado que ganha mais um público é cobrado",
               "4 métodos públicos" in titulos("src/Loja.Svc.Application/Pedidos/VelhoHandler.cs", piorado, legado))
        retocado = legado.replace("M0() => 0", "M0() => 10")
        checar("reforma: legado tocado sem crescer é cobrado pela régua inteira",
               "3 métodos públicos" in titulos("src/Loja.Svc.Application/Pedidos/VelhoHandler.cs", retocado, legado))
        checar("reforma adiada: tocado sem crescer passa",
               e.avaliar("src/Loja.Svc.Application/Pedidos/VelhoHandler.cs", retocado, legado, {}, reformar=False) == [])
        checar("reforma: dois tipos em arquivo tocado é recusado",
               "um por arquivo" in titulos("src/Loja.Svc.Application/Pedidos/ACommand.cs", dois.replace("=> 1", "=> 2"), dois))
        fora = "namespace Loja.Svc.Application.Outra;\npublic record ACommand(int Id);\n"
        checar("reforma: namespace de arquivo existente não é cobrado (é contrato)",
               titulos("src/Loja.Svc.Application/Pedidos/ACommand.cs", fora.replace("int Id", "long Id"), fora) == "")
        estrutura_solid(e, titulos)

        spec_a = importlib.util.spec_from_file_location("arquitetura", NUCLEO / "arquitetura.py")
        a = importlib.util.module_from_spec(spec_a)
        spec_a.loader.exec_module(a)
        membros = [{"id": "Cadastro.Lib.X.JobController.Get", "arquivo": "library/Framework/X/JobController.cs", "tam": 800},
                   {"id": "Gestor.Api.ArquivoController.Get", "arquivo": "source/Gestor.Api/ArquivoController.cs", "tam": 800}]
        escolhido, _ = a.escolher_exemplar(membros, {}, {}, {}, "endpoint")
        checar("receita prefere exemplar do próprio serviço à biblioteca", escolhido["id"].startswith("Gestor."))
        plataforma_dos_projetos(a, tmp / "plataforma")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def plataforma_dos_projetos(a, raiz: Path) -> None:
    for tfm, csharp in (("net11.0", "15"), ("net10.0", "14"), ("net9.0", "13"), ("net8.0-windows", "12"),
                        ("net6.0", "10"), ("netcoreapp3.1", "8"), ("netstandard2.1", "8"), ("netstandard2.0", "7.3"),
                        ("net48", "7.3"), ("netcoreapp2.2", "7.3")):
        checar(f"plataforma: {tfm} compila C# {csharp} por padrão", a.csharp_padrao(tfm) == csharp, a.csharp_padrao(tfm))
    condicional = ('<Project><PropertyGroup><TargetFrameworks Condition="\'$(Os)\' == \'win\'">net8.0;net48'
                   '</TargetFrameworks></PropertyGroup></Project>')
    info = a.plataforma_do_projeto(condicional, "")
    checar("plataforma: TargetFrameworks com Condition é lido e o C# é o do menor TFM",
           info["tfms"] == ["net8.0", "net48"] and info["csharp"] == "7.3", str(info))
    (raiz / "src" / "Loja.Api").mkdir(parents=True)
    (raiz / "src" / "Loja.Dominio").mkdir(parents=True)
    (raiz / "Directory.Build.props").write_text(
        "<Project><PropertyGroup><TargetFramework>net9.0</TargetFramework><LangVersion>latest</LangVersion>"
        "<VersaoEf>10.0.1</VersaoEf></PropertyGroup></Project>", encoding="utf-8")
    (raiz / "Directory.Packages.props").write_text(
        '<Project><ItemGroup><PackageVersion Include="Microsoft.EntityFrameworkCore" Version="$(VersaoEf)" />'
        '<PackageVersion Include="MassTransit" Version="8.3.6" /><PackageVersion Include="MediatR" Version="13.1.0" />'
        '</ItemGroup></Project>', encoding="utf-8")
    (raiz / "src" / "Loja.Api" / "Loja.Api.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk.Web"><ItemGroup><PackageReference Include="Microsoft.EntityFrameworkCore" />'
        '<PackageReference Include="MassTransit" /></ItemGroup></Project>', encoding="utf-8")
    (raiz / "src" / "Loja.Dominio" / "Loja.Dominio.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework>'
        '<LangVersion>13</LangVersion></PropertyGroup><ItemGroup><PackageReference Include="MediatR" /></ItemGroup></Project>',
        encoding="utf-8")
    projs = a.scan_projetos(raiz)[0]
    por_nome = {p["nome"]: p for p in projs}
    api = por_nome["Loja.Api"]["plataforma"]
    checar("plataforma: TFM e LangVersion herdados do Directory.Build.props",
           api["tfms"] == ["net9.0"] and api["langversion"] == "latest" and api["csharp"] == "13", str(api))
    checar("plataforma: versão central com $(Propriedade) resolvida",
           por_nome["Loja.Api"]["versoes"].get("Microsoft.EntityFrameworkCore") == "10.0.1", str(por_nome["Loja.Api"]["versoes"]))
    dominio = por_nome["Loja.Dominio"]["plataforma"]
    checar("plataforma: o .csproj manda sobre o Directory.Build.props",
           dominio["tfms"] == ["net8.0"] and dominio["csharp"] == "13" and dominio["csharp_origem"] == "LangVersion", str(dominio))
    linhas = "\n".join(a.plataforma(projs))
    checar("plataforma: LangVersion latest sai numa linha só, com o aviso da Microsoft",
           linhas.count("`LangVersion` = `latest`") == 1 and "muda de máquina para máquina" in linhas, linhas)
    checar("plataforma: LangVersion acima do C# do TFM é apontado", "acima do C# do TFM em `Loja.Dominio` (13)" in linhas, linhas)
    checar("plataforma: versões dos pacotes que decidem o recurso", "pacotes: EF Core 10.0.1 · MassTransit 8.3.6" in linhas, linhas)
    checar("plataforma: versão maior com licença nova é avisada, a anterior não",
           "licença: MediatR 13+ é RPL-1.5 ou comercial" in linhas and "MassTransit 9+" not in linhas, linhas)
    checar("plataforma: sem projeto, nenhuma linha", a.plataforma([]) == [])
    plataforma_aot(a, raiz)


def plataforma_aot(a, raiz: Path) -> None:
    herdado = "<Project><PropertyGroup><IsAotCompatible>true</IsAotCompatible></PropertyGroup></Project>"
    checar("plataforma: AOT herdado do Directory.Build.props",
           a.plataforma_do_projeto("<Project/>", herdado)["aot"] == ["IsAotCompatible"])
    api = raiz / "src" / "Loja.Api" / "Loja.Api.csproj"
    api.write_text(api.read_text(encoding="utf-8").replace(
        "<ItemGroup>", "<PropertyGroup><PublishAot>true</PublishAot><InvariantGlobalization>true</InvariantGlobalization>"
        "</PropertyGroup><ItemGroup>", 1).replace(
        '<PackageReference Include="MassTransit" />', '<PackageReference Include="MassTransit" />'
        '<PackageReference Include="OpenTelemetry.Extensions.Hosting" Version="1.12.0" />'
        '<PackageReference Include="Microsoft.Extensions.Caching.StackExchangeRedis" Version="10.0.1" />'
        '<ProjectReference Include="..\\Loja.Dominio\\Loja.Dominio.csproj" />'
        '<ProjectReference Include="..\\Loja.Contratos\\Loja.Contratos.csproj" />'), encoding="utf-8")
    (raiz / "src" / "Loja.Contratos").mkdir(parents=True)
    (raiz / "src" / "Loja.Contratos" / "Loja.Contratos.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><IsAotCompatible>true</IsAotCompatible></PropertyGroup></Project>',
        encoding="utf-8")
    for nome, alvo, extra in (("Loja.Api.Tests", "Loja.Api", ""), ("Loja.Dominio.Tests", "Loja.Dominio", ""),
                              ("Loja.Api.Contrato", "Loja.Api",
                               "<PropertyGroup><JsonSerializerIsReflectionEnabledByDefault>false"
                               "</JsonSerializerIsReflectionEnabledByDefault></PropertyGroup>")):
        (raiz / "tests" / nome).mkdir(parents=True)
        (raiz / "tests" / nome / f"{nome}.csproj").write_text(
            f'<Project Sdk="Microsoft.NET.Sdk">{extra}<ItemGroup>'
            '<PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.12.0" /></ItemGroup><ItemGroup>'
            f'<ProjectReference Include="..\\..\\src\\{alvo}\\{alvo}.csproj" /></ItemGroup></Project>', encoding="utf-8")
    linhas = "\n".join(a.plataforma(a.scan_projetos(raiz)[0]))
    checar("plataforma: projeto AOT apontado com o exemplo api-aot",
           "AOT/trimming em `Loja.Api`, `Loja.Contratos` (PublishAot, IsAotCompatible)" in linhas
           and "harness_exemplo api-aot" in linhas, linhas)
    teste = next((l for l in linhas.splitlines() if "teste de projeto AOT" in l), "")
    checar("plataforma: teste de projeto AOT sem a chave da reflexão é avisado; o com a chave e o de outro projeto não",
           "`Loja.Api.Tests`" in teste and "Loja.Dominio.Tests" not in teste and "Loja.Api.Contrato" not in teste, teste)
    biblioteca = next((l for l in linhas.splitlines() if "sem `IsAotCompatible`" in l), "")
    checar("plataforma: biblioteca do app AOT sem IsAotCompatible é apontada; a que liga e o teste não",
           "`Loja.Dominio`" in biblioteca and "Loja.Contratos" not in biblioteca and "Tests" not in biblioteca, biblioteca)
    checar("plataforma: InvariantGlobalization avisa que pt-BR some",
           "`InvariantGlobalization` em `Loja.Api`" in linhas and "CultureNotFoundException" in linhas, linhas)
    checar("plataforma: OpenTelemetry e Redis entre os pacotes", "OpenTelemetry 1.12.0 · Redis 10.0.1" in linhas, linhas)


def estrutura_solid(e, titulos) -> None:
    ns_app = "namespace Loja.Svc.Application.Pedidos;\n"
    # interface e implementação explícita são ponto de entrada, não privado morto
    t = titulos("src/Loja.Svc.Application/Pedidos/IPedidoLeitura.cs",
                ns_app + "public interface IPedidoLeitura { int Obter(int id); int Contar(); }")
    checar("interface nova não é acusada de privado morto", t == "", t)
    t = titulos("src/Loja.Svc.Application/Pedidos/LeitorPedido.cs",
                ns_app + "public sealed class LeitorPedido : System.IDisposable {\n"
                         "  public int Ler() => 1;\n  void System.IDisposable.Dispose() { }\n}")
    checar("implementação explícita de interface não é privado morto", t == "", t)
    # ISP
    gorda = ns_app + "public interface IPedidoTudo {\n" + "".join(f"  int M{i}();\n" for i in range(6)) + \
        "  string Nome { get; }\n  event System.EventHandler Mudou;\n}"
    t = titulos("src/Loja.Svc.Application/Pedidos/IPedidoTudo.cs", gorda)
    checar("ISP: interface com 8 membros é recusada", "interface IPedidoTudo com 8 membros" in t, t)
    # DIP: na aplicação, construtor recebe abstração
    deps_ok = ("public class CriarPedidoCommandHandler {\n"
               "  public CriarPedidoCommandHandler(IPedidoLeitura l, Microsoft.Extensions.Logging.ILogger<CriarPedidoCommandHandler> g,\n"
               "    System.Net.Http.HttpClient h, PedidoOptions o, string s) { }\n"
               "  public int Handle() => 1;\n}")
    t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommandHandler.cs", ns_app + deps_ok)
    checar("DIP: interface, logger, HttpClient, opções e primitivo passam", t == "", t)
    t = titulos("src/Loja.Svc.Application/Pedidos/CriarPedidoCommandHandler.cs",
                ns_app + deps_ok.replace("IPedidoLeitura l", "Loja.Svc.Queries.CadastroQuery l"))
    checar("DIP: query concreta no construtor do handler é recusada", "recebe a classe concreta CadastroQuery" in t, t)
    t = titulos("src/Loja.Svc.Application/Pedidos/ResolvedorPedido.cs",
                ns_app + "public class ResolvedorPedido(CadastroQuery q) { public int Resolver() => 1; }")
    checar("DIP: construtor primário também é medido", "recebe a classe concreta CadastroQuery" in t, t)
    t = titulos("src/Loja.Svc.Data/Pedidos/PedidoRepository.cs",
                "namespace Loja.Svc.Data.Pedidos;\npublic class PedidoRepository(LojaDbContext db) { public int Contar() => 1; }")
    checar("DIP: infraestrutura pode receber concreto (DbContext)", t == "", t)
    t = titulos("src/Loja.Svc.Application/Pedidos/ResumoDoPedido.cs",
                ns_app + "public readonly record struct Cpf(string Numero);\n")
    t = titulos("src/Loja.Svc.Application/Pedidos/ResumoDoPedido.cs",
                ns_app + "public record ResumoDoPedido(Cpf Cliente, Dinheiro Total, StatusPedido Status);")
    checar("DIP: record de dado com construtor primário recebendo objeto de valor não é injeção", "concreta" not in t, t)
    t = titulos("src/Loja.Svc.Application/Pedidos/CalculadoraDeFrete.cs",
                ns_app + "public class CalculadoraDeFrete(Cpf cliente) { public int Calcular() => 1; }")
    checar("DIP: classe com comportamento recebendo concreto continua acusada", "recebe a classe concreta Cpf" in t, t)
    t = titulos("src/Loja.Svc.Application/Pedidos/PagamentoHandler.cs",
                ns_app + "public sealed record PagamentoHandler(PedidoService servico) { public int Handle() => 1; }")
    checar("DIP: record com papel de comportamento (Handler) continua medido", "recebe a classe concreta PedidoService" in t, t)
    t = titulos("src/Loja.Svc.Api/Program.cs",
                "namespace Loja.Svc.Api;\npublic class Program { public Program(CadastroQuery q) { } public static void Main() { } }")
    checar("DIP: composition root não é medido", "concreta" not in t, t)
    antes = ns_app + "public class VelhoService(CadastroQuery q) { public int Rodar() => 1; }"
    checar("DIP: dependência concreta antiga em reforma adiada não é cobrada",
           e.avaliar("src/Loja.Svc.Application/Pedidos/VelhoService.cs", antes.replace("=> 1", "=> 2"), antes, {},
                     reformar=False) == [])
    # DRY
    corpo = "".join(f"    total += itens[{i}] * pesos[{i}] - descontos[{i}];\n" for i in range(12))
    metodo = lambda nome: (f"  public int {nome}(int[] itens, int[] pesos, int[] descontos)\n  {{\n    var total = 0;\n"
                           f"{corpo}    return total;\n  }}\n")
    def entrega(rel, codigo, anterior=None, reformar=True, isento=False):
        return {"rel": rel, "agora": e.medir(codigo, "cs"), "antes": e.medir(anterior, "cs") if anterior else None,
                "reformar": reformar, "isento": isento}
    a = entrega("src/Loja.Svc.Application/Pedidos/SomadorPedido.cs",
                ns_app + "public class SomadorPedido {\n" + metodo("Somar") + "}")
    b = entrega("src/Loja.Svc.Application/Pedidos/SomadorFrete.cs",
                ns_app + "public class SomadorFrete {\n" + metodo("Calcular") + "}")
    achados = e.duplicacoes([a, b], [], {})
    checar("DRY: clone entre dois arquivos entregues é recusado",
           len(achados) == 1 and "SomadorFrete.Calcular tem a mesma forma de SomadorPedido.Somar" in achados[0]["titulo"],
           str(achados))
    no_repo = [{"kind": "metodo", "forma": a["agora"]["metodos"][0].get("forma") or e.forma(a["agora"]["metodos"][0]["texto"]),
                "tam": 900, "nome": "Totalizar", "arquivo": "src/Loja.Svc.Application/Notas/Totalizador.cs", "linha": 7}]
    achados = e.duplicacoes([b], no_repo, {})
    checar("DRY: clone de método do catálogo aponta o original",
           achados and "Totalizar (src/Loja.Svc.Application/Notas/Totalizador.cs:7)" in achados[0]["titulo"], str(achados))
    checar("DRY: o próprio arquivo no catálogo (versão antiga) não conta",
           e.duplicacoes([b], [dict(no_repo[0], arquivo=b["rel"])], {}) == [])
    checar("DRY: dry-coincidente por decisão humana dispensa", e.duplicacoes([a, dict(b, isento=True)], [], {}) == [])
    checar("DRY: abaixo do tamanho mínimo não conta", e.duplicacoes([a, b], [], {"dry_min_caracteres": 5000}) == [])
    checar("DRY: desligável em validacao.json", e.duplicacoes([a, b], [], {"dry": False}) == [])


def etapa_com_git() -> None:
    print("\n=== etapa de estrutura com git (tocado, intocado, exceção humana)")
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    raiz = Path(tempfile.mkdtemp(prefix="validar-git-"))
    try:
        rel = "src/Loja.Svc.Application/Pedidos/VelhoHandler.cs"
        arq = raiz / rel
        arq.parent.mkdir(parents=True)
        legado = ("namespace Loja.Svc.Application.Pedidos;\npublic class VelhoHandler {\n" +
                  "".join(f"  public int M{i}() => {i};\n" for i in range(3)) + "}\n")
        arq.write_text("\ufeff" + legado, encoding="utf-8")
        for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, check=True, **UTF8)
        violacoes, notas = v.etapa_estrutura(raiz, [rel], {})
        checar("intocado (com BOM) não é cobrado", violacoes == [] and not notas, f"{violacoes} {notas}")
        arq.write_text("\ufeff" + legado.replace("M0() => 0", "M0() => 10"), encoding="utf-8")
        violacoes, notas = v.etapa_estrutura(raiz, [rel], {})
        checar("tocado é reformado", any("3 métodos públicos" in x["titulo"] for x in violacoes)
               and any(n.startswith("reforma: 1") for n in notas), f"{violacoes} {notas}")
        h = raiz / ".harness" / "trabalhos"
        h.mkdir(parents=True)
        (h / "t.md").write_text("veredito: aprovado\n\n## Arquivos autorizados\n- `" + rel + "`\n\n"
                                "## Exceções estruturais\n"
                                "- `" + rel + "` — reforma-adiada — handler legado fora do escopo — decisão: Walter 2026-10-14\n"
                                "- `src/X/Y.cs` — dry-coincidente — sem registro de quem decidiu\n", encoding="utf-8")
        excecoes, avisos = v.excecoes_estruturais(raiz / ".harness", "t")
        checar("exceção com decisão humana é lida", excecoes["reforma-adiada"] == {rel}, str(excecoes))
        checar("exceção sem decisão é ignorada e avisada", not excecoes["dry-coincidente"] and len(avisos) == 1, str(avisos))
        checar("arquivos autorizados não engolem a seção de exceções", v.arquivos_autorizados(raiz / ".harness", "t") == [rel],
               str(v.arquivos_autorizados(raiz / ".harness", "t")))
        violacoes, notas = v.etapa_estrutura(raiz, [rel], {}, excecoes)
        checar("reforma adiada: tocado sem crescer passa e fica visível", violacoes == []
               and any("não piora, por decisão humana" in n for n in notas), f"{violacoes} {notas}")
        spec_e = importlib.util.spec_from_file_location("estrutura_codigo", NUCLEO / "estrutura_codigo.py")
        e = importlib.util.module_from_spec(spec_e)
        spec_e.loader.exec_module(e)
        relatorio = "\n".join(e.diagnosticar(raiz, [rel]))
        checar("diagnóstico de reforma mede o arquivo existente pela régua inteira",
               "1 ponto(s) para sair no padrão" in relatorio and "3 métodos públicos" in relatorio, relatorio)
        teste = "tests/Loja.Tests/CalculadoraTests.cs"
        (raiz / teste).parent.mkdir(parents=True, exist_ok=True)
        (raiz / teste).write_text("// comentário\npublic class CalculadoraTests { " + " ".join(
            f"public void T{i}() {{}}" for i in range(17)) + " }\n", encoding="utf-8")
        relatorio = "\n".join(e.diagnosticar(raiz, [teste]))
        checar("diagnóstico de reforma deixa teste fora da régua, como o validador (CL-617)",
               "fora da régua de estrutura" in relatorio and "ponto(s)" not in relatorio, relatorio)
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


def lista_autorizada() -> None:
    print("\n=== lista de arquivos autorizados (abreviada, removida, inexistente, sem código executável)")
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    raiz = Path(tempfile.mkdtemp(prefix="validar-lista-"))
    try:
        base = "source/Loja.Svc.Application/Pedidos/"
        arquivos = {
            base + "AbrirPedidoHandler.cs": "namespace Loja.Svc.Application.Pedidos;\npublic class AbrirPedidoHandler { public int Handle() => 1; }\n",
            base + "IPedidoLeitura.cs": "namespace Loja.Svc.Application.Pedidos;\npublic interface IPedidoLeitura { int Obter(int id); }\n",
            base + "Situacao.cs": "namespace Loja.Svc.Application.Pedidos;\npublic enum Situacao { Aberto, Fechado }\n",
            base + "PedidoDto.cs": "namespace Loja.Svc.Application.Pedidos;\npublic record PedidoDto(int Id, string Nome);\n",
            base + "Velho.cs": "namespace Loja.Svc.Application.Pedidos;\npublic class Velho { public int Fazer() { return 1; } }\n",
            "source/Loja.Svc.Application/Notas/Repetido.cs": "namespace X;\npublic class Repetido { }\n",
            "source/Loja.Svc.Data/Notas/Repetido.cs": "namespace Y;\npublic class Repetido { }\n",
        }
        for rel, codigo in arquivos.items():
            (raiz / rel).parent.mkdir(parents=True, exist_ok=True)
            (raiz / rel).write_text(codigo, encoding="utf-8")
        for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, check=True, **UTF8)
        (raiz / base / "Velho.cs").unlink()
        novo = base + "NovoColaborador.cs"
        (raiz / novo).write_text("namespace Loja.Svc.Application.Pedidos;\npublic class NovoColaborador { }\n", encoding="utf-8")
        entradas = [base + "AbrirPedidoHandler.cs", "IPedidoLeitura.cs", "…/Pedidos/Situacao.cs", "Pedidos/PedidoDto.cs",
                    base + "Velho.cs", "NovoColaborador.cs", base + "Futuro.cs", "pedidos/abrirpedidohandler.cs"]
        itens = {i["entrada"]: i for i in v.classificar_autorizados(raiz, entradas)}
        checar("lista: caminho exato é presente e não abreviado",
               itens[entradas[0]]["estado"] == "presente" and not itens[entradas[0]]["abreviada"], str(itens[entradas[0]]))
        checar("lista: só o nome resolve para o arquivo único",
               itens["IPedidoLeitura.cs"]["caminho"] == base + "IPedidoLeitura.cs" and itens["IPedidoLeitura.cs"]["abreviada"])
        checar("lista: …/ e parte final do caminho resolvem",
               itens["…/Pedidos/Situacao.cs"]["caminho"] == base + "Situacao.cs"
               and itens["Pedidos/PedidoDto.cs"]["estado"] == "presente")
        checar("lista: arquivo do HEAD apagado é removido", itens[base + "Velho.cs"]["estado"] == "removido")
        checar("lista: arquivo novo ainda não commitado resolve pelo nome",
               itens["NovoColaborador.cs"]["caminho"] == novo and itens["NovoColaborador.cs"]["estado"] == "presente")
        checar("lista: arquivo de unidade seguinte é ausente", itens[base + "Futuro.cs"]["estado"] == "ausente")
        checar("lista: caixa diferente ainda resolve", itens["pedidos/abrirpedidohandler.cs"]["caminho"] == base + "AbrirPedidoHandler.cs")
        ambigua = v.classificar_autorizados(raiz, ["Repetido.cs"])
        checar("lista: nome repetido em duas pastas é ambíguo", ambigua[0]["estado"] == "ambigua")
        erro = v.erro_da_lista(ambigua, False) or ""
        checar("lista: ambígua para com os candidatos", "Repetido.cs casa com" in erro and "Notas/Repetido.cs" in erro, erro)
        todos = list(itens.values())
        checar("lista: ausente não impede no meio do trabalho", v.erro_da_lista(todos, False) is None)
        checar("lista: ausente impede no fechamento", "Futuro.cs" in (v.erro_da_lista(todos, True) or ""))
        notas = " | ".join(v.notas_da_lista(todos))
        checar("lista: relatório pede caminho completo e mostra removido e ausente",
               "abreviada(s) resolvida(s)" in notas and "removido(s)" in notas and "ainda não existe" in notas, notas)
        # cobertura: interface, enum e record posicional sem dado não são falta de teste; classe com corpo é
        presentes = [i["caminho"] for i in todos if i["estado"] == "presente"]
        linhas, abaixo = v.relatorio_cobertura(sorted(set(presentes)), {}, raiz, 90)
        texto = "\n".join(linhas)
        checar("cobertura: interface, enum e record sem corpo não contam",
               sorted(abaixo) == [base + "AbrirPedidoHandler.cs"], f"{abaixo}\n{texto}")
        checar("cobertura: diz por que não mede", texto.count("sem código executável") == 4, texto)
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


def _git_base(raiz: Path) -> None:
    for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
        subprocess.run(comando, cwd=raiz, check=True, **UTF8)
    (raiz / ".git" / "info" / "exclude").write_text(".harness/\n", encoding="utf-8")


def _trabalho(pasta: Path, slug: str, cabecalho: str, corpo: str) -> None:
    (pasta / "trabalhos" / f"{slug}.md").write_text(f"---\n{cabecalho}\n---\n# {slug}\n{corpo}", encoding="utf-8")


def _parte(pasta: Path, slug: str, veredito: str, *arquivos: str, onda: int = 0, extra: str = "",
           cabecalho: str = "") -> None:
    _trabalho(pasta, slug, f"veredito: {veredito}\npapel: parte\npai: cl\nonda: {onda}" + cabecalho,
              "## Arquivos autorizados\n" + "".join(f"- `{a}`\n" for a in arquivos) + extra)


def arvore_de_trabalhos() -> None:
    print("\n=== árvore do /reuso-granular no validador (paralelo por arquivo, validação no fim, integração)")
    import argparse
    import io
    from contextlib import redirect_stdout
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    arvore = v._arvore()

    def recusa(funcao, trecho: str) -> bool:
        try:
            funcao()
        except v.Ambiente as exc:
            return trecho in str(exc)
        return False

    base = Path(tempfile.mkdtemp(prefix="validar-arvore-"))
    raiz, outro = base / "back", base / "front"
    try:
        a, b, novo, solto = "src/Pedidos/A.cs", "src/Pedidos/B.cs", "src/Pedidos/Novo.cs", "src/Solto.cs"
        for rel in (a, b, solto):
            (raiz / rel).parent.mkdir(parents=True, exist_ok=True)
            (raiz / rel).write_text("// x\n", encoding="utf-8")
        _git_base(raiz)
        pasta = raiz / ".harness"
        (pasta / "trabalhos").mkdir(parents=True)

        def raiz_em(veredito: str, extra: str = "") -> None:
            _trabalho(pasta, "cl", f"veredito: {veredito}\npapel: raiz\nfilhos: [cl--a, cl--b, cl--front]\n"
                      f"repositorios: [{outro}]" + extra,
                      "## Partição\n| arquivo | parte |\n|---|---|\n| `src/Pedidos/A.cs` | cl--a |\n"
                      "| `src/Pedidos/B.cs` | cl--b |\n\n## Critérios de aceite\n- C1: QUANDO x, o sistema DEVE y\n"
                      "\n## Critérios em outros repositórios\n- C2 (front)\n")

        raiz_em("particionado")
        _parte(pasta, "cl--a", "aprovado", a, extra="\n## Exceções estruturais\n- `src/Pedidos/A.cs` — reforma-adiada — "
               "legado — decisão: Walter 2026-11-26\n\n## Alterações alheias\n- `docs/x.md`\n\nC1\n")
        _parte(pasta, "cl--b", "cancelado", b, novo)
        checar("raiz: parte cancelada sai da união", v.arquivos_autorizados(pasta, "cl") == [a],
               str(v.arquivos_autorizados(pasta, "cl")))
        _parte(pasta, "cl--b", "na-fila", b, novo)
        checar("raiz: a lista é a união das partes locais, na ordem de filhos:",
               v.arquivos_autorizados(pasta, "cl") == [a, b, novo], str(v.arquivos_autorizados(pasta, "cl")))
        notas = " | ".join(v.checar_arvore(raiz, pasta, "cl"))
        checar("raiz: parte de outro repositório vira nota", "cl--front" in notas and "fora deste repositório" in notas, notas)
        excecoes, _ = v.excecoes_estruturais(pasta, "cl")
        checar("raiz: exceção humana da parte vale na validação integrada, sem cópia", excecoes["reforma-adiada"] == {a},
               str(excecoes))
        checar("parte em aprovado, raiz particionado: valida", v.checar_arvore(raiz, pasta, "cl--a") == [])
        raiz_em("pendente")
        checar("raiz fora de particionado trava a parte", recusa(lambda: v.checar_arvore(raiz, pasta, "cl--a"), "particionado"))
        raiz_em("particionado")
        _parte(pasta, "cl--b", "aprovado", b, novo)
        checar("duas partes em aprovado no mesmo checkout: paralelo por arquivo, valida",
               v.checar_arvore(raiz, pasta, "cl--a") == [] and v.checar_arvore(raiz, pasta, "cl--b") == [])
        _parte(pasta, "cl--b", "aprovado", b, novo, a)
        checar("arquivo em duas partes para o raiz e a parte",
               recusa(lambda: v.checar_arvore(raiz, pasta, "cl"), "src/Pedidos/A.cs em cl--a, cl--b")
               and recusa(lambda: v.checar_arvore(raiz, pasta, "cl--a"), "partição"))
        _parte(pasta, "cl--b", "aprovado", b, novo)
        (raiz / a).write_text("// a mudou\n", encoding="utf-8")
        (raiz / b).write_text("// b mudou\n", encoding="utf-8")
        (raiz / solto).write_text("// solto mudou\n", encoding="utf-8")
        (raiz / "docs").mkdir()
        (raiz / "docs" / "x.md").write_text("x\n", encoding="utf-8")
        fora = v.fora_do_escopo(raiz, pasta, "cl--a", [a])
        checar("parte: a irmã que escreve ao mesmo tempo soma; o resto é escopo, e a alheia declarada vale",
               fora == [solto], str(fora))
        _parte(pasta, "cl--b", "na-fila", b, novo)
        checar("parte: irmã na-fila também soma (a partição já é dela)", v.fora_do_escopo(raiz, pasta, "cl--a", [a]) == [solto])
        (raiz / solto).write_text("// x\n", encoding="utf-8")
        _parte(pasta, "cl--a", "concluido", a, extra="\n## Alterações alheias\n- `docs/x.md`\n\nC1\n")
        _parte(pasta, "cl--b", "concluido", b, novo)
        fora = v.fora_do_escopo(raiz, pasta, "cl", v.arquivos_autorizados(pasta, "cl"))
        checar("raiz: parte concluída sem registro de entrega é escopo na integração",
               len(fora) == 3 and all("sem registro de entrega" in f for f in fora), str(fora))
        v.registrar_entrega(raiz, pasta, "cl--a")
        v.registrar_entrega(raiz, pasta, "cl--b")
        checar("raiz: com as entregas, a união e as alheias das partes cobrem tudo",
               v.fora_do_escopo(raiz, pasta, "cl", v.arquivos_autorizados(pasta, "cl")) == [])
        (raiz / b).write_text("// b mudou de novo\n", encoding="utf-8")
        fora = v.fora_do_escopo(raiz, pasta, "cl", v.arquivos_autorizados(pasta, "cl"))
        checar("raiz: arquivo de parte mudado depois da entrega é escopo", len(fora) == 1 and "depois do fechamento" in fora[0],
               str(fora))
        v.registrar_entrega(raiz, pasta, "cl--b")
        _parte(pasta, "cl--b", "aprovado", b, novo)
        checar("integração final recusa parte local não concluída",
               recusa(lambda: v.checar_arvore(raiz, pasta, "cl", fechamento=True), "cl--b"))

        estrutura, pilha = v.etapa_estrutura, v.detectar_pilha
        v.etapa_estrutura = lambda *args, **kw: ([], [])
        v.detectar_pilha = lambda *args, **kw: (_ for _ in ()).throw(AssertionError("parte não detecta pilha"))
        try:
            saida = io.StringIO()
            with redirect_stdout(saida):
                codigo = v.executar(argparse.Namespace(raiz=str(raiz), trabalho="cl--b", fechamento=False, unidade="u",
                                                       nova_unidade=True, meta=None, sem_cobertura=False, timeout=None))
            checar("parte valida só estrutura: sem build nem testes, e diz que o resto é na integração",
                   codigo == 0 and "integração do raiz" in saida.getvalue(), saida.getvalue()[-400:])
            (pasta / "trabalhos" / "solto.md").write_text("veredito: aprovado\n## Arquivos autorizados\n- `src/Solto.cs`\n",
                                                          encoding="utf-8")
            cascata, v._cascata = v._cascata, lambda args: 0
            with redirect_stdout(io.StringIO()):
                v.executar(argparse.Namespace(raiz=str(raiz), trabalho="cl--b", fechamento=True))
                v.executar(argparse.Namespace(raiz=str(raiz), trabalho="solto", fechamento=True))
            v._cascata = cascata
            checar("fechamento verde de parte grava a entrega; trabalho fora da árvore não",
                   (pasta / "trabalhos" / "cl--b.entrega.json").exists()
                   and not (pasta / "trabalhos" / "solto.entrega.json").exists())
        finally:
            v.etapa_estrutura, v.detectar_pilha = estrutura, pilha

        f = "web/src/tela.ts"
        (outro / "web" / "src").mkdir(parents=True)
        (outro / f).write_text("export const x = 1;\n", encoding="utf-8")
        _git_base(outro)
        pasta2 = outro / ".harness"
        (pasta2 / "trabalhos").mkdir(parents=True)
        _parte(pasta2, "cl--front", "aprovado", f, cabecalho=f"\nrepositorio-pai: {raiz}",
               extra="\n## Critérios de aceite\n- C2: QUANDO a tela abrir, o sistema DEVE mostrar y\n")
        checar("--integracao no repositório sem o raiz: a parte e as irmãs locais",
               v.grupo_local(pasta2, "cl--front") == ["cl--front"])
        v._GRUPO["cl--front"] = v.grupo_local(pasta2, "cl--front")
        checar("--integracao final recusa parte local não concluída",
               recusa(lambda: v.checar_arvore(outro, pasta2, "cl--front", fechamento=True), "cl--front"))
        criterios = v.rastreio_criterios(outro, pasta2, "cl--front", [])[0]
        checar("--integracao: os critérios são os das partes locais", [i for i, _ in criterios] == ["C2"], str(criterios))
        v._GRUPO.clear()

        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import arvore_trabalhos as a; "
                            "from pathlib import Path; p, n = a.checar(Path(sys.argv[2]), 'cl'); print(p); print(n)",
                            str(NUCLEO), str(pasta)], capture_output=True, text=True, encoding="utf-8")
        checar("checagem da partição: parte de outro repositório lida por `repositorios:`, critérios com parte e acréscimo "
               "da regra 2", "acréscimo da regra 2" in r.stdout and "src/Pedidos/Novo.cs" in r.stdout
               and "não encontrada" not in r.stdout and "critério" not in r.stdout.split("\n")[0], r.stdout + r.stderr)
        _parte(pasta, "cl--a", "concluido", a, extra="\n## Alterações alheias\n- `docs/x.md`\n")
        problemas, notas = arvore.checar(pasta, "cl")
        checar("checagem da partição: critério do raiz sem parte é problema (C1 saiu de cl--a)",
               "critério C1 sem parte" in problemas and not any("nenhum critério" in n for n in notas), str(problemas + notas))
        _parte(pasta, "cl--a", "concluido", a, extra="\n## Alterações alheias\n- `docs/x.md`\n\nC1\n")
        _parte(pasta, "cl--b", "aprovado", b, novo, solto)
        problemas, _ = arvore.checar(pasta, "cl")
        checar("checagem da partição: arquivo existente fora da Partição é problema",
               any("src/Solto.cs" in p and "falta na Partição" in p for p in problemas), str(problemas))
        texto = "\n".join(arvore.status(pasta, "cl"))
        checar("status: parte de outro repositório com veredito, e a versão por repositório",
               "cl--front | front | aprovado" in texto and "versão do harness" in texto, texto)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def codigo_executavel() -> None:
    print("\n=== código executável (o que a cobertura consegue medir)")
    spec_e = importlib.util.spec_from_file_location("estrutura_codigo", NUCLEO / "estrutura_codigo.py")
    e = importlib.util.module_from_spec(spec_e)
    spec_e.loader.exec_module(e)
    for descricao, codigo, linguagem, esperado in (
        ("interface C#", "public interface IA { int B(); string C { get; } }", "cs", False),
        ("enum C#", "public enum E { A, B }", "cs", False),
        ("record posicional", "public record R(int A, string B);", "cs", False),
        ("DTO com auto-propriedades", "public class D { public int A { get; init; } }", "cs", False),
        ("propriedade com expressão", "public class D { public int A => 1 + 2; }", "cs", True),
        ("método com corpo", "public class S { public int F() { return 1; } }", "cs", True),
        ("Program.cs de nível superior", "var app = WebApplication.CreateBuilder(args).Build();\napp.Run();", "cs", True),
        ("campo com lambda", "public class L { private static readonly System.Func<int, int> F = x => x * 2; }", "cs", True),
        ("main.ts sem função", "platformBrowserDynamic().bootstrapModule(AppModule);", "ts", True),
        ("typings.d.ts com declare global", "declare global { interface Window { app: string } }\nexport {};", "ts", False),
        ("declare module de asset", "declare module '*.svg' { const c: string; export default c; }", "ts", False),
        ("interface TS", "export interface P { id: number; nome: string; }", "ts", False),
        ("tipo TS", "export type Q = { id: number };", "ts", False),
        ("classe TS com método", "export class S { f() { return 1; } }", "ts", True),
        ("função seta TS", "export const f = (x: number) => x * 2;", "ts", True),
    ):
        checar(f"executável: {descricao} → {esperado}", e.tem_codigo_executavel(codigo, linguagem) == esperado)


FORMATOS_LISTA = {
    "plana": "## Arquivos autorizados\n- `{h}`\n- `{t}`\n\n## Validação\n- não altere `appsettings.json`\n",
    "subtítulos": "## Arquivos autorizados\n### Produção\n- `{h}`\n### Testes\n- `{t}`\n\n## Validação\n- não altere `appsettings.json`\n",
    "grupos em negrito": "- **Arquivos autorizados**:\n  - **Produção**:\n    - `{h}`\n  - **Testes**:\n    - `{t}`\n- **Validação**: não altere `appsettings.json`\n",
    "na linha do título": "- **Arquivos autorizados**: `{h}`, `{t}`\n- **Validação**: não altere `appsettings.json`\n",
}


def executar_simulado() -> None:
    print("\n=== executar() de ponta a ponta (build e testes simulados, handler tocado com 0% de cobertura)")
    import argparse
    import io
    from contextlib import redirect_stdout
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    spec_g = importlib.util.spec_from_file_location("portao_escrita", Path(__file__).resolve().parent / ".claude/hooks/portao_escrita.py")
    g = importlib.util.module_from_spec(spec_g)
    spec_g.loader.exec_module(g)
    raiz = Path(tempfile.mkdtemp(prefix="validar-e2e-"))
    try:
        h = "source/Loja.Svc.Application/Pedidos/AbrirPedidoHandler.cs"
        teste = "tests/Loja.Svc.Tests/AbrirPedidoHandlerTests.cs"
        (raiz / h).parent.mkdir(parents=True)
        (raiz / h).write_text("namespace Loja.Svc.Application.Pedidos;\npublic class AbrirPedidoHandler\n{\n"
                              "    public int Handle(int x) { return x; }\n}\n", encoding="utf-8")
        for projeto in ("Loja.Svc.Api", "Loja.Svc.Worker"):
            (raiz / "source" / projeto).mkdir(parents=True)
            (raiz / "source" / projeto / "appsettings.json").write_text("{}", encoding="utf-8")
        (raiz / ".gitignore").write_text("cov.xml\n", encoding="utf-8")
        (raiz / teste).parent.mkdir(parents=True)
        (raiz / teste).write_text("namespace Loja.Svc.Tests;\npublic class AbrirPedidoHandlerTests { }\n", encoding="utf-8")
        for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, check=True, **UTF8)
        corpo = "\n".join(f"        total += x * {i} + valor.Length;" for i in range(14))
        (raiz / h).write_text("namespace Loja.Svc.Application.Pedidos;\npublic class AbrirPedidoHandler\n{\n"
                              "    public int Handle(int x, string valor)\n    {\n        var total = 0;\n"
                              + corpo + "\n        return total;\n    }\n}\n", encoding="utf-8")
        linhas = "".join(f'<line number="{n}" hits="0"/>' for n in range(5, 22))
        (raiz / "cov.xml").write_text(f'<coverage><sources><source>{raiz}</source></sources><packages><package><classes>'
                                      f'<class filename="{h}"><lines>{linhas}</lines></class></classes></package></packages>'
                                      "</coverage>", encoding="utf-8")
        (raiz / ".harness" / "trabalhos").mkdir(parents=True)
        v.detectar_pilha = lambda *a, **k: "dotnet"
        checar_ambiente_real, v.checar_ambiente = v.checar_ambiente, lambda *a, **k: None
        v.build_dotnet = lambda *a, **k: []
        v.testes_dotnet = lambda *a, **k: ([], 12, [raiz / "cov.xml"])

        def validar(lista: str, fechamento: bool = True) -> tuple[int, str]:
            (raiz / ".harness/trabalhos/t.md").write_text("veredito: aprovado\n\n" + lista, encoding="utf-8")
            (raiz / ".harness/trabalhos/t.rodadas.json").unlink(missing_ok=True)
            args = argparse.Namespace(raiz=str(raiz), trabalho="t", unidade="u", nova_unidade=True, meta=None,
                                      sem_cobertura=False, fechamento=fechamento)
            saida = io.StringIO()
            with redirect_stdout(saida):
                try:
                    codigo = v.executar(args)
                except v.Ambiente as exc:
                    print(f"não foi possível validar: {exc}")
                    codigo = 5
            return codigo, saida.getvalue()

        for nome, modelo in FORMATOS_LISTA.items():
            lista = modelo.format(h=h, t=teste)
            codigo, saida = validar(lista)
            checar(f"formato {nome}: o handler a 0% é medido (saída 3, nunca falso verde)",
                   codigo == 3 and f"{h}: linhas 0%" in saida, saida[-500:])
            checar(f"formato {nome}: portão e validador leem a mesma seção",
                   (g.lista_fechada(lista) or "").strip() == (v.secao_arquivos(lista) or "").strip())
            checar(f"formato {nome}: portão libera o handler e não o que só é citado fora da seção",
                   g.autorizado_por_trabalho(raiz / h, raiz) is not None
                   and g.autorizado_por_trabalho(raiz / "source/Loja.Svc.Api/appsettings.json", raiz) is None)
        codigo, saida = validar("## Arquivos autorizados\n- corrige `Pedido.Total` e `IRepo.Salvar`\n")
        checar("lista só com símbolos não passa verde: saída 5", codigo == 5 and "nenhum caminho de arquivo" in saida, saida[-300:])
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n- corrige `Pedido.Total`\n")
        checar("símbolo citado na lista não vira arquivo inexistente no fechamento", codigo == 3, saida[-400:])
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n- `AbrirPedidoHandler.cs` (registro no DI)\n")
        checar("mesmo arquivo citado duas vezes é medido uma vez (sem DRY contra si mesmo)",
               codigo == 3 and "reforma: 1 arquivo(s)" in saida and "mesma forma" not in saida
               and saida.count(f"{h}: linhas") == 1, saida[-700:])
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n- `appsettings.json` (nova chave)\n")
        checar("nome ambíguo que não é medido vira nota, não parada", codigo == 3 and "é ambígua mas não é medida" in saida,
               saida[-500:])
        codigo, saida = validar(f"## Arquivos autorizados\n- `{(raiz / h).as_posix()}`\n")
        checar("caminho absoluto é relativizado (tocado, não novo)", codigo == 3 and "reforma: 1 arquivo(s)" in saida,
               saida[-500:])
        # Nx: o Jest roda com o jest.config do projeto de cada arquivo (o mais próximo acima dele)
        (raiz / "libs/cadastros/src/lib").mkdir(parents=True)
        (raiz / "libs/cadastros/jest.config.ts").write_text("export default {};\n", encoding="utf-8")
        (raiz / "jest.config.ts").write_text("export default {};\n", encoding="utf-8")
        checar("nx: acha o jest.config do projeto, não o da raiz",
               v.configs_jest(raiz, ["libs/cadastros/src/lib/a.service.ts", "libs/cadastros/src/lib/a.service.spec.ts"], {})
               == ["libs/cadastros/jest.config.ts"])
        checar("nx: jest_config em validacao.json manda",
               v.configs_jest(raiz, ["libs/cadastros/src/lib/a.ts"], {"jest_config": "x/jest.config.js"}) == ["x/jest.config.js"])
        shutil.rmtree(raiz / "libs")
        (raiz / "jest.config.ts").unlink()
        # Rastreio: no fechamento, cada critério de aceite (C1, C2…) precisa de teste autorizado que o cite
        criterios = ("\n## Critérios de aceite\n- **C1** — QUANDO o pedido é aberto O SISTEMA DEVE gravar o total\n"
                     "- **C2** — SE o valor for negativo, ENTÃO O SISTEMA DEVE recusar\n- **C3** — gravar rápido\n")
        lista_rastreio = f"## Arquivos autorizados\n- `{h}`\n- `{teste}`\n" + criterios
        (raiz / teste).write_text('namespace Loja.Svc.Tests;\npublic class AbrirPedidoHandlerTests\n{\n'
                                  '    [Trait("Criterio", "C1")]\n    public void GravaOTotal() { }\n}\n', encoding="utf-8")
        codigo, saida = validar(lista_rastreio)
        checar("rastreio: critério sem teste que o cite sai 8 no fechamento, listando quem falta",
               codigo == 8 and "- C2:" in saida and "- C3:" in saida and "- C1:" not in saida, saida[-500:])
        checar("rastreio: critério fora do formato EARS vira nota", "fora do formato EARS" in saida and "C3" in saida)
        codigo, saida = validar(lista_rastreio, fechamento=False)
        checar("rastreio: fora do fechamento não bloqueia", codigo == 3, saida[-300:])
        (raiz / teste).write_text('namespace Loja.Svc.Tests;\npublic class AbrirPedidoHandlerTests\n{\n'
                                  '    [Trait("Criterio", "C1")]\n    public void GravaOTotal() { }\n\n'
                                  '    [Theory]\n    [Trait("Criterio", "C2")]\n    [Trait("Criterio", "C3")]\n'
                                  '    public void RecusaNegativo() { }\n}\n', encoding="utf-8")
        codigo, saida = validar(lista_rastreio)
        checar("rastreio: todos os critérios citados seguem a cascata", codigo == 3
               and "3 de 3 critério(s) com teste" in saida, saida[-500:])
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n- `{teste}`\n")
        checar("rastreio: trabalho sem critérios com id vira nota, não parada",
               codigo == 3 and "não tem critérios de aceite com id" in saida, saida[-300:])
        (raiz / teste).write_text("namespace Loja.Svc.Tests;\npublic class AbrirPedidoHandlerTests { }\n", encoding="utf-8")

        # C7 (CL-573): bugfix que toca persistência só fecha o critério com banco real ou NÃO EXECUTADO declarado
        integracao = "tests/Loja.Svc.IntegrationTests/AbrirPedidoNumeroTests.cs"
        causa = ("tipo: bugfix\n\n## Causa raiz\n- `Loja.Svc.Application.Pedidos.AbrirPedidoHandler.Handle@0a1b2c3d4e5f` — "
                 "o retry do catch nunca roda; 23505 em IX_Pedidos_Numero\n- porta: POST /api/pedidos\n")
        criterio_c7 = ("\n## Critérios de aceite\n- **C1** — QUANDO o número já existir ativo, O SISTEMA DEVE reaproveitar o "
                       "pedido sem violar o índice único IX_Pedidos_Numero\n")
        (raiz / teste).write_text('namespace Loja.Svc.Tests;\npublic class AbrirPedidoHandlerTests\n{\n'
                                  '    private readonly Mock<IMediator> _mediator = new();\n'
                                  '    [Trait("Criterio", "C1")]\n    public void Reaproveita() { }\n}\n', encoding="utf-8")
        so_mock = causa + f"\n## Arquivos autorizados\n- `{h}`\n- `{teste}`\n" + criterio_c7
        codigo, saida = validar(so_mock)
        checar("C7: bugfix de persistência com o critério fechado só por mock sai 8 (BANCO REAL)",
               codigo == 8 and "BANCO REAL" in saida and ": C1." in saida and "23505" in saida, saida[-600:])
        codigo, saida = validar(so_mock, fechamento=False)
        checar("C7: fora do fechamento não bloqueia", codigo == 3, saida[-300:])
        (raiz / integracao).parent.mkdir(parents=True, exist_ok=True)
        (raiz / integracao).write_text('namespace Loja.Svc.IntegrationTests;\npublic class AbrirPedidoNumeroTests\n{\n'
                                       '    private readonly PostgreSqlContainer _banco = new PostgreSqlBuilder().Build();\n'
                                       '    [Trait("Criterio", "C1")]\n    public void ReaproveitaNoBanco() { }\n}\n',
                                       encoding="utf-8")
        codigo, saida = validar(causa + f"\n## Arquivos autorizados\n- `{h}`\n- `{teste}`\n- `{integracao}`\n" + criterio_c7)
        checar("C7: teste com banco real (Testcontainers) que cita o critério segue a cascata",
               codigo == 3 and "banco real: C1 com teste autorizado que fala com o banco" in saida, saida[-500:])
        (raiz / integracao).write_text('namespace Loja.Svc.IntegrationTests;\npublic class AbrirPedidoNumeroTests\n{\n'
                                       '    void Configurar(DbContextOptionsBuilder o) => o.UseInMemoryDatabase("x");\n'
                                       '    [Trait("Criterio", "C1")]\n    public void ReaproveitaNoBanco() { }\n}\n',
                                       encoding="utf-8")
        codigo, saida = validar(causa + f"\n## Arquivos autorizados\n- `{h}`\n- `{teste}`\n- `{integracao}`\n" + criterio_c7)
        checar("C7: provedor em memória do EF não é banco real, nem na pasta de integração", codigo == 8 and "BANCO REAL" in saida,
               saida[-400:])
        (raiz / integracao).unlink()
        codigo, saida = validar(so_mock + "\n## Testes que exigem infraestrutura\n- NÃO EXECUTADO — C1: sem Postgres no "
                                "ambiente do agente; decisão: Fulana, 10/12\n")
        checar("C7: NÃO EXECUTADO declarado para o critério passa, com ATENÇÃO no relatório",
               codigo == 3 and "ATENÇÃO — C1 fechado SEM banco real" in saida, saida[-500:])
        sem_persistencia = so_mock.replace("o retry do catch nunca roda; 23505 em IX_Pedidos_Numero", "total somado errado") \
            .replace("sem violar o índice único IX_Pedidos_Numero", "com o total certo")
        codigo, saida = validar(sem_persistencia)
        checar("C7: bugfix que não toca persistência não exige banco real", codigo == 3 and "BANCO REAL" not in saida,
               saida[-400:])
        codigo, saida = validar(so_mock.replace("tipo: bugfix", "tipo: feature"))
        checar("C7: só vale para bugfix", codigo == 3 and "BANCO REAL" not in saida, saida[-400:])
        (raiz / teste).write_text("namespace Loja.Svc.Tests;\npublic class AbrirPedidoHandlerTests { }\n", encoding="utf-8")

        # Escopo: arquivo alterado fora da lista de todo trabalho aprovado para antes de tudo (saída 7)
        intruso = raiz / "source/Loja.Svc.Api/Intruso.cs"
        intruso.write_text("namespace Loja.Svc.Api;\npublic class Intruso { }\n", encoding="utf-8")
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n")
        checar("escopo: arquivo alterado fora da lista sai 7, antes de contar rodada",
               codigo == 7 and "source/Loja.Svc.Api/Intruso.cs" in saida
               and not (raiz / ".harness/trabalhos/t.rodadas.json").exists(), saida[-300:])
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n\n## Alterações alheias\n"
                                "- `source/Loja.Svc.Api/Intruso.cs` — do humano, anterior ao trabalho\n")
        checar("escopo: declarado em Alterações alheias segue a cascata", codigo == 3, saida[-300:])
        (raiz / ".harness/trabalhos/outro.md").write_text(
            "veredito: aprovado\n\n## Arquivos autorizados\n- `source/Loja.Svc.Api/Intruso.cs`\n", encoding="utf-8")
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n")
        checar("escopo: arquivo de outro trabalho aprovado não acusa", codigo == 3, saida[-300:])
        (raiz / ".harness/trabalhos/outro.md").write_text(
            "veredito: pendente\n\n## Arquivos autorizados\n- `source/Loja.Svc.Api/Intruso.cs`\n", encoding="utf-8")
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n")
        checar("escopo: trabalho só pendente não autoriza", codigo == 7, saida[-300:])
        (raiz / ".harness/trabalhos/outro.md").write_text(
            "veredito: concluido\n\n## Arquivos autorizados\n- `source/Loja.Svc.Api/Intruso.cs`\n", encoding="utf-8")
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n")
        checar("escopo: trabalho concluído sem commit ainda autoriza os arquivos dele", codigo == 3, saida[-300:])
        (raiz / ".harness/trabalhos/outro.md").write_text(
            "veredito: cancelado\n\n## Arquivos autorizados\n- `source/Loja.Svc.Api/Intruso.cs`\n", encoding="utf-8")
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n")
        checar("escopo: trabalho cancelado não autoriza", codigo == 7, saida[-300:])
        intruso.unlink()
        (raiz / ".harness/trabalhos/outro.md").unlink()
        # Ambiente quebrado (aqui: nenhuma .sln na raiz) sai com 5 sem gastar rodada do teto.
        v.checar_ambiente = checar_ambiente_real
        codigo, saida = validar(f"## Arquivos autorizados\n- `{h}`\n")
        checar("ambiente quebrado sai com 5 antes de contar rodada",
               codigo == 5 and ("soluções na raiz" in saida or "não encontrado no PATH" in saida)
               and not (raiz / ".harness/trabalhos/t.rodadas.json").exists(), saida[-300:])
        v.checar_ambiente = lambda *a, **k: None
        caminho_original = os.environ.get("PATH", "")
        os.environ["PATH"] = ""
        try:
            v._git_lista(raiz, "ls-files")
            sem_git = "sem erro"
        except v.Ambiente as exc:
            sem_git = str(exc)
        finally:
            os.environ["PATH"] = caminho_original
        checar("sem git no PATH a saída é de ambiente, não traceback", "git não encontrado" in sem_git, sem_git)
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


TRX_FALHA = ('<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results>'
             '<UnitTestResult testName="Loja.Tests.Pedidos.AbrirPedidoHandlerTests.Abre" outcome="Failed"><Output>'
             '<ErrorInfo><Message>Assert.Equal() Failure: esperado 2, recebido 1</Message><StackTrace>'
             'at Loja.Tests.Pedidos.AbrirPedidoHandlerTests.Abre() in {arquivo}:line 6</StackTrace></ErrorInfo></Output>'
             '</UnitTestResult><UnitTestResult testName="Loja.Tests.Pedidos.AbrirPedidoHandlerTests.Fecha" '
             'outcome="Passed"/></Results></TestRun>')


def direcionados() -> None:
    print("\n=== testes direcionados antes da bateria completa")
    import argparse
    import io
    from contextlib import redirect_stdout
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    raiz = Path(tempfile.mkdtemp(prefix="validar-direcionado-"))
    try:
        teste = "tests/Loja.Tests/Pedidos/AbrirPedidoHandlerTests.cs"
        (raiz / teste).parent.mkdir(parents=True)
        (raiz / "tests/Loja.Tests/Loja.Tests.csproj").write_text("<Project />", encoding="utf-8")
        (raiz / teste).write_text("namespace Loja.Tests.Pedidos;\npublic class AbrirPedidoHandlerTests\n{\n"
                                  "    [Xunit.Fact] public void Abre() { }\n    public class Interna { }\n}\n",
                                  encoding="utf-8")
        alvos = v.alvos_dotnet(raiz, [teste])
        projeto = (raiz / "tests/Loja.Tests/Loja.Tests.csproj").resolve()
        checar("alvo: projeto de teste mais próximo e classe qualificada",
               alvos == {projeto: ["Loja.Tests.Pedidos.AbrirPedidoHandlerTests"]}, str(alvos))
        (raiz / "solto").mkdir()
        (raiz / "solto/XTests.cs").write_text("namespace S { public class XTests { } }\n", encoding="utf-8")
        checar("alvo: teste sem .csproj acima não vira alvo", v.alvos_dotnet(raiz, ["solto/XTests.cs"]) == {})
        checar("alvo: arquivo de teste inexistente é ignorado", v.alvos_dotnet(raiz, ["tests/Loja.Tests/Nao.cs"]) == {})
        bloco = "namespace A.B\n{\n    public class C1Tests { }\n}\n"
        checar("alvo: namespace em bloco também qualifica a classe",
               v._estrutura().medir(bloco, "cs")["tipos"][0]["namespace"] == "A.B")
        aninhado = "namespace A\n{\n    namespace B\n    {\n        public class C2Tests { }\n    }\n}\n"
        checar("alvo: namespace aninhado em bloco vira A.B",
               v._estrutura().medir(aninhado, "cs")["tipos"][0]["namespace"] == "A.B")
        estrutura_codigo = v._estrutura()
        medir_original = estrutura_codigo.medir

        def sem_parser(*a, **k):
            raise estrutura_codigo.SemParser("tree-sitter indisponível (simulado)")

        estrutura_codigo.medir = sem_parser
        try:
            classes_regex = v.classes_de_teste(raiz, teste)
        finally:
            estrutura_codigo.medir = medir_original
        checar("alvo: sem tree-sitter, cai na leitura por regex em vez de derrubar o script",
               classes_regex[0] == "Loja.Tests.Pedidos.AbrirPedidoHandlerTests", str(classes_regex))

        comandos = []

        def rodar_falso(comando, cwd):
            comandos.append(comando)
            if "--results-directory" in comando:
                pasta = Path(comando[comando.index("--results-directory") + 1])
                pasta.mkdir(parents=True, exist_ok=True)
                (pasta / "direcionado.trx").write_text(TRX_FALHA.format(arquivo=raiz / teste), encoding="utf-8")
                return 1, "falhou"
            saida_json = next(c.split("=", 1)[1] for c in comando if c.startswith("--outputFile="))
            Path(saida_json).write_text(json.dumps({"numTotalTests": 2, "testResults": []}), encoding="utf-8")
            return 0, "ok"

        v.rodar = rodar_falso
        tmp = raiz / "tmp"
        falhas_d, total_d, descricao = v.testes_direcionados(raiz, "dotnet", [teste], {}, tmp)
        comando = comandos[-1]
        checar("direcionado: dotnet test no projeto, sem cobertura, filtrado pela classe",
               comando[:3] == ["dotnet", "test", str(projeto)] and "--collect" not in comando
               and comando[comando.index("--filter") + 1] == ("FullyQualifiedName~Loja.Tests.Pedidos.AbrirPedidoHandlerTests."
                                                              "|FullyQualifiedName~Loja.Tests.Pedidos.AbrirPedidoHandlerTests+"),
               str(comando))
        checar("direcionado: lê o .trx e aponta o teste reprovado",
               total_d == 2 and len(falhas_d) == 1 and "AbrirPedidoHandlerTests.Abre" in falhas_d[0]["titulo"]
               and falhas_d[0].get("linha") == 6, str(falhas_d))
        checar("direcionado: descreve o alcance", descricao == "1 projeto(s), 1 classe(s)", descricao)
        checar("direcionado: desligável em validacao.json",
               v.testes_direcionados(raiz, "dotnet", [teste], {"testes_direcionados": False}, tmp) is None)
        checar("direcionado: Nx fica com a bateria completa", v.testes_direcionados(raiz, "nx", [teste], {}, tmp) is None)
        checar("direcionado: sem teste na lista, nada a direcionar", v.testes_direcionados(raiz, "dotnet", [], {}, tmp) is None)
        spec_ts = "src/app/pedido.service.spec.ts"
        (raiz / spec_ts).parent.mkdir(parents=True)
        (raiz / spec_ts).write_text("it('x', () => {});\n", encoding="utf-8")
        _, total_js, _ = v.testes_direcionados(raiz, "jest", [spec_ts, teste], {}, tmp)
        checar("direcionado: jest recebe só os specs da lista, por caminho exato",
               comandos[-1][:2] == ["npx", "jest"] and comandos[-1][-2:] == ["--runTestsByPath", spec_ts]
               and teste not in comandos[-1]
               and total_js == 2, str(comandos[-1]))

        # no fluxo: direcionado vermelho para antes da bateria completa; verde segue para ela
        v.detectar_pilha = lambda *a, **k: "dotnet"
        checar_ambiente_real, v.checar_ambiente = v.checar_ambiente, lambda *a, **k: None
        v.build_dotnet = lambda *a, **k: []
        completa = []
        v.testes_dotnet = lambda *a, **k: (completa.append(1), ([], 7, None))[1]
        (raiz / ".harness" / "trabalhos").mkdir(parents=True)
        (raiz / ".harness/trabalhos/t.md").write_text(f"veredito: aprovado\n\n## Arquivos autorizados\n- `{teste}`\n",
                                                     encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=raiz, check=True, **UTF8)
        v.fora_do_escopo = lambda *a, **k: []  # o escopo tem casos próprios em executar_simulado

        def validar() -> tuple[int, str]:
            (raiz / ".harness/trabalhos/t.rodadas.json").unlink(missing_ok=True)
            args = argparse.Namespace(raiz=str(raiz), trabalho="t", unidade="u", nova_unidade=True, meta=None,
                                      sem_cobertura=True, fechamento=False)
            saida = io.StringIO()
            with redirect_stdout(saida):
                codigo = v.executar(args)
            return codigo, saida.getvalue()

        codigo, saida = validar()
        checar("fluxo: teste da lista vermelho sai 2 sem rodar a solução inteira",
               codigo == 2 and not completa and "primeiro os testes da lista passam" in saida, saida[-400:])
        v.testes_direcionados = lambda *a, **k: ([], 3, "1 projeto(s), 1 classe(s)")
        codigo, saida = validar()
        checar("fluxo: teste da lista verde segue para a bateria completa",
               codigo == 0 and completa and "testes direcionados (1 projeto(s), 1 classe(s)): 3, todos passando" in saida
               and "7 teste(s), todos passando" in saida, saida[-400:])

        print("\n=== tempo esgotado, infraestrutura ausente e vermelho alheio (B5, B6, B7)")
        trabalho = raiz / ".harness/trabalhos/t.md"
        base_trabalho = f"veredito: aprovado\n\n## Arquivos autorizados\n- `{teste}`\n"
        sql = ("Loja.Tests.PedidoRepositoryIntegracaoTests.Grava: Microsoft.Data.SqlClient.SqlException : "
               "A network-related or instance-specific error occurred while establishing a connection")
        logica = "Loja.Tests.AbrirPedidoHandlerTests.Aprova: Assert.Equal() Failure: esperado 1, obtido 2"
        original = v.testes_dotnet

        def estoura(*a, **k):
            raise v.TempoEsgotado("tempo esgotado (1800s): dotnet test")
        v.testes_dotnet = estoura
        codigo, saida = validar()
        rodadas = json.loads((raiz / ".harness/trabalhos/t.rodadas.json").read_text(encoding="utf-8"))
        checar("tempo esgotado sai 5, diz que a rodada não conta e a devolve do teto",
               codigo == 5 and "TEMPO ESGOTADO" in saida and "NÃO foi contada" in saida and rodadas == {"u": 0}, saida[-300:] + str(rodadas))

        (raiz / ".harness/validacao.json").write_text('{"timeout_segundos": 7}', encoding="utf-8")
        limite_anterior = v.TIMEOUT
        validar()
        checar("timeout_segundos do validacao.json vira o limite dos comandos", v.TIMEOUT == 7, str(v.TIMEOUT))
        v.TIMEOUT = limite_anterior
        (raiz / ".harness/validacao.json").unlink()

        v.testes_dotnet = lambda *a, **k: ([{"titulo": sql}], 7, None)
        codigo, saida = validar()
        checar("falha de banco ausente vira NÃO EXECUTADO e não reprova",
               codigo == 0 and "NÃO EXECUTADO, exige infraestrutura (1)" in saida and "SqlException" in saida, saida[-400:])
        v.testes_dotnet = lambda *a, **k: ([{"titulo": sql}, {"titulo": logica}], 7, None)
        codigo, saida = validar()
        checar("falha de lógica ao lado da de infraestrutura continua reprovando (2) e lista as duas partes",
               codigo == 2 and "Aprova" in saida and "NÃO EXECUTADO" in saida, saida[-500:])
        v.testes_dotnet = lambda *a, **k: ([{"titulo": "Loja.Tests.Cache.Le: valor inesperado"}], 7, None)
        codigo, _ = validar()
        checar("falha comum sem sinal de infraestrutura reprova", codigo == 2)
        (raiz / ".harness/validacao.json").write_text(
            json.dumps({"exige_infraestrutura": {"testes": ["*Cache.Le"]}}), encoding="utf-8")
        codigo, saida = validar()
        checar("nome declarado em validacao.json (com curinga) também é infraestrutura", codigo == 0
               and "NÃO EXECUTADO" in saida, saida[-300:])
        (raiz / ".harness/validacao.json").write_text(
            json.dumps({"exige_infraestrutura": {"sinais_padrao": False}}), encoding="utf-8")
        v.testes_dotnet = lambda *a, **k: ([{"titulo": sql}], 7, None)
        codigo, _ = validar()
        checar("sinais_padrao=false desliga os sinais embutidos", codigo == 2)
        (raiz / ".harness/validacao.json").unlink()

        trabalho.write_text(base_trabalho + "\n## Testes que exigem infraestrutura\n- `PedidoRepositoryIntegracaoTests` — banco real\n",
                            encoding="utf-8")
        v.testes_dotnet = lambda *a, **k: ([{"titulo": "Loja.Tests.PedidoRepositoryIntegracaoTests.Le: falhou"}], 7, None)
        codigo, saida = validar()
        checar("seção do trabalho sem decisão não vale", codigo == 2 and "ignorado, sem decisão" in saida, saida[-300:])
        trabalho.write_text(base_trabalho + "\n## Testes que exigem infraestrutura\n"
                            "- `PedidoRepositoryIntegracaoTests` — banco real — decisão: Walter 2026-11-12\n", encoding="utf-8")
        codigo, saida = validar()
        checar("seção do trabalho com decisão vale", codigo == 0 and "NÃO EXECUTADO" in saida, saida[-300:])

        alheio = ("Loja.Tests.Fiscal.CalculaImposto: Expected 10 but was 12")
        v.testes_dotnet = lambda *a, **k: ([{"titulo": alheio}], 7, None)
        trabalho.write_text(base_trabalho, encoding="utf-8")
        codigo, _ = validar()
        checar("vermelho de outro trabalho, sem declaração, reprova a unidade", codigo == 2)
        trabalho.write_text(base_trabalho + "\n## Vermelho alheio\n- `Loja.Tests.Fiscal.CalculaImposto` — falha idêntica no HEAD "
                            'a1b2c3d: "Expected 10 but was 12" — decisão: Walter 2026-11-12\n', encoding="utf-8")
        codigo, saida = validar()
        checar("vermelho alheio declarado, com evidência e decisão, não reprova e aparece na saída",
               codigo == 0 and "vermelho alheio declarado" in saida and "CalculaImposto" in saida, saida[-300:])
        v.testes_dotnet = lambda *a, **k: ([{"titulo": "Loja.Tests.Fiscal.CalculaImposto: Expected 10 but was 99"}], 7, None)
        codigo, _ = validar()
        checar("se a falha mudou em relação à declarada, deixa de ser alheia", codigo == 2)
        trabalho.write_text(base_trabalho + "\n## Vermelho alheio\n- `Loja.Tests.Fiscal.CalculaImposto` — já estava vermelho\n",
                            encoding="utf-8")
        v.testes_dotnet = lambda *a, **k: ([{"titulo": alheio}], 7, None)
        codigo, saida = validar()
        checar("vermelho alheio sem decisão e sem evidência de HEAD não vale",
               codigo == 2 and "vermelho alheio ignorado" in saida, saida[-300:])
        v.testes_dotnet = original
        trabalho.write_text(base_trabalho, encoding="utf-8")
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


def detectores_do_agregado(rc) -> None:
    """C4/C5 (CL-573): o catch que nunca roda porque o handler base do agregado engole a exceção, e o teste que faz o
    mediator lançar o que a implementação real nunca lança — com a família de formas de cada um."""
    acha = lambda texto, detector, caminho="src/App/Servico.cs": rc.detectar(texto, caminho, detector)
    metodo = "public class S(IMediator _mediator, ILogger<S> _logger) {{ async Task F(string c, CancellationToken ct) {{ {} }} }}"
    positivos = {
        "when com a exceção do provedor": "try { await _mediator.Send(new GravarPedidoAggregate(), ct); } "
                                          "catch (DbUpdateException ex) when (ex.InnerException is PostgresException) { }",
        "catch (Exception) when … is DbUpdateConcurrencyException": "try { await _mediator.Send(new GravarPedidoAggregate(), ct); } "
                                                                    "catch (Exception ex) when (ex is DbUpdateConcurrencyException) { }",
        "agregado em variável, ConfigureAwait e log no try": "var agregado = new GravarPedidoAggregate(); try { "
                                                             "_logger.LogInformation(\"x\"); await _mediator.Send(agregado, ct)"
                                                             ".ConfigureAwait(false); } catch (DbUpdateException) { }",
        "resultado atribuído e return": "try { var r = await _mediator.Send(new GravarPedidoAggregate(), ct); return; } "
                                        "catch (SqlException) { }",
        "sufixo em português e ISender": "try { await _sender.Send(new GravarPedidoAgregado(), ct); } catch (DbUpdateException) { }",
    }
    for nome, corpo in positivos.items():
        checar(f"catch-morto-em-agregado acusa: {nome}", len(acha(metodo.format(corpo), "catch-morto-em-agregado")) == 1,
               str(acha(metodo.format(corpo), "catch-morto-em-agregado")))
    negativos = {
        "SaveChanges no try": "try { await _db.SaveChangesAsync(ct); await _mediator.Send(new GravarPedidoAggregate(), ct); } "
                              "catch (DbUpdateException) { }",
        "if no try": "try { var r = await _mediator.Send(new GravarPedidoAggregate(), ct); if (r is null) Falhar(); } "
                     "catch (DbUpdateException) { }",
        "catch de outra exceção": "try { await _mediator.Send(new GravarPedidoAggregate(), ct); } catch (TimeoutException) { }",
        "mensagem que não é agregado": "try { await _mediator.Send(new GravarPedidoCommand(), ct); } catch (DbUpdateException) { }",
    }
    for nome, corpo in negativos.items():
        checar(f"catch-morto-em-agregado ignora: {nome}", acha(metodo.format(corpo), "catch-morto-em-agregado") == [],
               str(acha(metodo.format(corpo), "catch-morto-em-agregado")))
    checar("catch-morto-em-agregado: sufixo do agregado vem de validacao.json → regras → agregado_sufixos",
           rc.detectar(metodo.format("try { await _mediator.Send(new GravarPedidoCmd(), ct); } catch (DbUpdateException) { }"),
                       "src/App/S.cs", "catch-morto-em-agregado",
                       rc.config_regras({"regras": {"agregado_sufixos": ["Cmd"]}})) != [])

    teste = "public class PedidoTests {{ [Fact] public async Task F() {{ {} }} }}"
    lancadores = {
        "Moq SetupSequence com ThrowsAsync": "_m.SetupSequence(m => m.Send(It.IsAny<GravarPedidoAggregate>(), default))"
                                             ".ThrowsAsync(new DbUpdateException()).ReturnsAsync(new Pedido());",
        "Moq It.Is e Throws<T>": "_m.Setup(m => m.Send(It.Is<GravarPedidoAggregate>(a => a.C == 1), default)).Throws<DbUpdateException>();",
        "Moq Returns(Task.FromException)": "_m.Setup(m => m.Send(It.IsAny<GravarPedidoAggregate>(), default))"
                                           ".Returns(Task.FromException<Pedido>(new DbUpdateException()));",
        "NSubstitute Arg.Any com Throws": "_s.Send(Arg.Any<GravarPedidoAggregate>(), Arg.Any<CancellationToken>()).Throws(new DbUpdateException());",
        "NSubstitute When…Do(throw)": "_s.When(x => x.Send(Arg.Any<GravarPedidoAggregate>(), default)).Do(_ => throw new DbUpdateException());",
        "FakeItEasy A<…>._": "A.CallTo(() => _f.Send(A<GravarPedidoAggregate>._, A<CancellationToken>._)).Throws(new DbUpdateException());",
        "agregado em variável do teste": "var agregado = new GravarPedidoAggregate(); _m.Setup(m => m.Send(agregado, default))"
                                         ".ThrowsAsync(new DbUpdateException());",
    }
    for nome, corpo in lancadores.items():
        checar(f"mock-agregado-lanca acusa: {nome}",
               len(acha(teste.format(corpo), "mock-agregado-lanca", "tests/Loja.Tests/PedidoTests.cs")) == 1,
               str(acha(teste.format(corpo), "mock-agregado-lanca", "tests/Loja.Tests/PedidoTests.cs")))
    checar("mock-agregado-lanca: só lê arquivo de teste; catch-morto-em-agregado, só produção",
           acha(teste.format(lancadores["FakeItEasy A<…>._"]), "mock-agregado-lanca") == []
           and acha(metodo.format(positivos["resultado atribuído e return"]), "catch-morto-em-agregado",
                    "tests/Loja.Tests/ServicoTests.cs") == [])


def estado_em_memoria(rc) -> None:
    """2.16: processo, fila ou estado só na memória — o gerenciador de processos que some no restart — com a família de
    formas e as formas parecidas que não são estado de processo (cache por tipo, GetOrAdd, tabela constante, local)."""
    cfg = {**rc.config_regras(None), "_fatos": {"singletons": ["GerenciadorDeProcessos"]}}
    acha = lambda codigo, caminho="src/App/A.cs": rc.detectar(codigo, caminho, "estado-em-memoria", cfg)
    positivos = {
        "singleton registrado com ConcurrentDictionary mutado": (
            "public sealed class GerenciadorDeProcessos : IGerenciadorDeProcessos { private readonly ConcurrentDictionary"
            "<Guid, EstadoDoProcesso> _processos = new(); public void Iniciar(Guid id) => _processos[id] = new(); }", 1),
        "serviço hospedado com fila e contador por chave": (
            "public sealed class Orquestrador : BackgroundService { private readonly Channel<Pedido> _fila = "
            "Channel.CreateUnbounded<Pedido>(); private readonly Dictionary<Guid, int> _tentativas = new(); "
            "protected override async Task ExecuteAsync(CancellationToken ct) { await foreach (var p in "
            "_fila.Reader.ReadAllAsync(ct)) { _tentativas[p.Id]++; } } }", 2),
        "campo static mutado": ("public static class Pendentes { private static readonly List<string> Itens = new(); "
                                "public static void Marcar(string x) => Itens.Add(x); }", 1),
        "Channel registrado como singleton": ("public static class Modulo { public static IServiceCollection AddFila("
                                              "this IServiceCollection s) => s.AddSingleton(Channel.CreateBounded<Pedido>(100)); }", 1),
        "BlockingCollection em campo": ("public sealed class Fila { private readonly BlockingCollection<Pedido> _itens = new(); }", 1),
        "EF Core InMemory fora de teste": ("public static class Dependencias { public static void Configurar(IServiceCollection s) "
                                           "=> s.AddDbContext<Ctx>(o => o.UseInMemoryDatabase(\"x\")); }", 1),
        "MassTransit: outbox, saga e transporte em memória": (
            "public static class M { public static void C(IServiceCollection s) => s.AddMassTransit(x => { x.AddInMemoryOutbox(); "
            "x.AddSagaStateMachine<PedidoSaga, PedidoEstado>().InMemoryRepository(); x.UsingInMemory((c, b) => "
            "b.ConfigureEndpoints(c)); }); }", 3),
        "Hangfire em memória": ("public static class H { public static void C(IServiceCollection s) => "
                                "s.AddHangfire(c => c.UseInMemoryStorage()); }", 1),
        "new InMemorySagaRepository": ("public class X { private readonly ISagaRepository<E> _r = new InMemorySagaRepository<E>(); }", 1),
    }
    for nome, (codigo, quantos) in positivos.items():
        checar(f"estado-em-memoria acusa: {nome}", len(acha(codigo)) == quantos, str(acha(codigo)))
    negativos = {
        "Channel local no método (pipeline da própria chamada)": (
            "public class P { public async Task F(CancellationToken ct) { var c = Channel.CreateBounded<int>(10); "
            "await c.Writer.WriteAsync(1, ct); } }"),
        "cache por tipo (reflexão)": ("public static class Cache { private static readonly ConcurrentDictionary<Type, PropertyInfo[]> "
                                      "_p = new(); public static PropertyInfo[] Obter(Type t) { _p.TryAdd(t, t.GetProperties()); "
                                      "return _p[t]; } }"),
        "cache com GetOrAdd": ("public sealed class GerenciadorDeProcessos { private readonly ConcurrentDictionary<string, Regex> "
                               "_r = new(); public Regex Obter(string p) => _r.GetOrAdd(p, x => new Regex(x)); }"),
        "tabela constante static": ("public static class Mapa { private static readonly Dictionary<string, string> Codigos = "
                                    "new() { [\"a\"] = \"b\" }; public static string Obter(string c) => Codigos[c]; }"),
        "classe scoped com lista mutada": ("public class Servico { private readonly List<string> _erros = new(); "
                                           "public void Validar() => _erros.Add(\"x\"); }"),
        "preenchido só no construtor": ("public sealed class GerenciadorDeProcessos { private readonly Dictionary<string, int> _m = "
                                        "new(); public GerenciadorDeProcessos() { _m[\"a\"] = 1; } public int Obter(string c) => _m[c]; }"),
        "serviço hospedado sem coleção": ("public sealed class W : BackgroundService { private int _n; protected override Task "
                                          "ExecuteAsync(CancellationToken ct) { _n++; return Task.CompletedTask; } }"),
    }
    for nome, codigo in negativos.items():
        checar(f"estado-em-memoria ignora: {nome}", acha(codigo) == [], str(acha(codigo)))
    checar("estado-em-memoria: teste (InMemory, fila) é isento",
           acha(positivos["EF Core InMemory fora de teste"][0], "tests/App.Tests/DependenciasTests.cs") == [])
    checar("estado-em-memoria: singleton só conta com o registro (fato do repositório)",
           rc.detectar(positivos["singleton registrado com ConcurrentDictionary mutado"][0], "src/App/A.cs",
                       "estado-em-memoria", {**rc.config_regras(None), "_fatos": {}}) == [])
    checar("fatos: implementação registrada (genérico, um tipo, hospedado e typeof)",
           [rc._implementacao_registrada(x) for x in ("AddSingleton<IGerenciador, Gerenciador>", "AddSingleton<Relogio>",
                                                       "AddHostedService<Ns.Orquestrador>",
                                                       "AddSingleton(typeof(IFila), typeof(Infra.FilaEmMemoria")]
           == ["Gerenciador", "Relogio", "Orquestrador", "FilaEmMemoria"])
    soltos = {
        "_ = Task.Run": "class A { void F() { _ = Task.Run(async () => await X()); } }",
        "Task.Factory.StartNew": "class A { void F() { Task.Factory.StartNew(() => X()); } }",
        "ThreadPool.QueueUserWorkItem": "class A { void F() { ThreadPool.QueueUserWorkItem(_ => X()); } }",
        "Task.Run<T> descartado": "class A { void F() { _ = Task.Run<int>(() => 1); } }",
    }
    for nome, codigo in soltos.items():
        checar(f"fire-and-forget acusa: {nome}", len(rc.detectar(codigo, "src/App/A.cs", "fire-and-forget")) == 1,
               str(rc.detectar(codigo, "src/App/A.cs", "fire-and-forget")))
    checar("hora-local acusa DateTime.Today (data local do servidor)",
           len(rc.detectar("class A { bool F() => DateTime.Today > DateTime.UtcNow; }", "a.cs", "hora-local")) == 1)


def verificar_e_gravar(rc) -> None:
    """2.17: escrita que depende de leitura em dois passos (inserir se não existe, get-or-create, numerar pela contagem)
    — a família que duas requisições ao mesmo tempo quebram (provado no PostgreSQL 16: 9 linhas para a mesma chave sem
    índice único) — e as formas parecidas que não são corrida: coleção em memória, guarda de não encontrado, alvos
    diferentes, violação tratada, comando atômico no método, semeadura, gravação antes da leitura e teste."""
    acha = lambda codigo, caminho: rc.detectar(codigo, caminho, "verificar-e-gravar")
    positivos = {
        "Any com predicado antes de Add no mesmo DbSet": ("src/App/Clientes/CriarClienteHandler.cs",
            "public sealed class CriarClienteHandler(LojaDbContext contexto)\n{\n    public async Task<bool> Handle(string doc, "
            "CancellationToken ct)\n    {\n        if (await contexto.Clientes.AnyAsync(c => c.Documento == doc, ct)) return false;\n"
            "        contexto.Clientes.Add(new Cliente(doc));\n        await contexto.SaveChangesAsync(ct);\n"
            "        return true;\n    }\n}", 6),
        "get-or-create no repositório (FirstOrDefault e Add dentro do if)": ("src/App/Basket/BasketService.cs",
            "public class BasketService\n{\n    private readonly IRepository<Basket> _basketRepository;\n"
            "    public async Task<Basket> AddItemToBasket(string username, int id)\n    {\n"
            "        var basket = await _basketRepository.FirstOrDefaultAsync(new BasketWithItemsSpecification(username));\n"
            "        if (basket == null)\n        {\n            basket = new Basket(username);\n"
            "            await _basketRepository.AddAsync(basket);\n        }\n        basket.AddItem(id);\n"
            "        return basket;\n    }\n}", 10),
        "FirstOrDefault com else que soma": ("src/App/Saldos/SomarSaldo.cs",
            "public sealed class SomarSaldo(LojaDbContext _db)\n{\n    public async Task Executar(Guid id, int valor, "
            "CancellationToken ct)\n    {\n        var s = await _db.Saldos.FirstOrDefaultAsync(x => x.ClienteId == id, ct);\n"
            "        if (s is null) _db.Saldos.Add(new Saldo(id, valor)); else s.Somar(valor);\n"
            "        await _db.SaveChangesAsync(ct);\n    }\n}", 6),
        "Existe no repositório e Adicionar": ("src/App/Clientes/CadastrarClienteHandler.cs",
            "public sealed class CadastrarClienteHandler(IClienteRepository _clientes)\n{\n    public async Task Handle(string doc, "
            "CancellationToken ct)\n    {\n        if (await _clientes.ExisteAsync(doc, ct)) throw new RegraDeNegocioException(\"já existe\");\n"
            "        await _clientes.AdicionarAsync(Cliente.Criar(doc), ct);\n    }\n}", 6),
        "Count para numerar": ("src/App/Pedidos/NumerarPedido.cs",
            "public sealed class NumerarPedido(LojaDbContext db)\n{\n    public async Task Executar(Guid id, CancellationToken ct)\n"
            "    {\n        var n = await db.Pedidos.CountAsync(p => p.ClienteId == id, ct);\n"
            "        db.Pedidos.Add(new Pedido(id, n + 1));\n    }\n}", 6),
        "Set<T>() com Find e Add dentro do if": ("src/App/Estoques/Repor.cs",
            "public sealed class Repor(LojaDbContext contexto)\n{\n    public async Task Executar(Guid produtoId, CancellationToken ct)\n"
            "    {\n        var estoque = await contexto.Set<Estoque>().FindAsync([produtoId], ct);\n        if (estoque is null)\n"
            "        {\n            contexto.Set<Estoque>().Add(new Estoque(produtoId));\n        }\n    }\n}", 8),
    }
    for nome, (caminho, codigo, linha) in positivos.items():
        achados = acha(codigo, caminho)
        checar(f"verificar-e-gravar acusa: {nome}", [a[0] for a in achados] == [linha]
               and "verificar e gravar sem comando atômico" in achados[0][1], str(achados))
    corpo_any = ("    public async Task<bool> Handle(string doc, CancellationToken ct)\n    {\n"
                 "        if (await contexto.Clientes.AnyAsync(c => c.Documento == doc, ct)) return false;\n"
                 "        contexto.Clientes.Add(new Cliente(doc));\n")
    negativos = {
        "lista local em memória": ("src/App/Itens/Juntar.cs",
            "public sealed class Juntar { public void Executar(Item item) { var itens = new List<Item>(); "
            "if (!itens.Any(i => i.Id == item.Id)) itens.Add(item); } }"),
        "campo List na classe": ("src/App/Nomes/Registro.cs",
            "public sealed class Registro { private readonly List<string> _nomes = []; public void Registrar(string n) "
            "{ if (!_nomes.Any(x => x == n)) _nomes.Add(n); } }"),
        "guarda de não encontrado e Add de outro objeto": ("src/App/Pedidos/DuplicarPedido.cs",
            "public sealed class DuplicarPedido(IPedidoRepository _pedidos) { public async Task<bool> Executar(Guid id, "
            "CancellationToken ct) { var pedido = await _pedidos.ObterPorIdAsync(id, ct); if (pedido is null) return false; "
            "_pedidos.Adicionar(pedido.Duplicar()); return true; } }"),
        "verificação e gravação em alvos diferentes": ("src/App/Pedidos/AbrirPedido.cs",
            "public sealed class AbrirPedido(LojaDbContext _db) { public async Task Executar(Guid clienteId, CancellationToken ct) "
            "{ if (!await _db.Clientes.AnyAsync(c => c.Id == clienteId, ct)) return; _db.Pedidos.Add(Pedido.Abrir(clienteId)); } }"),
        "violação de unicidade tratada (23505)": ("src/App/Clientes/CriarCliente.cs",
            "public sealed class CriarCliente(LojaDbContext contexto)\n{\n" + corpo_any +
            "        try { await contexto.SaveChangesAsync(ct); }\n        catch (DbUpdateException ex) when (ex.InnerException is "
            "PostgresException { SqlState: \"23505\" }) { return false; }\n        return true;\n    }\n}"),
        "comando atômico no mesmo método (ON CONFLICT)": ("src/App/Clientes/CriarCliente.cs",
            "public sealed class CriarCliente(LojaDbContext contexto)\n{\n" + corpo_any +
            "        await contexto.Database.ExecuteSqlAsync($\"INSERT INTO \\\"Clientes\\\" (\\\"Documento\\\") VALUES ({doc}) "
            "ON CONFLICT (\\\"Documento\\\") DO NOTHING\", ct);\n        return true;\n    }\n}"),
        "transação serializável": ("src/App/Clientes/CriarCliente.cs",
            "public sealed class CriarCliente(LojaDbContext contexto)\n{\n" + corpo_any.replace(
                "    {\n", "    {\n        await using var t = await contexto.Database.BeginTransactionAsync("
                "IsolationLevel.Serializable, ct);\n", 1) + "        return true;\n    }\n}"),
        "semeadura (Any sem predicado)": ("src/App/Infra/Dados.cs",
            "public sealed class Dados(LojaDbContext db) { public async Task GarantirAdmin(CancellationToken ct) "
            "{ if (!await db.Usuarios.AnyAsync(ct)) db.Usuarios.Add(new Usuario(\"admin\")); } }"),
        "gravação antes da contagem": ("src/App/Itens/Ordem.cs",
            "public sealed class Ordem(LojaDbContext db) { public async Task<int> Executar(Item item, CancellationToken ct) "
            "{ db.Itens.Add(item); return await db.Itens.CountAsync(i => i.Grupo == item.Grupo, ct); } }"),
        "arquivo de teste": ("tests/App.Tests/CriarClienteTests.cs",
            "public sealed class CriarClienteTests(LojaDbContext contexto)\n{\n" + corpo_any + "        return true;\n    }\n}"),
    }
    for nome, (caminho, codigo) in negativos.items():
        checar(f"verificar-e-gravar ignora: {nome}", acha(codigo, caminho) == [], str(acha(codigo, caminho)))


def borda_e_telemetria(rc) -> None:
    """2.18: ordem do pipeline (provada no TestServer do ASP.NET Core 10: limite ignorado antes do UseRouting, partição
    por usuário antes da autenticação, perfil de outro usuário servido pelo cache entre autenticação e autorização, 499
    no lugar de 504), rejeição 503 do limitador e ActivitySource/Meter criados por instância (1000 criações = 1000
    registradas depois do GC)."""
    acha = lambda codigo, caminho="src/Api/Program.cs", detector="pipeline-fora-de-ordem", cfg=None: \
        rc.detectar(codigo, caminho, detector, cfg)
    certo = ("var app = builder.Build();\napp.UseForwardedHeaders();\napp.UseExceptionHandler();\napp.UseHsts();\n"
             "app.UseHttpsRedirection();\napp.UseRouting();\napp.UseCors();\napp.UseAuthentication();\napp.UseAuthorization();\n"
             "app.UseRateLimiter();\napp.UseRequestTimeouts();\napp.UseOutputCache();\n"
             "app.MapGet(\"/\", () => \"oi\").RequireRateLimiting(\"fixo\");\napp.Run();\n")
    positivos = {
        "UseAuthorization antes de UseAuthentication": (
            "var app = builder.Build();\napp.UseAuthorization();\napp.UseAuthentication();\n", 2, "UseAuthentication"),
        "cache de saída entre autenticação e autorização": (
            "var app = builder.Build();\napp.UseAuthentication();\napp.UseOutputCache();\napp.UseAuthorization();\n", 3,
            "sem passar pela autorização"),
        "limitador antes do UseRouting explícito com política por endpoint": (
            "var app = builder.Build();\napp.UseRateLimiter();\napp.UseRouting();\n"
            "app.MapGet(\"/\", () => 1).RequireRateLimiting(\"fixo\");\n", 2, "o limite não vale"),
        "limitador por usuário antes da autenticação": (
            "builder.Services.AddRateLimiter(o => o.GlobalLimiter = PartitionedRateLimiter.Create<HttpContext, string>(c =>\n"
            "    RateLimitPartition.GetFixedWindowLimiter(c.User.Identity?.Name ?? \"anonimo\", _ => new() { PermitLimit = 2 })));\n"
            "var app = builder.Build();\napp.UseRateLimiter();\napp.UseAuthentication();\n", 4, "mesma partição"),
        "tempo limite antes do tratamento de exceção (499 no lugar de 504)": (
            "var app = builder.Build();\napp.UseRequestTimeouts();\napp.UseExceptionHandler();\n", 2, "499"),
        "UseForwardedHeaders depois do UseHsts": (
            "var app = builder.Build();\napp.UseHsts();\napp.UseForwardedHeaders();\n", 2, "erram o esquema"),
        "UseAuthorization depois do UseEndpoints (Startup)": (
            "public class Startup\n{\n    public void Configure(IApplicationBuilder app)\n    {\n        app.UseRouting();\n"
            "        app.UseEndpoints(e => e.MapControllers());\n        app.UseAuthorization();\n    }\n}", 6, "rota casada"),
        "CORS depois da autenticação num método de extensão": (
            "public static class Pipeline\n{\n    public static IApplicationBuilder UsePipeline(this IApplicationBuilder app)\n"
            "    {\n        app.UseAuthentication();\n        app.UseCors();\n        return app;\n    }\n}", 5, "preflight"),
    }
    for nome, (codigo, linha, trecho) in positivos.items():
        achados = acha(codigo)
        checar(f"pipeline-fora-de-ordem acusa: {nome}", [a[0] for a in achados] == [linha] and trecho in achados[0][1],
               str(achados))
    com_fato = "var app = builder.Build();\napp.UseRateLimiter();\napp.UseRouting();\n"
    checar("pipeline-fora-de-ordem: política por endpoint em outro arquivo vem do fato do repositório",
           acha(com_fato) == [] and len(acha(com_fato, cfg={"_fatos": {"limite_por_endpoint": True}})) == 1,
           str(acha(com_fato, cfg={"_fatos": {"limite_por_endpoint": True}})))
    variantes = ("#if NEVER\n#elif PRIMEIRO\napp.UseAuthorization();\n#elif SEGUNDO\napp.UseAuthentication();\n"
                 "app.UseAuthorization();\n#elif TERCEIRO\napp.UseAuthorization();\napp.UseAuthentication();\n#endif\n")
    checar("pipeline-fora-de-ordem: ramos do mesmo #if se excluem; o ramo errado ainda é acusado",
           [a[0] for a in acha(variantes)] == [8], str(acha(variantes)))
    negativos = {
        "ordem da Microsoft": certo,
        "só limitador global por IP antes do roteamento e da autenticação": (
            "builder.Services.AddRateLimiter(o => o.GlobalLimiter = PartitionedRateLimiter.Create<HttpContext, string>(c =>\n"
            "    RateLimitPartition.GetFixedWindowLimiter(c.Connection.RemoteIpAddress!.ToString(), _ => new() { PermitLimit = 9 })));\n"
            "var app = builder.Build();\napp.UseRateLimiter();\napp.UseRouting();\napp.UseAuthentication();\napp.UseAuthorization();\n"),
        "roteamento implícito (sem UseRouting) com política por endpoint": (
            "var app = builder.Build();\napp.UseRateLimiter();\napp.MapGet(\"/\", () => 1).RequireRateLimiting(\"fixo\");\n"),
        "ramo do UseWhen é outro pipeline": (
            "public static class P { public static WebApplication Use(this WebApplication app) { app.UseAuthentication(); "
            "app.UseWhen(c => true, b => b.UseCors()); app.UseAuthorization(); return app; } }"),
        "métodos diferentes não provam ordem": (
            "public static class P { public static void A(IApplicationBuilder app) => app.UseAuthorization(); "
            "public static void B(IApplicationBuilder app) => app.UseAuthentication(); }"),
        "exceção em ramo de ambiente antes do resto": (
            "var app = builder.Build();\nif (app.Environment.IsDevelopment()) app.UseDeveloperExceptionPage();\n"
            "else { app.UseExceptionHandler(\"/Erro\"); app.UseHsts(); }\napp.UseHttpsRedirection();\napp.UseAuthentication();\n"
            "app.UseAuthorization();\n"),
        "arquivo de teste (TestServer monta o pipeline que quiser)": certo.replace(
            "app.UseAuthentication();\napp.UseAuthorization();", "app.UseAuthorization();\napp.UseAuthentication();"),
    }
    for nome, codigo in negativos.items():
        caminho = "tests/Api.Tests/PipelineTests.cs" if nome.startswith("arquivo de teste") else "src/Api/Program.cs"
        checar(f"pipeline-fora-de-ordem ignora: {nome}", acha(codigo, caminho) == [], str(acha(codigo, caminho)))

    limitador = lambda codigo: acha(codigo, "src/Api/Program.cs", "limitador-sem-429")
    janela = "builder.Services.AddRateLimiter(o => o.AddFixedWindowLimiter(\"fixo\", f => { f.PermitLimit = 2; }));"
    checar("limitador-sem-429: janela fixa sem RejectionStatusCode (sai 503)",
           len(limitador(janela)) == 1 and "503" in limitador(janela)[0][1], str(limitador(janela)))
    checar("limitador-sem-429: limitador global de balde de tokens também", len(limitador(
        "builder.Services.AddRateLimiter(o => o.GlobalLimiter = PartitionedRateLimiter.Create<HttpContext, string>(c => "
        "RateLimitPartition.GetTokenBucketLimiter(\"x\", _ => new() { TokenLimit = 5 })));")) == 1)
    for nome, codigo in {
        "RejectionStatusCode = 429": "builder.Services.AddRateLimiter(o => { o.RejectionStatusCode = "
                                     "StatusCodes.Status429TooManyRequests; o.AddFixedWindowLimiter(\"f\", f => f.PermitLimit = 2); });",
        "OnRejected que põe 429": "builder.Services.AddRateLimiter(o => { o.OnRejected = (c, _) => { c.HttpContext.Response.StatusCode "
                                  "= 429; return ValueTask.CompletedTask; }; o.AddSlidingWindowLimiter(\"s\", f => f.PermitLimit = 2); });",
        "só limitador de concorrência (503 é capacidade do servidor)":
            "builder.Services.AddRateLimiter(o => o.AddConcurrencyLimiter(\"c\", f => f.PermitLimit = 2));",
        "opções em método (configuradas em outro lugar)": "builder.Services.AddRateLimiter(ConfigurarLimites);",
    }.items():
        checar(f"limitador-sem-429 ignora: {nome}", limitador(codigo) == [], str(limitador(codigo)))

    telemetria = lambda codigo, caminho="src/App/Pedidos/AprovarPedidoHandler.cs", fatos=None: acha(
        codigo, caminho, "telemetria-por-instancia", {"_fatos": fatos or {}})
    usings = "using System.Diagnostics;\nusing System.Diagnostics.Metrics;\n"
    for nome, (codigo, linha) in {
        "campo de instância em handler com escopo": (usings + "public sealed class AprovarPedidoHandler\n{\n"
                                                     "    private readonly ActivitySource _fonte = new(\"Loja.Pedidos\");\n}", 5),
        "Meter criado a cada chamada": (usings + "public sealed class Relatorio\n{\n    public void Gerar()\n    {\n"
                                        "        using var meter = new Meter(\"Loja\");\n    }\n}", 7),
        "propriedade calculada": (usings + "public sealed class Telemetria\n{\n"
                                  "    public ActivitySource Fonte => new ActivitySource(\"Loja\");\n}", 5),
        "construtor de classe com escopo": (usings + "public sealed class Metricas\n{\n    private readonly Meter _meter;\n"
                                            "    public Metricas() { _meter = new Meter(\"Loja\"); }\n}", 6),
    }.items():
        achados = telemetria(codigo)
        checar(f"telemetria-por-instancia acusa: {nome}", [a[0] for a in achados] == [linha], str(achados))
    for nome, (codigo, caminho, fatos) in {
        "campo static": (usings + "public static class Telemetria { public static readonly ActivitySource Fonte = new(\"Loja\"); "
                         "private static readonly Meter Medidor = new(\"Loja\"); }", None, None),
        "singleton registrado": (usings + "public sealed class Metricas { private readonly Meter _meter = new(\"Loja\"); }",
                                 None, {"singletons": ["Metricas"]}),
        "serviço hospedado": (usings + "public sealed class Coletor : BackgroundService { private readonly Meter _m = "
                              "new(\"Loja\"); protected override Task ExecuteAsync(CancellationToken ct) => Task.CompletedTask; }",
                              None, None),
        "IMeterFactory": (usings + "public sealed class Metricas(IMeterFactory fabrica) { private readonly Meter _meter = "
                          "fabrica.Create(\"Loja\"); }", None, None),
        "inicialização preguiçosa em campo static": (usings + "public static class T { private static Meter? _m; "
                                                     "public static Meter M() => _m ??= new Meter(\"Loja\"); }", None, None),
        "Meter do domínio (sem System.Diagnostics.Metrics)": ("public class Leitura { public Meter Medidor() => "
                                                              "new Meter(\"kWh\"); }", None, None),
        "composition root": (usings + "var fonte = new ActivitySource(\"Loja\");\nbuilder.Services.AddSingleton(fonte);",
                             "src/Api/Program.cs", None),
        "registro em método Add* de IServiceCollection": (usings + "public static class DI { public static IServiceCollection "
                                                          "AddTelemetria(this IServiceCollection s) => s.AddSingleton(new "
                                                          "ActivitySource(\"Loja\")); }", "src/App/Telemetria.cs", None),
    }.items():
        achados = telemetria(codigo, caminho or "src/App/Pedidos/AprovarPedidoHandler.cs", fatos)
        checar(f"telemetria-por-instancia ignora: {nome}", achados == [], str(achados))


def filtros_nomeados(cc, rc, cfg, consulta) -> None:
    """EF Core 10: filtro global nomeado e IgnoreQueryFilters(["Nome"]) desligam só aquele filtro."""
    contexto = ("public class LojaContext : DbContext {\n public DbSet<Conta> Contas { get; set; }\n"
                " protected override void OnModelCreating(ModelBuilder modelBuilder) {\n"
                "  modelBuilder.Entity<Conta>().HasQueryFilter(\"ExclusaoLogica\", c => !c.Excluida)\n"
                "   .HasQueryFilter(Filtros.Inquilino, c => c.TenantId == _tenant);\n"
                "  modelBuilder.Entity<Conta>().HasIndex(c => new { c.TenantId, c.Documento }).IsUnique();\n }\n}\n")
    entradas = cc.indices_do_fonte("Infra/LojaContext.cs", contexto)
    conhecidos = cc.consolidar_indices(entradas, cc.dbsets_do_fonte(contexto))
    nomes = [(g.get("nome"), g.get("nome_literal")) for g in conhecidos.get("Conta", {}).get("filtros_globais") or []]
    checar("filtro nomeado: nome em texto e nome por constante guardados",
           nomes == [("ExclusaoLogica", True), ("Inquilino", False)], str(nomes))
    cfg_nomeado = {**cfg, "_indices": (cc.dbsets_do_fonte(contexto), conhecidos)}
    chave = "c => c.TenantId == t && c.Documento == k"
    casos = [
        (f"_context.Contas.FirstOrDefaultAsync({chave}, ct)", True, "sem desligar nada, a exclusão lógica esconde a linha"),
        (f"_context.Contas.IgnoreQueryFilters([\"ExclusaoLogica\"]).FirstOrDefaultAsync({chave}, ct)", False,
         "desliga só a exclusão lógica; o inquilino está no escopo do índice (o conserto do EF 10)"),
        (f"_context.Contas.IgnoreQueryFilters([nameof(Filtros.ExclusaoLogica)]).AnyAsync({chave}, ct)", False,
         "nameof vale como o texto do nome"),
        (f"_context.Contas.IgnoreQueryFilters([Filtros.Inquilino]).FirstOrDefaultAsync({chave}, ct)", True,
         "desligar só o inquilino deixa a exclusão lógica escondendo a linha"),
        (f"_context.Contas.IgnoreQueryFilters(new[] {{ \"Outro\" }}).FirstOrDefaultAsync({chave}, ct)", True,
         "nome que não é de filtro desta entidade não desliga nada"),
        (f"_context.Contas.IgnoreQueryFilters(nomes).FirstOrDefaultAsync({chave}, ct)", False,
         "lista em variável: só a execução diz — não acusa no escuro"),
        (f"_context.Contas.IgnoreQueryFilters().FirstOrDefaultAsync({chave}, ct)", False, "sem argumento desliga todos"),
    ]
    for trecho, esperado, descricao in casos:
        achados = rc.detectar(consulta.format(trecho), "src/App/Q.cs", "chave-unica-sob-filtro", cfg_nomeado)
        checar(f"filtro nomeado {'acusa' if esperado else 'ignora'}: {descricao}", bool(achados) == esperado, str(achados))
    checar("conserto do C6 ensina o filtro nomeado do EF Core 10",
           "IgnoreQueryFilters([\"NomeDoFiltro\"])" in cc.CONSERTO_CHAVE_SOB_FILTRO)
    sobrescrito = rc.detectar("class C : DbContext { protected override void OnModelCreating(ModelBuilder b) {\n"
                              " b.Entity<Conta>().HasQueryFilter(c => !c.Excluida);\n"
                              " b.Entity<Conta>().HasQueryFilter(c => c.TenantId == _t); } }",
                              "src/Infra/C.cs", "filtro-global-sobrescrito")
    checar("filtro-global-sobrescrito aponta a linha do segundo e cita o que deixa de valer",
           len(sobrescrito) == 1 and sobrescrito[0][0] == 3 and "linha 2" in sobrescrito[0][1]
           and "!c.Excluida" in sobrescrito[0][1], str(sobrescrito))


def chave_unica_sob_filtro() -> None:
    """C6 (CL-573): índice único parcial (só EstaAtivo) × HasQueryFilter de acesso — a leitura de idempotência não vê a
    linha que bloqueia o INSERT. Extração do filtro do índice (configuração, snapshot, migração, SQL, SQL bruto em
    migração) e do HasQueryFilter, e o detector."""
    print("\n=== chave única sob filtro global (CL-573)")
    sys.path.insert(0, str(NUCLEO))
    import consultas_codigo as cc
    import regras_codigo as rc
    configuracao = (
        "public class CacheInfoConfiguration : IEntityTypeConfiguration<CacheInfo> { public void Configure("
        "EntityTypeBuilder<CacheInfo> b) { b.HasIndex(c => c.Chave).IsUnique().HasFilter(\"\\\"EstaAtivo\\\" = true\")"
        ".HasDatabaseName(\"IX_CacheInfos_Chave_Ativa\"); } }")
    contexto = (
        "public class DataContext : DbContext {\n public DbSet<CacheInfo> CacheInfos { get; set; }\n"
        " public DbSet<Cliente> Clientes { get; set; }\n public DbSet<Nota> Notas { get; set; }\n"
        " public DbSet<Cupom> Cupons { get; set; }\n"
        " protected override void OnModelCreating(ModelBuilder modelBuilder) {\n"
        "  modelBuilder.Entity<CacheInfo>().HasQueryFilter(c => c.EstaAtivo && _acesso.Empresas.Contains(c.EmpresaId));\n"
        "  modelBuilder.Entity<Cliente>().HasQueryFilter(c => !c.Excluido);\n"
        "  modelBuilder.Entity<Cliente>().HasIndex(c => c.Email).IsUnique();\n"
        "  modelBuilder.Entity<Nota>(n => { n.HasQueryFilter(x => x.EstaAtivo); n.HasIndex(x => x.Numero).IsUnique()"
        ".HasFilter(\"\\\"esta_ativo\\\" = true\"); });\n"
        "  modelBuilder.Entity<Cupom>().HasQueryFilter(c => c.TenantId == _tenant);\n"
        "  modelBuilder.Entity<Cupom>().HasIndex(c => new { c.TenantId, c.Codigo }).IsUnique();\n }\n}\n")
    entradas = cc.indices_do_fonte("Infra/CacheInfoConfiguration.cs", configuracao) + cc.indices_do_fonte("Infra/DataContext.cs", contexto)
    dbsets = cc.dbsets_do_fonte(contexto)
    conhecidos = cc.consolidar_indices(entradas, dbsets)
    cache = conhecidos.get("CacheInfo") or {}
    checar("índice parcial guarda o filtro; HasQueryFilter guarda condição, colunas e linha",
           cache.get("indices", [{}])[0].get("filtro") == '"EstaAtivo" = true'
           and cache.get("filtros_globais", [{}])[0].get("colunas") == ["EstaAtivo", "EmpresaId"]
           and cache["filtros_globais"][0].get("linha") == 7, json.dumps(cache, ensure_ascii=False))
    checar("entidade só com HasQueryFilter não vira 'índice conhecido' (sem hash nem fonte inventados)",
           cc.hash_indices({"chave": [], "indices": [], "uks": [], "fks": [], "fontes": [],
                            "filtros_globais": [{"condicao": "x", "colunas": ["A"]}]}) == "")
    cfg = rc.config_regras(None)
    cfg["_indices"] = (dbsets, conhecidos)
    consulta = ("public class Q(DataContext _context) {{ public Task<object> F(string k, CancellationToken ct) => {}; }}")
    casos = [
        ("_context.CacheInfos.AsNoTracking().FirstOrDefaultAsync(c => c.Chave == k && c.EstaAtivo, ct)", True,
         "leitura de idempotência sob o filtro de acesso (o caso do CL-573)"),
        ("_context.CacheInfos.Where(c => c.Chave == k).ExecuteUpdateAsync(s => s.SetProperty(c => c.EstaAtivo, false), ct)", True,
         "desativar a anterior em lote também não vê a linha escondida"),
        ("_context.CacheInfos.AnyAsync(c => c.Chave == k, ct)", True, "Any pela chave"),
        ("_context.CacheInfos.IgnoreQueryFilters().FirstOrDefaultAsync(c => c.Chave == k && c.EstaAtivo, ct)", False,
         "IgnoreQueryFilters é o conserto"),
        ("_context.CacheInfos.Where(c => c.Chave == k).ToListAsync(ct)", False, "listar sob o filtro é o comportamento pedido"),
        ("_context.CacheInfos.FirstOrDefaultAsync(c => c.Valor == k, ct)", False, "coluna fora do índice único"),
        ("_context.Clientes.FirstOrDefaultAsync(c => c.Email == k, ct)", True,
         "índice único sem filtro × soft delete: o excluído bloqueia o e-mail e some da leitura"),
        ("_context.Notas.SingleOrDefaultAsync(x => x.Numero == k, ct)", False,
         "filtro global igual ao escopo do índice (snake_case no SQL, propriedade no C#)"),
        ("_context.Cupons.FirstOrDefaultAsync(c => c.TenantId == t && c.Codigo == k, ct)", False,
         "a coluna do filtro global faz parte do índice: o escopo bate"),
    ]
    for trecho, esperado, descricao in casos:
        achados = rc.detectar(consulta.format(trecho), "src/App/Q.cs", "chave-unica-sob-filtro", cfg)
        checar(f"chave-unica-sob-filtro {'acusa' if esperado else 'ignora'}: {descricao}", bool(achados) == esperado, str(achados))
    filtros_nomeados(cc, rc, cfg, consulta)
    achado = rc.detectar(consulta.format(casos[0][0]), "src/App/Q.cs", "chave-unica-sob-filtro", cfg)
    checar("a mensagem cita o índice, o HasQueryFilter (arquivo:linha) e a coluna além do escopo",
           achado and "IX_CacheInfos_Chave_Ativa" in achado[0][1] and "DataContext.cs:7" in achado[0][1]
           and "EmpresaId" in achado[0][1], str(achado))
    checar("chave-unica-sob-filtro: arquivo de teste não conta",
           rc.detectar(consulta.format(casos[0][0]), "tests/App.Tests/QTests.cs", "chave-unica-sob-filtro", cfg) == [])

    migracao = ("public partial class Indices : Migration { protected override void Up(MigrationBuilder migrationBuilder) {\n"
                " migrationBuilder.CreateIndex(name: \"IX_A_B\", table: \"A\", column: \"B\", unique: true, "
                "filter: \"\\\"Ativo\\\" = true\");\n"
                " migrationBuilder.Sql(\"CREATE UNIQUE INDEX \\\"IX_CacheInfos_Chave_Ativa\\\" ON \\\"CacheInfos\\\" "
                "(\\\"Chave\\\") WHERE \\\"EstaAtivo\\\";\");\n} }")
    da_migracao = cc.indices_do_fonte("Migrations/20260101_Indices.cs", migracao)
    checar("migração: filter do CreateIndex e índice parcial em SQL bruto (migrationBuilder.Sql)",
           any(e.get("nome") == "IX_A_B" and e.get("filtro") == '"Ativo" = true' for e in da_migracao)
           and any(e.get("nome") == "IX_CacheInfos_Chave_Ativa" and e.get("unico") and e.get("fonte") == "sql"
                   and "EstaAtivo" in (e.get("filtro") or "") for e in da_migracao), json.dumps(da_migracao, ensure_ascii=False))
    sql = ("CREATE UNIQUE INDEX IX_T_A ON dbo.T (A) WHERE Ativo = 1\nGO\nCREATE INDEX IX_T_B ON dbo.T (B)\nGO\n"
           "CREATE UNIQUE INDEX \"ix_c\" ON \"c\" USING btree (\"k\") INCLUDE (\"v\") WHERE (\"esta_ativo\" = true);\n"
           "DROP INDEX IF EXISTS \"ix_velho\";\n")
    do_sql = cc.indices_do_fonte("db/indices.sql", sql)
    checar(".sql: WHERE do índice parcial, script com GO sem ponto e vírgula e DROP INDEX",
           [e.get("nome") for e in do_sql if e["tipo"] == "indice"] == ["IX_T_A", "IX_T_B", "ix_c"]
           and do_sql[0].get("filtro") == "Ativo = 1" and "filtro" not in do_sql[1]
           and any(e["tipo"] == "remove-indice" and e["nome"] == "ix_velho" for e in do_sql), json.dumps(do_sql, ensure_ascii=False))

    pasta = Path(tempfile.mkdtemp(prefix="harness-informados-"))
    try:
        (pasta / cc.ARQUIVO_INFORMADOS).write_text(json.dumps({"Pedido": {
            "indices": [{"colunas": ["Numero"], "unico": True, "filtro": "Ativo = 1"}],
            "filtros_globais": [{"condicao": "acesso por empresa montado em laço", "colunas": ["EmpresaId"]}],
            "fonte": "Fulana, 10/12"}}), encoding="utf-8")
        informados = cc.indices_conhecidos({"indices": {}}, pasta)
        cfg["_indices"] = ({"Pedidos": "Pedido"}, informados)
        achados = rc.detectar("public class Q(Ctx _db) { Task<Pedido> F(string n) => _db.Pedidos.FirstOrDefaultAsync(p => "
                              "p.Numero == n); }", "src/App/Q.cs", "chave-unica-sob-filtro", cfg)
        checar("filtro global informado pelo humano (HasQueryFilter montado em laço) também vale", bool(achados), str(achados))
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


def regras_arquitetura() -> None:
    print("\n=== regras de arquitetura decididas pelo humano: detectores, registro, regime, /reuso, inventário")
    sys.path.insert(0, str(NUCLEO))
    import regras_codigo as rc
    import estrutura_codigo as e
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)

    # (detector, positivo, negativo) — o negativo traz a forma parecida que NÃO é violação
    casos = [
        ("service-locator", "public class A(IServiceProvider sp) { void F() { var x = sp.GetRequiredService<IFoo>(); } }",
         'public class A(IFoo f) { void F() { var s = "GetRequiredService"; /* sp.GetService<X>() */ } }'),
        ("concreto-instanciado", "class A { void F() { var s = new PedidoService(); var r = new PedidoRepository(); } }",
         "class A { async Task F(ISender sender, CancellationToken ct) { var p = new Pedido(); var h = new HttpClient(); "
         "var dto = await sender.Send(new ObterPedidoQuery(p.Id), ct); } }"),
        ("sync-over-async", "class A { void F() { var t = BuscarAsync(); var r = t.Result; BuscarAsync().Wait(); "
                            "X().GetAwaiter().GetResult(); } }",
         "class A { async Task F() { var r = resposta.Result; lista.Wait(); var x = await BuscarAsync(); } }"),
        ("httpclient-direto", "class A { void F() { var h = new HttpClient(); HttpClient h2 = new(); } }",
         "class A { void F(IHttpClientFactory f) { var h = f.CreateClient(); } }"),
        ("catch-silencioso", "class A { void F() { try { X(); } catch (Exception) { /* nada */ } try { X(); } catch { } } }",
         "class A { void F() { try { X(); } catch (Exception e) { log.Erro(e); throw; } } }"),
        ("fire-and-forget", "class A { void F() { Task.Run(() => X()); } }",
         "class A { async Task F() { await Task.Run(() => X()); var t = Task.Run(() => 1); } }"),
        ("hora-local", "class A { void F() { var d = DateTime.Now; } }",
         "class A { void F() { var d = DateTime.UtcNow; var o = DateTimeOffset.Now; } }"),
        ("verificar-e-gravar", "public sealed class CriarCliente(LojaDbContext contexto) { public async Task Handle(string doc, "
                               "CancellationToken ct) { if (await contexto.Clientes.AnyAsync(c => c.Documento == doc, ct)) "
                               "return; contexto.Clientes.Add(new Cliente(doc)); } }",
         "public sealed class SomarPontos(LojaDbContext contexto) { public Task<int> Handle(Guid id, int pontos, "
         "CancellationToken ct) => contexto.Saldos.Where(s => s.ClienteId == id).ExecuteUpdateAsync(s => "
         "s.SetProperty(x => x.Pontos, x => x.Pontos + pontos), ct); }"),
        ("pipeline-fora-de-ordem", "var app = builder.Build(); app.UseAuthorization(); app.UseAuthentication();",
         "var app = builder.Build(); app.UseAuthentication(); app.UseAuthorization(); var s = \"app.UseCors()\";"),
        ("limitador-sem-429", "class A { void F(IServiceCollection s) => s.AddRateLimiter(o => o.AddFixedWindowLimiter(\"f\", "
                              "x => x.PermitLimit = 1)); }",
         "class A { void F(IServiceCollection s) => s.AddRateLimiter(o => { o.RejectionStatusCode = 429; "
         "o.AddFixedWindowLimiter(\"f\", x => x.PermitLimit = 1); }); }"),
        ("telemetria-por-instancia", "using System.Diagnostics;\npublic sealed class H { private readonly ActivitySource _f = "
                                     "new(\"Loja\"); }",
         "using System.Diagnostics;\npublic sealed class H { private static readonly ActivitySource Fonte = new(\"Loja\"); }"),
        ("estado-em-memoria", "public sealed class Orquestrador : BackgroundService { private readonly Channel<Pedido> _fila = "
                              "Channel.CreateUnbounded<Pedido>(); protected override Task ExecuteAsync(CancellationToken ct) "
                              "=> Task.CompletedTask; }",
         "public class P { private static readonly Dictionary<string, string> Codigos = new() { [\"a\"] = \"b\" }; "
         "public async Task F(CancellationToken ct) { var c = Channel.CreateBounded<int>(10); await c.Writer.WriteAsync(1, ct); } }"),
        ("filtro-global-sobrescrito",
         "class C : DbContext { protected override void OnModelCreating(ModelBuilder b) {\n"
         " b.Entity<Conta>().HasQueryFilter(c => !c.Excluida);\n b.Entity<Conta>().HasQueryFilter(c => c.TenantId == _t); } }",
         "class C : DbContext { protected override void OnModelCreating(ModelBuilder b) {\n"
         " b.Entity<Conta>().HasQueryFilter(\"ExclusaoLogica\", c => !c.Excluida)"
         ".HasQueryFilter(Filtros.Inquilino, c => c.TenantId == _t);\n"
         " b.Entity<Nota>().HasQueryFilter(n => !n.Excluida && n.TenantId == _t); b.Entity<Cupom>().HasQueryFilter(c => c.Ativo); } }"),
        ("dynamic", "class A { dynamic d; void F(dynamic y) { var l = new List<dynamic>(); } }",
         "class A { void F() { var dynamico = 1; } }"),
        ("region", "class A {\n#region Coisas\nvoid F() {}\n#endregion\n}", "class A { // #region só no comentário\n void F() {} }"),
        ("mensageria-tecnologia", "using RabbitMQ.Client;\nclass A { void F() { var c = new Confluent.Kafka.ProducerConfig(); } }",
         "using Empresa.Mensageria;\nclass A { }"),
        ("erro-sem-campo", 'class A { void F(Notificacao n) { n.AddError("CPF inválido"); } string? Validar(Cliente c) => null; '
                           'IActionResult G() => BadRequest("erro"); }',
         'class A { void F(Notificacao n) { n.AddError("cpf", "CPF inválido"); n.AddWarning("x"); } '
         'ValidationResult Validar(Cliente c) => null; IActionResult G() => BadRequest(new ValidationProblemDetails()); '
         'IActionResult H() => NotFound("x"); }'),
        ("token-de-cancelamento", "public class A(LojaDbContext db) { public async Task<int> Contar() => await db.Pedidos.CountAsync(); }",
         "public class A(LojaDbContext db) { public async Task<int> Contar(CancellationToken ct) => await db.Pedidos.CountAsync(ct); "
         "public Task<int> Fixo() => Task.FromResult(1); }"),
        ("token-descartado", "public class A(LojaDbContext db) { public async Task<int> Contar(CancellationToken ct) "
                             "=> await db.Pedidos.CountAsync(CancellationToken.None); }",
         "public class A(LojaDbContext db, IPedidoRepository pedidoRepository) { public async Task<int> Contar() => "
         "await db.Pedidos.CountAsync(); public async Task<Pedido> Obter(Guid id, CancellationToken ct) => "
         "await pedidoRepository.GetAsync(id); }"),
        ("sql-concatenado", 'public class R(LojaDbContext db) { public Task<List<Pedido>> Buscar(string nome) => '
                            'db.Pedidos.FromSqlRaw($"SELECT * FROM Pedidos WHERE Nome = \'{nome}\'").ToListAsync(); }',
         'public class R(LojaDbContext db) { public Task<List<Pedido>> Buscar(string nome) => '
         'db.Pedidos.FromSql($"SELECT * FROM Pedidos WHERE Nome = {nome}").ToListAsync(); '
         'public Task<int> Apagar(int id) => db.Database.ExecuteSqlRawAsync("DELETE FROM Pedidos WHERE Id = {0}", id); }'),
        ("escrita-dupla", "public class H(LojaDbContext db, IPublishEndpoint publishEndpoint) { public async Task Handle(CancellationToken ct) "
                          "{ await db.SaveChangesAsync(ct); await publishEndpoint.Publish(new PedidoCriado(), ct); } }",
         "public class H(LojaDbContext db, IPublisher publisher) { public async Task Handle(CancellationToken ct) "
         "{ await db.SaveChangesAsync(ct); await publisher.Publish(new PedidoCriado(), ct); } }"),
        ("transacao-com-retry", "public class R(LojaDbContext db) { void C(DbContextOptionsBuilder o) => o.UseSqlServer(\"x\", s => s.EnableRetryOnFailure()); "
                                "async Task F(CancellationToken ct) { await using var tx = await db.Database.BeginTransactionAsync(ct); } }",
         "public class R(LojaDbContext db) { void C(DbContextOptionsBuilder o) => o.UseSqlServer(\"x\", s => s.EnableRetryOnFailure()); "
         "async Task F(CancellationToken ct) { await db.Database.CreateExecutionStrategy().ExecuteAsync(async () => "
         "{ await using var tx = await db.Database.BeginTransactionAsync(ct); }); } }"),
        ("catch-morto-em-agregado", "public class S(IMediator _mediator) { async Task F(string c, CancellationToken ct) { try { "
                                    "await _mediator.Send(new GravarPedidoAggregate { C = c }, ct); } catch (DbUpdateException) { "
                                    "await _mediator.Send(new GravarPedidoAggregate { C = c }, ct); } } }",
         "public class S(IMediator _mediator, IPedidoRepository _repo) { async Task F(string c, CancellationToken ct) { "
         "try { await _mediator.Send(new ObterPedidoQuery(c), ct); } catch (DbUpdateException) { } "
         "try { await _repo.SalvarAsync(c, ct); await _mediator.Send(new GravarPedidoAggregate(), ct); } catch (DbUpdateException) { } "
         "try { await _mediator.Send(new GravarPedidoAggregate(), ct); } catch (ValidationException) { } } }"),
        ("mock-agregado-lanca", "public class PedidoTests { [Fact] public async Task F() { _mediator.Setup(m => m.Send("
                                "It.IsAny<GravarPedidoAggregate>(), It.IsAny<CancellationToken>())).ThrowsAsync(new DbUpdateException()); } }",
         "public class PedidoTests { [Fact] public async Task F() { _mediator.Setup(m => m.Send(It.IsAny<GravarPedidoAggregate>(), "
         "default)).ReturnsAsync(new Pedido()); _mediator.Setup(m => m.Send(It.IsAny<ObterPedidoQuery>(), default))"
         ".ThrowsAsync(new TimeoutException()); } }"),
    ]
    checar("um caso por detector do catálogo (contrato-papel e chave-unica-sob-filtro têm casos próprios)",
           {c[0] for c in casos} == set(rc.DETECTORES) - {"contrato-papel", "chave-unica-sob-filtro"})
    for detector, positivo, negativo in casos:
        caminho = "tests/Loja.Tests/PedidoTests.cs" if detector in rc.DETECTORES_DE_TESTE else "src/App/A.cs"
        checar(f"detector {detector}: acusa o positivo", bool(rc.detectar(positivo, caminho, detector)))
        checar(f"detector {detector}: ignora o negativo", rc.detectar(negativo, caminho, detector) == [],
               str(rc.detectar(negativo, caminho, detector)))
    detectores_do_agregado(rc)
    estado_em_memoria(rc)
    verificar_e_gravar(rc)
    borda_e_telemetria(rc)
    achados_erro = rc.detectar(casos[[c[0] for c in casos].index("erro-sem-campo")][1], "src/Api/A.cs", "erro-sem-campo")
    checar("erro-sem-campo: AddError de um argumento, Validar que devolve texto e BadRequest fora do envelope (3)",
           len(achados_erro) == 3 and any("AddError sem campo" in x[1] for x in achados_erro)
           and any("devolve só texto" in x[1] for x in achados_erro) and any("fora do envelope" in x[1] for x in achados_erro),
           str(achados_erro))
    checar("erro-sem-campo: Validar com out string e lista de strings também",
           len(rc.detectar("class A { bool Validar(Cliente c, out string erro) { erro = null; return true; } "
                           "List<string> Validate(X x) => null; Task<string> Valida(X x) => null; }",
                           "a.cs", "erro-sem-campo")) == 3)
    checar("erro-sem-campo: o envelope do projeto vem de validacao.json → regras → erro_envelope",
           rc.detectar("class A { IActionResult G() => BadRequest(new ErroResposta(campo, codigo)); }", "a.cs", "erro-sem-campo") != []
           and rc.detectar("class A { IActionResult G() => BadRequest(new ErroResposta(campo, codigo)); }", "a.cs", "erro-sem-campo",
                           rc.config_regras({"regras": {"erro_envelope": ["ErroResposta"]}})) == [])
    checar("erro-sem-campo: os métodos aceitos também são configuráveis",
           rc.detectar('class A { void F(N n) { n.Reportar("x"); } }', "a.cs", "erro-sem-campo") == []
           and len(rc.detectar('class A { void F(N n) { n.Reportar("x"); } }', "a.cs", "erro-sem-campo",
                               rc.config_regras({"regras": {"erro_metodos_sem_campo": ["Reportar"]}}))) == 1)
    token = ("public class A(LojaDbContext db, IMediator mediator) {\n  private readonly CancellationToken _ct;\n"
             "  public async Task Salvar(CancellationToken ct) { await db.SaveChangesAsync(); "
             "await mediator.Send(new X(), CancellationToken.None); }\n"
             "  public Task<int> Listar(CancellationToken ct) => db.Pedidos.CountAsync(cancellationToken: default);\n}\n"
             "public interface IRepo { Task<Pedido> ObterAsync(Guid id); }\n")
    achados_token = [m for _, m in rc.detectar(token, "src/App/A.cs", "token-de-cancelamento")]
    checar("token-de-cancelamento: campo, não repassado, descartado (None e default nomeado) e contrato sem token",
           any("guardado em campo" in m for m in achados_token) and any("não repassado para SaveChangesAsync" in m for m in achados_token)
           and sum("token descartado" in m for m in achados_token) == 2 and any("ObterAsync é assíncrono" in m for m in achados_token)
           and not any("não repassado para CountAsync" in m for m in achados_token), str(achados_token))
    contexto = ("public class C(LojaDbContext db) : IConsumer<X> { public async Task Consume(ConsumeContext<X> context) "
                "{ await db.SaveChangesAsync(context.CancellationToken); } "
                "public override async Task<int> SaveChangesAsync(CancellationToken ct = default) => await base.SaveChangesAsync(ct); }")
    checar("token-de-cancelamento: contexto que carrega o token (ConsumeContext) e override não são acusados",
           rc.detectar(contexto, "src/App/C.cs", "token-de-cancelamento") == [])
    cliente_hub = "public interface IPedidosCliente { Task PedidoAtualizado(Guid pedidoId, string status); }"
    checar("token-de-cancelamento: cliente tipado do SignalR (Hub<T> no repositório) não leva token",
           rc.detectar(cliente_hub, "src/Api/IPedidosCliente.cs", "token-de-cancelamento") != []
           and rc.detectar(cliente_hub, "src/Api/IPedidosCliente.cs", "token-de-cancelamento",
                           {**rc.config_regras(None), "_fatos": {"clientes_signalr": ["IPedidosCliente"]}}) == [])
    checar("token-de-cancelamento: teste e composition root ficam de fora",
           rc.detectar(token, "tests/App.Tests/ATests.cs", "token-de-cancelamento") == []
           and rc.detectar(token, "src/Api/Program.cs", "token-de-cancelamento") == [])
    achados_local = [m for _, m in rc.detectar(token, "src/App/A.cs", "token-descartado")]
    checar("token-descartado: o local acusa campo, não repassado e descartado, mas não o contrato sem token",
           any("guardado em campo" in m for m in achados_local) and any("não repassado para SaveChangesAsync" in m
                                                                       for m in achados_local)
           and sum("token descartado" in m for m in achados_local) == 2
           and not any("é assíncrono" in m for m in achados_local), str(achados_local))
    receptores = ("public class B(IPedidoRepository pedidoRepository, IEventBus eventBus, HttpClient http, IMediator mediator) {"
                  " public async Task F(CancellationToken ct) { await pedidoRepository.GetAsync(1); "
                  "await eventBus.PublishAsync(new X()); var r = await http.GetAsync(\"/x\"); "
                  "await r.Content.ReadAsStringAsync(); await mediator.Send(new Q()); } "
                  "public async Task G(HttpContext httpContext) { await db.SaveChangesAsync(); } }")
    local = [m for _, m in rc.detectar(receptores, "src/App/B.cs", "token-descartado")]
    estrito = [m for _, m in rc.detectar(receptores, "src/App/B.cs", "token-de-cancelamento")]
    checar("token-descartado: só o receptor que certamente aceita o token (HttpClient, Content, mediator, EF); "
           "repositório e barramento do projeto ficam para o estrito",
           sorted(m.split(":")[0] for m in local) == sorted([
               "token não repassado para GetAsync", "token não repassado para ReadAsStringAsync",
               "token não repassado para Send", "token não repassado para SaveChangesAsync"])
           and any("pedidoRepository.GetAsync" in m for m in estrito) and any("eventBus.PublishAsync" in m for m in estrito),
           f"local={local} estrito={estrito}")
    checar("token-descartado: o conserto diz a expressão do token (HttpContext → RequestAborted)",
           any("passe httpContext.RequestAborted" in m for m in local), str(local))
    checar("token-descartado: teste e composition root ficam de fora, como no estrito",
           rc.detectar(token, "tests/App.Tests/ATests.cs", "token-descartado") == []
           and rc.detectar(token, "src/Api/Program.cs", "token-descartado") == [])
    sql_casos = [
        ('db.Pedidos.FromSqlRaw("SELECT * FROM P WHERE Nome = \'" + nome + "\'")', True, "FromSqlRaw concatenado"),
        ('db.Pedidos.FromSqlRaw($"SELECT * FROM {nameof(Pedido)} WHERE Id = {{0}}", id)', False, "nameof não é valor"),
        ('db.Pedidos.FromSql("SELECT * FROM P WHERE Id = " + id)', True, "FromSql concatenado vira string"),
        ('db.Database.SqlQuery<int>($"SELECT Id FROM P WHERE Nome = {nome}")', False, "SqlQuery do EF Core parametriza"),
        ('var sql = $"SELECT * FROM P WHERE Id = {id}"; db.Pedidos.FromSqlRaw(sql)', True, "variável local montada"),
        ('FormattableString sql = $"SELECT * FROM P WHERE Id = {id}"; db.Pedidos.FromSql(sql)', False,
         "FormattableString declarado"),
        ('var sql = "SELECT * FROM P WHERE 1=1"; sql += " AND Id = @id"; conexao.Query<P>(sql, new { id })', False,
         "+= de literal com @parametro"),
        ('var sql = "SELECT * FROM P WHERE 1=1"; sql += " AND Nome = \'" + nome + "\'"; conexao.Query<P>(sql)', True,
         "+= com valor"),
        ('conexao.QueryFirstOrDefaultAsync<P>(sql: $"SELECT * FROM P WHERE Id = {id}")', True, "Dapper com sql: nomeado"),
        ('estrategia.ExecuteAsync(async () => await Faz())', False, "Execute sem texto de SQL"),
        ('job.Execute($"processar {id}")', False, "Execute com texto que não parece SQL"),
        ('using var cmd = new SqlCommand("SELECT * FROM P WHERE Nome = \'" + nome + "\'", conexao)', True, "new SqlCommand"),
        ('cmd.CommandText = $"UPDATE P SET Nome = \'{nome}\'"', True, "CommandText interpolado"),
        ('db.Database.ExecuteSqlRaw(string.Format("DELETE FROM P WHERE Id = {0}", id))', True, "string.Format"),
        ('db.Database.ExecuteSqlRaw("DELETE FROM P" + Environment.NewLine + "WHERE Id = {0}", id)', False,
         "Environment.NewLine não é valor"),
    ]
    erradas = []
    for corpo, espera, nome_caso in sql_casos:
        codigo = "public class R { async Task M(int id, string nome, CancellationToken ct) { " + corpo + "; } }"
        if bool(rc.detectar(codigo, "src/Infra/R.cs", "sql-concatenado")) != espera:
            erradas.append(nome_caso)
    checar(f"sql-concatenado: {len(sql_casos)} formas (EF Core, Dapper, ADO, variável local, nameof, FormattableString)",
           not erradas, str(erradas))
    ef6 = ("using System.Data.Entity;\npublic class R { void M(int id) { var r = db.Database.SqlQuery<int>("
           "$\"SELECT Id FROM P WHERE Id = {id}\"); db.Database.ExecuteSqlCommand($\"DELETE FROM P WHERE Id = {id}\"); } }")
    checar("sql-concatenado: no EF6 (System.Data.Entity) o $\"\" em SqlQuery/ExecuteSqlCommand também é injeção",
           len(rc.detectar(ef6, "src/Legado/R.cs", "sql-concatenado")) == 2)
    dupla = casos[[c[0] for c in casos].index("escrita-dupla")][1]
    checar("escrita-dupla: outbox no repositório (fato) silencia",
           rc.detectar(dupla, "a.cs", "escrita-dupla", {**rc.config_regras(None), "_fatos": {"outbox": True}}) == [])
    retry = ("public class R(LojaDbContext db) { async Task F(CancellationToken ct) "
             "{ await using var tx = await db.Database.BeginTransactionAsync(ct); } }")
    checar("transacao-com-retry: só acusa quando o repositório tem EnableRetryOnFailure (fato)",
           rc.detectar(retry, "a.cs", "transacao-com-retry", {**rc.config_regras(None), "_fatos": {"retry_sql": False}}) == []
           and rc.detectar(retry, "a.cs", "transacao-com-retry", {**rc.config_regras(None), "_fatos": {"retry_sql": True}}) != [])
    positivo_sl, positivo_ci = casos[0][1], casos[1][1]
    for detector, codigo in (("service-locator", positivo_sl), ("concreto-instanciado", positivo_ci)):
        checar(f"detector {detector}: composition root (Program.cs) isento",
               rc.detectar(codigo, "src/Api/Program.cs", detector) == [])
        checar(f"detector {detector}: *Module.cs isento", rc.detectar(codigo, "src/Infra/InfraModule.cs", detector) == [])
    registro = ("public static class R { public static IServiceCollection AddInfra(this IServiceCollection s) "
                "{ s.AddScoped<IX>(sp => sp.GetRequiredService<X>()); var p = new PedidoService(); return s; } }")
    checar("detector service-locator: método Add* de registro isento", rc.detectar(registro, "src/Infra/R.cs", "service-locator") == [])
    checar("detector concreto-instanciado: método Add* de registro isento",
           rc.detectar(registro, "src/Infra/R.cs", "concreto-instanciado") == [])
    checar("detector concreto-instanciado: classe que não é da solução (catálogo) não conta",
           rc.detectar(positivo_ci, "a.cs", "concreto-instanciado", None, {"Outra"}) == [])
    cfg_pacote = {**rc.config_regras(None), "mensageria_pacote": ["**/Empresa.Mensageria/**"]}
    checar("detector mensageria-tecnologia: dentro do pacote escolhido não conta",
           rc.detectar(casos[-1][1], "src/Empresa.Mensageria/Rabbit.cs", "mensageria-tecnologia", cfg_pacote) == [])
    checar("detector conta duas ocorrências na mesma linha",
           len(rc.detectar("class A { bool F() => DateTime.Now > DateTime.Now; }", "a.cs", "hora-local")) == 2)
    checar("detector concreto-instanciado: sufixos vêm de validacao.json → regras",
           rc.detectar("class A { void F() { var g = new PedidoGateway(); } }", "a.cs", "concreto-instanciado",
                       rc.config_regras({"regras": {"concreto_sufixos": ["Gateway"]}})) != [])

    raiz = Path(tempfile.mkdtemp(prefix="validar-regras-"))
    try:
        pasta = raiz / ".harness"
        (pasta / "trabalhos").mkdir(parents=True)
        for detector, quem in (("hora-local", None), ("hora-local", "humano"), ("hora-local", "agente:claude"),
                               ("inventado", "Walter")):
            try:
                rc.registrar(pasta, "utc", detector, "Hora em UTC", "use DateTime.UtcNow ou TimeProvider", quem)
                recusou = False
            except rc.RegraInvalida:
                recusou = True
            checar(f"registro recusado: detector {detector}, quem {quem!r}", recusou)
        checar("nada gravado com registro recusado", not (pasta / "decisoes-arquitetura.json").exists())
        regra = rc.registrar(pasta, "utc", "hora-local", "Hora em UTC", "use DateTime.UtcNow ou TimeProvider", "Walter")
        gravada = json.loads((pasta / "decisoes-arquitetura.json").read_text(encoding="utf-8"))["regras"]["utc"]
        checar("registro grava id, titulo, escopo, detector, conserto, quem, data, ativa",
               set(gravada) == {"id", "titulo", "escopo", "detector", "cobranca", "conserto", "quem", "data", "ativa"}
               and gravada["quem"] == "Walter" and gravada["ativa"] is True, str(gravada))
        plano = rc.registrar(pasta, "erro-com-campo", None, "Erro de entrada com campo",
                             "toda resposta de erro de validação identifica o campo e traz código estável", "Walter")
        checar("regra sem detector: registrada como cobrada no plano, com quem e conserto",
               plano["cobranca"] == "plano" and plano["detector"] is None and plano["quem"] == "Walter")
        checar("regra cobrada no plano não entra nas medidas e aparece em regras_do_plano",
               [r["id"] for r in rc.regras(pasta)] == ["utc"] and [r["id"] for r in rc.regras_do_plano(pasta)] == ["erro-com-campo"])
        try:
            rc.registrar(pasta, "erro-com-campo", None, "x", "y", "agente:claude")
            recusou = False
        except rc.RegraInvalida:
            recusou = True
        checar("regra cobrada no plano também exige humano em --quem", recusou)
        cli = subprocess.run([sys.executable, str(NUCLEO / "arquitetura.py"), "--regra", "sem-detector", "--titulo", "t",
                              "--conserto", "c", "--quem", "Walter"], cwd=raiz, env={**os.environ}, **UTF8)
        checar("arquitetura.py --regra sem --detector nem --cobrada-no-plano é recusado",
               cli.returncode == 2 and "--cobrada-no-plano" in cli.stdout, cli.stdout[-300:] + cli.stderr[-300:])
        cli = subprocess.run([sys.executable, str(NUCLEO / "arquitetura.py"), "--regra", "x", "--detector", "region",
                              "--cobrada-no-plano", "--titulo", "t", "--conserto", "c", "--quem", "Walter"],
                             cwd=raiz, env={**os.environ}, **UTF8)
        checar("arquitetura.py --detector e --cobrada-no-plano juntos é recusado",
               cli.returncode == 2 and "não andam juntos" in cli.stdout, cli.stdout[-300:] + cli.stderr[-300:])
        checar("a recusa não gravou nada no núcleo", not (NUCLEO / "decisoes-arquitetura.json").exists())
        cli = subprocess.run([sys.executable, str(NUCLEO / "arquitetura.py"), "--regra", "sem-region", "--detector", "region",
                              "--titulo", "Sem #region", "--conserto", "divida a classe"], cwd=raiz, env={**os.environ},
                             **UTF8)
        checar("arquitetura.py --regra sem --quem é recusado (2)", cli.returncode == 2 and "recusado" in cli.stdout,
               cli.stdout[-300:] + cli.stderr[-300:])

        # regime: intocado não é medido; tocado é medido inteiro; regra-adiada com decisão só não piora
        servico = raiz / "src" / "Loja.Svc.Application" / "Pedidos" / "PrazoService.cs"
        servico.parent.mkdir(parents=True)
        base = ("namespace Loja.Svc.Application.Pedidos;\n\npublic class PrazoService\n{\n"
                "    public System.DateTime Agora() => System.DateTime.Now;\n}\n")
        servico.write_text(base, encoding="utf-8")
        for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, check=True, **UTF8)
        rel = "src/Loja.Svc.Application/Pedidos/PrazoService.cs"
        shutil.copy2(NUCLEO / "regras_codigo.py", pasta / "regras_codigo.py")

        def medir(excecoes=None):
            violacoes, notas = v.etapa_estrutura(raiz, [rel], {}, excecoes or {})
            return [x["titulo"] for x in violacoes], notas

        titulos, _ = medir()
        checar("regime: arquivo intocado não é medido", titulos == [], str(titulos))
        servico.write_text(base.replace("public class", "\npublic class"), encoding="utf-8")
        titulos, notas = medir()
        checar("regime: tocado é medido inteiro (a ocorrência antiga reprova)",
               any(t.startswith("regra utc (Hora em UTC)") and "conserto: use DateTime.UtcNow" in t for t in titulos),
               str(titulos))
        checar("regime: nota das regras medidas", any("regras de arquitetura: 1 ativa" in n for n in notas), str(notas))
        trabalho = pasta / "trabalhos" / "t.md"
        trabalho.write_text(f"veredito: aprovado\n\n## Arquivos autorizados\n- `{rel}`\n\n## Exceções estruturais\n"
                            f"- `{rel}` — regra-adiada:utc — fora do escopo — decisão: Walter 2026-10-21\n", encoding="utf-8")
        excecoes, _ = v.excecoes_estruturais(pasta, "t")
        checar("exceção regra-adiada:<id> lida do trabalho", excecoes.get("regra-adiada:utc") == {rel}, str(excecoes))
        titulos, notas = medir(excecoes)
        checar("regime: regra-adiada com decisão passa em não piora", titulos == []
               and any("regra adiada, não piora" in n for n in notas), str(titulos) + str(notas))
        servico.write_text(base.replace("public class", "\npublic class")
                           .replace("System.DateTime.Now;", "System.DateTime.Now.Date > System.DateTime.Now ? default : default;"),
                           encoding="utf-8")
        titulos, _ = medir(excecoes)
        checar("regime: regra-adiada que piora reprova", any("adiada por decisão humana piorou: 1 → 2" in t for t in titulos),
               str(titulos))
        trabalho.write_text(trabalho.read_text(encoding="utf-8").replace("decisão: Walter 2026-10-21", "sem resposta"),
                            encoding="utf-8")
        excecoes, avisos = v.excecoes_estruturais(pasta, "t")
        checar("regime: regra-adiada sem decisão humana não vale", not excecoes.get("regra-adiada:utc") and avisos)
        novo = raiz / "src" / "Loja.Svc.Application" / "Pedidos" / "Relogio.cs"
        novo.write_text("namespace Loja.Svc.Application.Pedidos;\n\npublic class Relogio\n{\n"
                        "    public System.DateTime Agora() => System.DateTime.Now;\n}\n", encoding="utf-8")
        titulos, _ = v.etapa_estrutura(raiz, ["src/Loja.Svc.Application/Pedidos/Relogio.cs"], {}, {})
        checar("regime: arquivo novo é medido", any("regra utc" in x["titulo"] for x in titulos))
        rc.desativar(pasta, "utc", "Walter")
        titulos, notas_plano = medir()
        checar("validador avisa as regras cobradas no plano (sem medição) para o dossiê garantir",
               any("cobradas no plano, sem medição (1): erro-com-campo" in n for n in notas_plano), str(notas_plano))
        checar("regra desativada não é medida", not any("regra utc" in t for t in titulos), str(titulos))
        rc.registrar(pasta, "utc", "hora-local", "Hora em UTC", "use DateTime.UtcNow ou TimeProvider", "Walter")

        # /reuso → Reforma: o diagnóstico lista a regra violada e o conserto, por arquivo da lista
        diag = subprocess.run([sys.executable, str(NUCLEO / "estrutura_codigo.py"), "--raiz", str(raiz), rel],
                              cwd=raiz, **UTF8)
        checar("/reuso (Reforma): diagnóstico mostra a regra violada e o conserto",
               "regra utc (Hora em UTC)" in diag.stdout and "conserto: use DateTime.UtcNow" in diag.stdout,
               diag.stdout[-500:] + diag.stderr[-300:])
        inv = subprocess.run([sys.executable, str(NUCLEO / "estrutura_codigo.py"), "--raiz", str(raiz), "--regras",
                              "--inventario"], cwd=raiz, **UTF8)
        checar("inventário: lista por regra os arquivos que a violam hoje, sem reprovar",
               inv.returncode == 0 and "## utc — Hora em UTC · 2 arquivo(s)" in inv.stdout
               and "PrazoService.cs: 2 ocorrência(s) — linhas 6" in inv.stdout, inv.stdout[-600:] + inv.stderr[-300:])

        # regime não piora: o existente tocado não aumenta; o novo cumpre inteiro
        try:
            rc.registrar(pasta, "utc", "hora-local", "Hora em UTC", "use DateTime.UtcNow", "Walter",
                         parametros={"regime": "talvez"})
            recusou = False
        except rc.RegraInvalida:
            recusou = True
        checar("regime fora de reforma/nao-piora é recusado", recusou)
        rc.registrar(pasta, "utc", "hora-local", "Hora em UTC", "use DateTime.UtcNow ou TimeProvider", "Walter",
                     parametros={"regime": "nao-piora"})
        titulos, _ = medir()
        checar("não piora: tocado que aumentou as ocorrências reprova (1 → 2)",
               any("regra utc em regime não piora piorou: 1 → 2" in t for t in titulos), str(titulos))
        servico.write_text(base.replace("public class", "\npublic class"), encoding="utf-8")
        titulos, notas = medir()
        checar("não piora: tocado que manteve a antiga passa, com nota da ocorrência mantida",
               titulos == [] and any("regime não piora, ocorrências antigas mantidas" in n and "(utc: 1)" in n for n in notas),
               str(titulos) + str(notas))
        titulos, _ = v.etapa_estrutura(raiz, ["src/Loja.Svc.Application/Pedidos/Relogio.cs"], {}, {})
        checar("não piora: arquivo novo cumpre inteiro", any(x["titulo"].startswith("regra utc (Hora em UTC)") for x in titulos),
               str(titulos))
        diag = subprocess.run([sys.executable, str(NUCLEO / "estrutura_codigo.py"), "--raiz", str(raiz), rel],
                              cwd=raiz, **UTF8)
        checar("/reuso (Reforma): a regra em não piora avisa que a antiga pode ficar",
               "[não piora: a antiga pode ficar; não aumente]" in diag.stdout, diag.stdout[-400:])
        rc.registrar(pasta, "utc", "hora-local", "Hora em UTC", "use DateTime.UtcNow ou TimeProvider", "Walter",
                     parametros={"regime": "reforma"})
        checar("regime reforma é o padrão e não fica gravado",
               "regime" not in json.loads((pasta / "decisoes-arquitetura.json").read_text(encoding="utf-8"))["regras"]["utc"])

        # regras recomendadas: idempotentes, nunca sobrescrevem, cedem ao detector que o time já mede
        shutil.copy2(NUCLEO / "regras-recomendadas.json", pasta / "regras-recomendadas.json")
        recomendadas = json.loads((NUCLEO / "regras-recomendadas.json").read_text(encoding="utf-8"))
        checar("regras-recomendadas.json: todo detector existe e toda regra tem título e conserto",
               all(r["detector"] in rc.DETECTORES and r["titulo"].strip() and r["conserto"].strip()
                   for r in recomendadas["regras"]) and recomendadas["regime"] == "nao-piora")
        try:
            rc.aplicar_recomendadas(pasta, "agente:kiro")
            recusou = False
        except rc.RegraInvalida:
            recusou = True
        checar("recomendadas: agente não decide", recusou)
        rc.registrar(pasta, "meu-sync", "sync-over-async", "Sem bloqueio", "await", "Walter")
        rc.registrar(pasta, "token-estrito", "token-de-cancelamento", "Token sempre", "receba e repasse", "Walter")
        registradas, mantidas = rc.aplicar_recomendadas(pasta, "Walter")
        ids = {r["id"] for r in registradas}
        checar("recomendadas: cedem ao detector que o time já mede (sync-over-async; token-descartado cede ao estrito)",
               "sem-sync-over-async" not in ids and "sem-token-descartado" not in ids
               and len(registradas) == len(recomendadas["regras"]) - 2
               and all(r["regime"] == "nao-piora" and r["origem"] == "recomendada" for r in registradas),
               f"{sorted(ids)} {mantidas}")
        rc.desativar(pasta, "sem-catch-silencioso", "Walter")
        registradas, mantidas = rc.aplicar_recomendadas(pasta, "Ana")
        checar("recomendadas: aplicar de novo não registra nada e a desativada fica desativada",
               registradas == [] and any("sem-catch-silencioso: já registrada (desativada)" in m for m in mantidas)
               and not [r for r in rc.regras(pasta) if r["id"] == "sem-catch-silencioso"],
               str(mantidas))
    finally:
        shutil.rmtree(raiz, ignore_errors=True)

    # contrato por papel: proposto pela convenção dominante do repo, ratificado pelo humano, medido como regra
    nos = [{"id": f"A.C{i}CommandHandler", "nome": f"C{i}CommandHandler", "lang": "cs", "dono": "A",
            "tipo_declaracao_cs": "class_declaration", "modifiers": ["public", "sealed"],
            "bases": [f"ICommandHandler<C{i}Command, Result<Guid>>"], "arquivo": "src/App/C.cs"} for i in range(6)]
    nos += [{"id": "A.ForaCommandHandler", "nome": "ForaCommandHandler", "lang": "cs", "dono": "A",
             "tipo_declaracao_cs": "class_declaration", "modifiers": ["public"], "bases": [], "arquivo": "src/App/F.cs"}]
    nos += [{"id": f"A.P{i}Service", "nome": f"P{i}Service", "lang": "cs", "dono": "A", "tipo_declaracao_cs": "class_declaration",
             "modifiers": ["public"], "bases": [f"IP{i}Service"], "arquivo": "src/App/S.cs"} for i in range(5)]
    nos += [{"id": f"A.T{i}Service", "nome": f"T{i}Service", "lang": "cs", "dono": "A", "tipo_declaracao_cs": "class_declaration",
             "modifiers": ["public"], "bases": [], "arquivo": "tests/App.Tests/T.cs"} for i in range(9)]
    nos += [{"id": f"A.Q{i}Command", "nome": f"Q{i}Command", "lang": "cs", "dono": "A", "tipo_declaracao_cs": "record_declaration",
             "modifiers": ["public"], "bases": ["IRequest<Result>"], "arquivo": "src/App/Q.cs"} for i in range(4)]
    propostas = {p["sufixo"]: p for p in rc.propor_contratos(nos)}
    checar("contrato: propõe a convenção dominante (base, sealed) e lista quem está fora",
           propostas.get("CommandHandler", {}).get("bases") == ["ICommandHandler<,>"]
           and propostas["CommandHandler"].get("sealed") is True and propostas["CommandHandler"]["fora"] == ["ForaCommandHandler"],
           str(propostas.get("CommandHandler")))
    checar("contrato: classe que implementa a interface com o próprio nome vira I{Nome}",
           propostas.get("Service", {}).get("bases") == ["I{Nome}"], str(propostas.get("Service")))
    checar("contrato: teste não entra na convenção e papel com menos de 5 tipos não é proposto",
           propostas["Service"]["membros"] == 5 and "Command" not in propostas)
    contrato_ch = {"id": "contrato-commandhandler", "detector": "contrato-papel", "escopo": "**/*.cs",
                   "sufixos": ["CommandHandler"], "bases": ["ICommandHandler<,>"], "sealed": True}
    contrato_h = {"id": "contrato-handler", "detector": "contrato-papel", "escopo": "**/*.cs",
                  "sufixos": ["Handler"], "bases": ["IRequestHandler<,>"]}
    codigo_contrato = ("namespace A;\npublic class XCommandHandler : IFoo { public class Interno : IBar { } }\n"
                       "public sealed class YCommandHandler : ICommandHandler<Y, R> { }\n"
                       "public abstract class BaseCommandHandler { }\npublic class ZHandler { }\n")
    achados = rc.violacoes(codigo_contrato, "src/App/X.cs", [contrato_ch, contrato_h])
    checar("contrato: acusa base e sealed que faltam; abstrato, aninhado e quem cumpre ficam de fora",
           achados.get("contrato-commandhandler") == [(2, "XCommandHandler sem base ICommandHandler<,>, sealed")], str(achados))
    checar("contrato: sufixo mais longo vence (XCommandHandler não cai no contrato de Handler)",
           achados.get("contrato-handler") == [(5, "ZHandler sem base IRequestHandler<,>")], str(achados))
    checar("contrato: I{Nome} exige a interface com o nome da própria classe",
           rc.violacoes("public class PedidoService : IPedidoService { }\npublic class FreteService : IOutro { }\n",
                        "a.cs", [{"id": "c", "detector": "contrato-papel", "escopo": "**/*.cs", "sufixos": ["Service"],
                                  "bases": ["I{Nome}"]}]) == {"c": [(2, "FreteService sem base IFreteService")]})
    raiz_c = Path(tempfile.mkdtemp(prefix="validar-contrato-"))
    try:
        (raiz_c / ".harness").mkdir()
        try:
            rc.registrar(raiz_c / ".harness", "contrato-handler", "contrato-papel", "Contrato", "x", "Walter",
                         parametros={"sufixos": ["Handler"]})
            recusou = False
        except rc.RegraInvalida:
            recusou = True
        checar("contrato: sem exigência (bases, sealed ou record) é recusado", recusou)
        rc.registrar(raiz_c / ".harness", "contrato-handler", "contrato-papel", "Contrato do papel Handler", "implemente",
                     "Walter", parametros={"sufixos": ["Handler"], "bases": ["IRequestHandler<,>"], "sealed": True})
        handler = raiz_c / "src" / "Loja.Svc.Application" / "Pedidos" / "AprovarPedidoHandler.cs"
        handler.parent.mkdir(parents=True)
        base_h = ("namespace Loja.Svc.Application.Pedidos;\n\npublic class AprovarPedidoHandler\n{\n"
                  "    public int Handle(int x) => x;\n}\n")
        handler.write_text(base_h, encoding="utf-8")
        for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz_c, check=True, **UTF8)
        shutil.copy2(NUCLEO / "regras_codigo.py", raiz_c / ".harness" / "regras_codigo.py")
        rel_h = "src/Loja.Svc.Application/Pedidos/AprovarPedidoHandler.cs"
        titulos_h = lambda: [x["titulo"] for x in v.etapa_estrutura(raiz_c, [rel_h], {}, {})[0]]
        checar("contrato: arquivo intocado não é medido", titulos_h() == [], str(titulos_h()))
        handler.write_text(base_h.replace("=> x;", "=> x + 1;"), encoding="utf-8")
        checar("contrato: tocado reprova com o que falta e o conserto",
               any("regra contrato-handler" in x and "AprovarPedidoHandler sem base IRequestHandler<,>, sealed" in x
                   for x in titulos_h()), str(titulos_h()))
        handler.write_text(base_h.replace("public class AprovarPedidoHandler",
                                          "public sealed class AprovarPedidoHandler : IRequestHandler<AprovarPedido, int>")
                           .replace("=> x;", "=> x + 1;"), encoding="utf-8")
        checar("contrato: tocado que cumpre passa", not any("contrato-handler" in x for x in titulos_h()), str(titulos_h()))
    finally:
        shutil.rmtree(raiz_c, ignore_errors=True)

    # limites_por_papel: o papel decide linhas por arquivo e por tipo; padrão segue 300/250 e ninguém vem isento
    metodos = "".join(f"    public int M{i}(int x)\n    {{\n        return x + {i};\n    }}\n\n" for i in range(64))
    repo = f"namespace A;\n\npublic class PedidoRepository\n{{\n{metodos}}}\n"
    cfg_repo = {"limites_por_papel": {"multiplo": {"arquivo_linhas": 400, "tipo_linhas": 350}}}
    titulos = lambda nome, cfg: [x["titulo"] for x in e.avaliar(f"A/{nome}.cs", repo.replace("PedidoRepository", nome), None, cfg)]
    checar("limites_por_papel: padrão continua 300/250", any("limite 300" in t for t in titulos("PedidoRepository", {}))
           and any("limite 250" in t for t in titulos("PedidoRepository", {})))
    checar("limites_por_papel: o papel configurado ganha o próprio limite",
           not any("linhas (limite" in t for t in titulos("PedidoRepository", cfg_repo)), str(titulos("PedidoRepository", cfg_repo)))
    checar("limites_por_papel: outro papel segue no padrão",
           any("limite 300" in t for t in titulos("PedidoHelper", cfg_repo)))


def consultas_do_banco() -> None:
    print("\n=== consultas: índices, N+1, sargabilidade, pendência de tunagem e registro das verificadas")
    sys.path.insert(0, str(NUCLEO))
    import consultas_codigo as cc
    dbsets = {"Pedidos": "Pedido", "Itens": "ItemPedido"}
    snapshot = ('''partial class LojaDbContextModelSnapshot : ModelSnapshot { protected override void BuildModel(ModelBuilder modelBuilder) {
        modelBuilder.Entity("Loja.Domain.Pedido", b => { b.HasKey("Id"); b.HasIndex("ClienteId"); b.HasIndex("Numero").IsUnique();
            b.HasIndex("Status", "CriadoEm"); b.ToTable("Pedidos", (string)null);
            b.OwnsOne("Loja.Domain.Endereco", "Entrega", b1 => { b1.HasKey("PedidoId"); b1.HasIndex("Cep"); }); });
        modelBuilder.Entity("Loja.Domain.ItemPedido", b => { b.HasKey("Id"); b.HasIndex("PedidoId"); b.ToTable("ItensPedido"); });
        modelBuilder.Entity("Loja.Domain.Pedido", b => { b.HasOne("Loja.Domain.Cliente", null).WithMany().HasForeignKey("ClienteId"); });
    } }''')
    configuracao = ("public class ClienteConfiguration : IEntityTypeConfiguration<Cliente> { public void Configure(EntityTypeBuilder<Cliente> b) "
                    "{ b.ToTable(\"Clientes\"); b.HasKey(c => c.Id); b.HasIndex(c => new { c.Documento, c.Tipo }).IsUnique(); "
                    "b.HasOne(c => c.Empresa).WithMany().HasForeignKey(c => c.EmpresaId); } }\n"
                    "[Index(nameof(Email), IsUnique = true)]\npublic class Usuario { [Key] public int Codigo { get; set; } }")
    migracao = ("migrationBuilder.CreateTable(name: \"Faturas\", columns: t => new {}, constraints: table => { table.PrimaryKey(\"PK_Faturas\", x => x.Id); });\n"
                "migrationBuilder.CreateIndex(name: \"IX_Faturas_PedidoId\", table: \"Faturas\", column: \"PedidoId\");\n"
                "migrationBuilder.CreateIndex(name: \"IX_Faturas_A_B\", table: \"Faturas\", columns: new[] { \"A\", \"B\" }, unique: true);\n"
                "migrationBuilder.DropIndex(name: \"IX_Faturas_A_B\", table: \"Faturas\");")
    sql = ("CREATE TABLE [dbo].[Notas] (\n  [Id] INT NOT NULL PRIMARY KEY,\n  CONSTRAINT [FK_N] FOREIGN KEY ([PedidoId]) REFERENCES [dbo].[Pedidos]([Id]),\n"
           "  CONSTRAINT [UQ_N] UNIQUE ([Numero])\n);\nCREATE NONCLUSTERED INDEX [IX_Notas_Serie] ON [dbo].[Notas] ([Serie] ASC, [Numero] DESC);")
    dbsets_contexto = cc.dbsets_do_fonte("public DbSet<Pedido> Pedidos { get; set; } public DbSet<Loja.Cliente> Clientes => Set<Cliente>(); "
                                         "DbSet<Nota> Notas { get; set; } DbSet<Fatura> Faturas { get; set; }")
    checar("DbSets do contexto: propriedade → entidade", dbsets_contexto == {"Pedidos": "Pedido", "Clientes": "Cliente",
                                                                             "Notas": "Nota", "Faturas": "Fatura"}, str(dbsets_contexto))
    catalogo = cc.consolidar_indices(cc.indices_do_fonte("Migrations/LojaDbContextModelSnapshot.cs", snapshot)
                                     + cc.indices_do_fonte("Infra/ClienteConfiguration.cs", configuracao)
                                     + cc.indices_do_fonte("db/notas.sql", sql), dbsets_contexto)
    pedido = catalogo.get("Pedido", {})
    checar("snapshot: chave, índices (único e composto), tabela e FK; tipo próprio (OwnsOne) fica de fora",
           pedido.get("chave") == ["Id"] and [i["colunas"] for i in pedido.get("indices", [])] == [["ClienteId"], ["Numero"], ["Status", "CriadoEm"]]
           and pedido["indices"][1]["unico"] and pedido.get("tabela") == "Pedidos" and pedido.get("fks", [{}])[0].get("para") == "Cliente"
           and not any(i["colunas"] == ["Cep"] for i in pedido.get("indices", [])), str(pedido))
    cliente = catalogo.get("Cliente", {})
    checar("configuração fluente: chave, índice composto único, UK por HasAlternateKey e FK indexada por convenção",
           cliente.get("chave") == ["Id"] and cliente.get("indices", [{}])[0].get("colunas") == ["Documento", "Tipo"]
           and cliente.get("fks", [{}])[0].get("indexado") is True and cliente.get("fontes") == ["configuracao"], str(cliente))
    checar("atributo [Index] e [Key] na entidade", catalogo.get("Usuario", {}).get("chave") == ["Codigo"]
           and catalogo.get("Usuario", {}).get("indices", [{}])[0].get("colunas") == ["Email"], str(catalogo.get("Usuario")))
    nota = catalogo.get("Nota", {})
    checar("SQL: PK, FK (sem índice), UNIQUE e CREATE INDEX, ligados à entidade pelo nome da tabela",
           nota.get("chave") == ["Id"] and nota.get("fks", [{}])[0].get("indexado") is False and nota.get("uks", [{}])[0].get("colunas") == ["Numero"]
           and nota.get("indices", [{}])[0].get("colunas") == ["Serie", "Numero"], str(nota))
    fatura = cc.consolidar_indices(cc.indices_do_fonte("Migrations/2024_Inicial.cs", migracao), dbsets_contexto).get("Fatura", {})
    checar("migração sem snapshot: CreateIndex vale e DropIndex remove", fatura.get("chave") == ["Id"]
           and [i["colunas"] for i in fatura.get("indices", [])] == [["PedidoId"]], str(fatura))
    com_snapshot = cc.consolidar_indices(cc.indices_do_fonte("Migrations/2024_Inicial.cs", migracao)
                                         + cc.indices_do_fonte("Migrations/LojaDbContextModelSnapshot.cs", snapshot), dbsets_contexto)
    checar("com snapshot, a migração não conta (o snapshot é o estado final)", "Fatura" not in com_snapshot)

    codigo = '''namespace Loja;
public class PedidoConsultas(LojaDbContext _context, IPedidoRepository _repo, IMediator _mediator)
{
    public async Task<List<Resumo>> Listar(Guid clienteId, CancellationToken ct)
    {
        var pedidos = await _context.Pedidos.AsNoTracking().Where(p => p.ClienteId == clienteId && p.Nome.ToLower() == "x")
            .OrderBy(p => p.CriadoEm).ToListAsync(ct);
        foreach (var p in pedidos)
        {
            var itens = await _context.Itens.Where(i => i.PedidoId == p.Id).ToListAsync(ct);
            var outro = await _repo.ObterPorIdAsync(p.Id, ct);
            await _context.SaveChangesAsync(ct);
            var cliente = await _mediator.Send(new ObterClienteQuery(p.ClienteId), ct);
        }
        var emMemoria = pedidos.Where(p => p.Total > 10).ToList();
        await Task.WhenAll(pedidos.Select(async p => await _repo.ObterPorIdAsync(p.Id, ct)));
        var projetado = await _context.Pedidos.Select(p => new { p.Id, Qtd = _context.Itens.Count(i => i.PedidoId == p.Id) }).ToListAsync(ct);
        var ano = await _context.Pedidos.Where(p => p.CriadoEm.Year == 2024 && p.Valor * 2 > 10).CountAsync(ct);
        var porStatus = await _context.Pedidos.Where(p => p.Status == 1).ToListAsync(ct);
        var paginado = await _context.Pedidos.OrderBy(p => p.Numero).Skip(10).Take(10).ToListAsync(ct);
        while (await leitor.ReadAsync(ct)) { var pagina = await _repo.ListarPaginaAsync(n++, ct); }
        return null;
    }
}
'''
    lista = cc.consultas(codigo, dbsets)
    por_linha = {c["linha"]: c for c in lista}
    checar("consultas: cadeias que vão ao banco, e a lista em memória não entra",
           sorted(por_linha) == [6, 10, 17, 18, 19, 20] and all(c["entidade"] in ("Pedido", "ItemPedido") for c in lista), str(sorted(por_linha)))
    checar("consultas: colunas filtradas, ordenação e paginação", por_linha[6]["filtros"] == ["ClienteId", "Nome"]
           and por_linha[6]["ordem"] == ["CriadoEm"] and por_linha[20]["paginada"] and por_linha[20]["ordem"] == ["Numero"])
    checar("não-sargável: função e cálculo sobre a coluna (ToLower, .Year, Valor * 2)",
           [x[1].split(" — ")[0] for x in por_linha[6]["nao_sargavel"]] == ["p.Nome.ToLower()"]
           and len(por_linha[18]["nao_sargavel"]) == 2, str(por_linha[18]["nao_sargavel"]))
    n1 = cc.n_mais_um(codigo, None, dbsets)
    checar("N+1: consulta, repositório, SaveChanges e query do mediator no laço; WhenAll em paralelo",
           [l for l, _ in n1] == [10, 11, 12, 13, 16] and "SaveChanges" in n1[2][1] and "paralelo" in n1[4][1], str(n1))
    checar("N+1: subconsulta dentro da projeção do EF e laço while (paginação) não são N+1", 17 not in [l for l, _ in n1]
           and 21 not in [l for l, _ in n1])
    checar("N+1: só nos métodos criados ou alterados", cc.n_mais_um(codigo, {("PedidoConsultas", "Outro")}, dbsets) == [])
    formas = [
        ("PedidoService", "return await db.Pedidos.Include(p => p.Itens).Include(p => p.Pagamentos).ToListAsync(ct);",
         "explosão cartesiana", None),
        ("PedidoService", "return await db.Pedidos.Include(p => p.Itens).Include(p => p.Pagamentos).AsSplitQuery().ToListAsync(ct);",
         None, None),
        ("PedidoService", "return await db.Pedidos.Include(p => p.Itens).Include(p => p.Pagamentos).ToListAsync(ct);",
         None, {"split_global": True}),
        ("PedidoService", "return await db.Pedidos.Include(p => p.Itens).ThenInclude(i => i.Fotos).ToListAsync(ct);",
         "explosão cartesiana", None),
        ("PedidoService", "return await db.Pedidos.Include(p => p.Itens).ThenInclude(i => i.Produto).Include(p => p.Cliente)"
                          ".ToListAsync(ct);", None, None),
        ("PedidoService", "return await db.Pedidos.Include(p => p.Itens.Where(i => i.Ativo)).Include(\"Pagamentos\").ToListAsync(ct);",
         "explosão cartesiana", None),
        ("PedidoQueries", "return await db.Pedidos.Where(p => p.Id > 0).ToListAsync(ct);", "leitura rastreada", None),
        ("PedidoQueries", "return await db.Pedidos.AsNoTracking().Where(p => p.Id > 0).ToListAsync(ct);", None, None),
        ("PedidoQueries", "return await db.Pedidos.Where(p => p.Id > 0).Select(p => new { p.Id }).ToListAsync(ct);", None, None),
        ("PedidoQueries", "return await db.Pedidos.Where(p => p.Id > 0).ToListAsync(ct);", None, {"notracking_global": True}),
        ("PedidoService", "return await db.Pedidos.Where(p => p.Id > 0).ToListAsync(ct);", None, None),
        ("PedidoQueries", "return await db.Pedidos.CountAsync(p => p.Id > 0, ct);", None, None),
        ("PedidoService", "return await db.Pedidos.CountAsync(p => p.ClienteId == 1, ct) > 0;", "contagem para saber se existe", None),
        ("PedidoService", "return 0 < await db.Pedidos.CountAsync(p => p.ClienteId == 1, ct);", "contagem para saber se existe", None),
        ("PedidoService", "return await db.Pedidos.CountAsync(p => p.ClienteId == 1, ct) == 1;", None, None),
        ("PedidoService", "return db.Pedidos.ToList().Where(p => p.Ativo).ToList();", "filtro em memória", None),
        ("PedidoService", "return (await db.Pedidos.ToListAsync(ct)).Where(p => p.Ativo).ToList();", "filtro em memória", None),
        ("PedidoService", "var todos = await db.Pedidos.ToListAsync(ct); return todos.OrderBy(p => p.Data).Take(10).ToList();",
         "filtro em memória", None),
        ("PedidoService", "return db.Pedidos.AsEnumerable().Where(p => p.Ativo).ToList();", "filtro em memória", None),
        ("PedidoService", "var doCliente = await db.Pedidos.Where(p => p.ClienteId == 1).ToListAsync(ct); "
                          "return doCliente.Where(p => p.Ativo).ToList();", None, None),
    ]
    erradas = []
    for classe, corpo, espera, fatos in formas:
        fonte = "public class " + classe + "(LojaDbContext db) { public async Task<object> M(CancellationToken ct) { " + corpo + " } }"
        achados = [m for q in cc.consultas(fonte, dbsets) for m in cc.formas_caras(q, {"Itens", "Pagamentos", "Fotos"}, fatos)]
        if not ((espera is None and not achados) or (espera and len(achados) == 1 and espera in achados[0])):
            erradas.append((corpo[:60], achados))
    checar(f"formas caras: {len(formas)} casos (Include de coleções, rastreio na leitura, Count > 0, filtro em memória)",
           not erradas, str(erradas))
    checar("formas caras: repositório com especificação decide o rastreio no spec — não é acusado",
           not [m for q in cc.consultas(
               "public class H(IReadRepository<Pedido> repository) { public async Task<Pedido?> Handle(ObterPedidoQuery q, "
               "CancellationToken ct) => await repository.FirstOrDefaultAsync(new PedidoPorIdSpec(q.Id), ct); }", dbsets)
                for m in cc.formas_caras(q, set())])
    checar("formas caras: leitura rastreada vale para o método que recebe uma *Query",
           any("leitura rastreada" in m for q in cc.consultas(
               "public class H(LojaDbContext db) { public Task<List<Pedido>> Handle(ObterPedidosQuery q, CancellationToken ct)"
               " => db.Pedidos.Where(p => p.Id > 0).ToListAsync(ct); }", dbsets) for m in cc.formas_caras(q, set())))
    asenum = cc.consultas("public class S(LojaDbContext db) { public List<Pedido> M() => "
                          "db.Pedidos.AsEnumerable().Where(p => p.Nome.ToLower() == \"a\").ToList(); }", dbsets)
    checar("depois do AsEnumerable nada é SQL: não vira filtro de índice nem não-sargável",
           asenum and asenum[0]["filtros"] == [] and asenum[0]["nao_sargavel"] == [], str(asenum))
    composta = cc.consultas(
        "public class PedidoQueries(LojaDbContext db) { public async Task<object> M(string? nome, CancellationToken ct) { "
        "var consulta = db.Pedidos.AsNoTracking().Where(p => p.Ativo); "
        "if (nome is not null) { consulta = consulta.Where(p => p.Nome.ToLower() == nome); } "
        "return await consulta.OrderBy(p => p.CriadoEm).Take(20).ToListAsync(ct); } }", dbsets)
    checar("consulta montada na variável (filtro condicional): tabela, filtros, ordem, rastreio e não-sargável do que ela acumulou",
           len(composta) == 1 and composta[0]["entidade"] == "Pedido" and composta[0]["filtros"] == ["Ativo", "Nome"]
           and composta[0]["ordem"] == ["CriadoEm"] and len(composta[0]["nao_sargavel"]) == 1 and not composta[0]["rastreada"],
           str(composta))
    em_cadeia = cc.consultas(
        "public class PedidoService(LojaDbContext db) { public async Task<object> M(CancellationToken ct) { "
        "var inicial = db.Pedidos.Include(p => p.Itens); var completa = inicial.Include(p => p.Pagamentos); "
        "return await completa.Where(p => p.Ativo).ToListAsync(ct); } }", dbsets)
    checar("variável alimentada por outra: os Include das duas somam (explosão cartesiana)",
           any("explosão cartesiana" in m for q in em_cadeia for m in cc.formas_caras(q, {"Itens", "Pagamentos"})), str(em_cadeia))
    materializada = cc.consultas(
        "public class PedidoService(LojaDbContext db) { public int M() { var lista = db.Pedidos.ToList(); "
        "return lista.Where(p => p.Ativo).Count(); } }", dbsets)
    checar("variável que guardou o ToList não é consulta: o Where dela é memória (só a primeira vai ao banco)",
           len(materializada) == 1 and materializada[0]["filtros"] == [] and materializada[0]["em_memoria"], str(materializada))

    def hash_composta(filtro: str) -> str:
        return cc.consultas("public class S(LojaDbContext db) { public Task<List<Pedido>> M(bool a, CancellationToken ct) { "
                            "var q = db.Pedidos.AsNoTracking(); if (a) { q = q.Where(p => " + filtro + "); } "
                            "return q.ToListAsync(ct); } }", dbsets)[0]["hash"]
    direta = "db.Pedidos.Where(p => p.Id > 0).ToListAsync(ct)"
    checar("hash: a consulta composta muda com o filtro condicional; a direta continua o hash do próprio texto",
           hash_composta("p.Ativo") != hash_composta("p.ClienteId == 1")
           and cc.consultas("public class S(LojaDbContext db) { public Task<List<Pedido>> M(CancellationToken ct) => "
                            + direta + "; }", dbsets)[0]["hash"]
           == hashlib.sha256(cc.RE_ESPACO.sub("", direta).encode("utf-8")).hexdigest()[:16])
    por_membro = [q["dbset"] for q in cc.consultas(
        "public class S(Servicos services) { public async Task<object> M(CancellationToken ct) { "
        "var a = await this._db.Pedidos.Where(p => p.Id > 0).ToListAsync(ct); "
        "return await services.Context.Pedidos.Where(p => p.Id > 0).ToListAsync(ct); } }", dbsets)]
    checar("DbSet acessado por propriedade do contexto (this._db.Pedidos, services.Context.Pedidos)",
           por_membro == ["Pedidos", "Pedidos"], str(por_membro))
    prefixo = cc.consultas("public class S(LojaDbContext db) { public Task<List<Pedido>> M(string n) => "
                           "db.Pedidos.Where(p => p.Nome.StartsWith(n) && p.Itens.Any(i => i.Ativo)).ToListAsync(); }", dbsets)
    checar("StartsWith é filtro sargável na coluna (LIKE 'x%', usa índice); método de coleção (Itens.Any) não é coluna",
           prefixo and prefixo[0]["filtros"] == ["Nome"] and not prefixo[0]["nao_sargavel"], str(prefixo))
    checar("catálogo: navegações de coleção vêm das propriedades (coleção de tipo primitivo não conta)",
           cc.colecoes_do_fonte("public class Pedido { public ICollection<ItemPedido> Itens { get; set; } = new List<ItemPedido>(); "
                                "public List<string> Tags { get; set; } private readonly List<Pagamento> _pagamentos = new(); "
                                "public IReadOnlyCollection<Pagamento> Pagamentos => _pagamentos.AsReadOnly(); "
                                "public Dictionary<string, List<int>> Mapa { get; set; } }") == {"Itens", "Pagamentos"})
    checar("métodos alterados: só o que mudou", cc.metodos_alterados(codigo, codigo) == set()
           and cc.metodos_alterados(codigo, codigo.replace("var porStatus", "var porStatusAntigo")) == {("PedidoConsultas", "Listar")})
    alteradas = cc.consultas_alteradas(lista, cc.consultas(codigo.replace("p.Status == 1", "p.Status == 2"), dbsets))
    checar("consulta alterada é a que mudou de texto", [c["linha"] for c in alteradas] == [19], str([c["linha"] for c in alteradas]))

    conhecidos = {"Pedido": {"chave": ["Id"], "indices": [{"colunas": ["ClienteId"]}, {"colunas": ["Status", "CriadoEm"]}],
                             "uks": [], "fks": [], "fontes": ["snapshot"]},
                  "Cliente": {"chave": ["Id"], "indices": [{"colunas": ["Documento"]}], "uks": [], "fks": [], "fontes": ["configuracao"]}}
    q = lambda entidade, filtros=(), ordem=(), paginada=False: {"entidade": entidade, "filtros": list(filtros), "ordem": list(ordem),
                                                               "paginada": paginada, "sql_bruto": False}
    tipo = lambda c: (cc.avaliar_indices(c, conhecidos) or {}).get("tipo")
    checar("índice: filtro coberto pela coluna líder passa; PK por convenção passa", tipo(q("Pedido", ["ClienteId"])) is None
           and tipo(q("Pedido", ["Id"])) is None and tipo(q("Pedido", ["Status"])) is None)
    checar("índice: filtro sem índice que o abra (fonte confiável) é pendência sem-indice; ordenação paginada também",
           tipo(q("Pedido", ["Valor"])) == "sem-indice" and tipo(q("Pedido", ordem=["Numero"], paginada=True)) == "sem-indice")
    checar("índice: entidade sem informação → índices desconhecidos (pergunta ao humano)", tipo(q("Fatura", ["Numero"])) == "indices-desconhecidos")
    checar("índice: só configuração fluente não prova o banco → pergunta em vez de afirmar falta",
           tipo(q("Cliente", ["Nome"])) == "indices-desconhecidos" and tipo(q("Cliente", ["Documento"])) is None)
    checar("índice: sem filtro nem ordenação paginada não há o que perguntar", tipo(q("Pedido")) is None)

    raiz = Path(tempfile.mkdtemp(prefix="validar-consultas-"))
    try:
        pasta = raiz / ".harness"
        (pasta / "trabalhos").mkdir(parents=True)
        (pasta / cc.ARQUIVO_INFORMADOS).write_text(json.dumps({"Fatura": {"tabela": "Faturas", "chave": ["Id"],
                                                                           "indices": [{"colunas": ["Numero"]}], "fonte": "Walter 2026-12-06"}}),
                                                  encoding="utf-8")
        conhecidos2 = cc.indices_conhecidos({"indices": conhecidos}, pasta)
        checar("índices informados pelo humano somam ao catálogo e respondem a pergunta",
               tipo(q("Fatura", ["Numero"])) == "indices-desconhecidos" and cc.avaliar_indices(q("Fatura", ["Numero"]), conhecidos2) is None
               and any(str(f).startswith("informado") for f in conhecidos2["Fatura"]["fontes"]))
        cc.registrar_verificadas(pasta, [{"arquivo": "a.cs", "hash": "h1", "indices_hash": "x"}])
        cc.registrar_verificadas(pasta, [{"arquivo": "a.cs", "hash": "h1", "indices_hash": "y"}])
        checar("registro das verificadas: o mais recente vale", cc.verificadas(pasta)[("a.cs", "h1")]["indices_hash"] == "y")
        checar("hash dos índices muda quando um índice some", cc.hash_indices(conhecidos["Pedido"]) !=
               cc.hash_indices({**conhecidos["Pedido"], "indices": conhecidos["Pedido"]["indices"][:1]}))
    finally:
        shutil.rmtree(raiz, ignore_errors=True)

    print("\n=== consultas no fluxo do validador: reprova N+1, pede registro da não tunada, grava a verificada no fechamento")
    import argparse
    import io
    from contextlib import redirect_stdout
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    raiz = Path(tempfile.mkdtemp(prefix="validar-consultas-fluxo-"))
    try:
        pasta = raiz / ".harness"
        (pasta / "trabalhos").mkdir(parents=True)
        (pasta / "catalogo.json").write_text(json.dumps({"dbsets": {"Pedidos": "Pedido"}, "indices": {
            "Pedido": {"tabela": "Pedidos", "chave": ["Id"], "indices": [{"colunas": ["ClienteId"]}], "uks": [], "fks": [],
                       "fontes": ["snapshot"]}}}), encoding="utf-8")
        rel = "src/Loja.Infra/PedidoConsultas.cs"
        (raiz / rel).parent.mkdir(parents=True)
        base = ("namespace Loja.Infra;\npublic class PedidoConsultas(LojaDbContext _context)\n{\n"
                "    public Task<List<Pedido>> DoCliente(Guid id, CancellationToken ct) =>\n"
                "        _context.Pedidos.AsNoTracking().Where(p => p.ClienteId == id).ToListAsync(ct);\n}\n")
        (raiz / rel).write_text(base, encoding="utf-8")
        for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, check=True, **UTF8)
        v.detectar_pilha = lambda *a, **k: "dotnet"
        v.checar_ambiente = lambda *a, **k: None
        v.build_dotnet = lambda *a, **k: []
        v.fora_do_escopo = lambda *a, **k: []
        v.testes_dotnet = lambda *a, **k: ([], 1, None)
        v.testes_direcionados = lambda *a, **k: None
        v.etapa_estrutura = lambda *a, **k: ([], [])
        v.etapa_estilo = lambda *a, **k: ([], [])
        trabalho = pasta / "trabalhos" / "t.md"
        lista = f"veredito: aprovado\n\n## Arquivos autorizados\n- `{rel}`\n"
        trabalho.write_text(lista, encoding="utf-8")

        def validar(fechamento: bool) -> tuple[int, str]:
            (pasta / "trabalhos/t.rodadas.json").unlink(missing_ok=True)
            args = argparse.Namespace(raiz=str(raiz), trabalho="t", unidade="u", nova_unidade=True, meta=None,
                                      sem_cobertura=True, fechamento=fechamento)
            saida = io.StringIO()
            with redirect_stdout(saida):
                codigo = v.executar(args)
            return codigo, saida.getvalue()

        laco = base.replace("    public Task<List<Pedido>> DoCliente",
                            "    public async Task Todos(List<Guid> ids, CancellationToken ct)\n    {\n"
                            "        foreach (var id in ids) { var p = await _context.Pedidos.FirstOrDefaultAsync(x => x.Id == id, ct); }\n"
                            "    }\n    public Task<List<Pedido>> DoCliente")
        (raiz / rel).write_text(laco, encoding="utf-8")
        codigo, saida = validar(False)
        checar("fluxo: consulta em laço num método novo reprova com a saída 6", codigo == 6 and "N+1" in saida, saida[-500:])
        (raiz / rel).write_text(base, encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: arquivo sem mudança nas consultas não pede nada", codigo == 0 and "CONSULTAS NÃO TUNADAS" not in saida, saida[-300:])
        nova = base.replace("p => p.ClienteId == id", "p => p.Valor > 10")
        (raiz / rel).write_text(nova, encoding="utf-8")
        codigo, saida = validar(False)
        checar("fluxo: consulta alterada sem índice no filtro vira pendência (rodada comum segue)",
               codigo == 0 and "CONSULTAS NÃO TUNADAS (1)" in saida and "PedidoConsultas.DoCliente" in saida, saida[-500:])
        codigo, saida = validar(True)
        checar("fluxo: no fechamento, consulta não tunada sem registro em `## Consultas` sai 8", codigo == 8, saida[-400:])
        trabalho.write_text(lista + "\n## Consultas\n### PedidoConsultas.DoCliente\n- índices: só PK e ClienteId; Valor sem índice, "
                            "tabela pequena (decisão: Walter)\n- N+1: teste de contagem 1×10 `DoCliente_ContagemConstante`\n"
                            "- SQL gerado (ToQueryString): SELECT ... WHERE Valor > 10\n", encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: registro incompleto diz o que falta (LINQ × SQL)", codigo == 8 and "LINQ × SQL" in saida, saida[-400:])
        trabalho.write_text(lista + "\n## Consultas\n### PedidoConsultas.DoCliente\n- índices: só PK e ClienteId; Valor sem índice, "
                            "tabela pequena (decisão: Walter)\n- N+1: teste de contagem 1×10 `DoCliente_ContagemConstante`\n"
                            "- SQL gerado (ToQueryString): SELECT ... WHERE Valor > 10\n"
                            "- LINQ × SQL bruto: mesmo plano e 2 leituras lógicas nos dois; fica o LINQ\n", encoding="utf-8")
        codigo, saida = validar(True)
        registro = (pasta / "consultas-verificadas.jsonl")
        checar("fluxo: registro completo passa e o fechamento grava a consulta verificada",
               codigo == 0 and registro.exists() and "consultas verificadas registradas: 1" in saida, saida[-400:])
        trabalho.write_text(lista, encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: consulta já verificada com os mesmos índices não volta a pedir registro",
               codigo == 0 and "1 já verificada" in saida and "CONSULTAS NÃO TUNADAS" not in saida, saida[-400:])
        (pasta / "catalogo.json").write_text(json.dumps({"dbsets": {"Pedidos": "Pedido"}, "indices": {
            "Pedido": {"tabela": "Pedidos", "chave": ["Id"], "indices": [], "uks": [], "fks": [], "fontes": ["snapshot"]}}}), encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: índice removido desde a verificação faz a consulta voltar como pendência", codigo == 8
               and "CONSULTAS NÃO TUNADAS" in saida, saida[-400:])
        trabalho.write_text(lista + "\n## Exceções estruturais\n- `" + rel + "` — consulta-aceita — lote intencional — decisão: Walter 2026-12-06\n",
                            encoding="utf-8")
        (raiz / rel).write_text(laco, encoding="utf-8")
        codigo, saida = validar(False)
        checar("fluxo: consulta-aceita (decisão humana) libera o laço intencional", codigo == 0 and "N+1" not in saida, saida[-400:])

        trabalho.write_text(lista, encoding="utf-8")
        caro = base.replace("_context.Pedidos.AsNoTracking().Where(p => p.ClienteId == id).ToListAsync(ct)",
                            "_context.Pedidos.Include(p => p.Itens).Include(p => p.Pagamentos)"
                            ".Where(p => p.ClienteId == id).ToListAsync(ct)")
        (raiz / rel).write_text(caro, encoding="utf-8")
        codigo, saida = validar(False)
        checar("fluxo: catálogo sem navegações de coleção (anterior à 2.14) avisa que a explosão cartesiana não foi avaliada",
               "explosão cartesiana não avaliada" in saida and "leitura rastreada" in saida and codigo == 6, saida[-600:])
        catalogo = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8"))
        (pasta / "catalogo.json").write_text(json.dumps({**catalogo, "colecoes": ["Itens", "Pagamentos"]}), encoding="utf-8")
        codigo, saida = validar(False)
        checar("fluxo: consulta alterada com Include de duas coleções e leitura rastreada no lado de leitura reprova (6)",
               codigo == 6 and "explosão cartesiana em PedidoConsultas.DoCliente" in saida
               and "leitura rastreada em PedidoConsultas.DoCliente" in saida, saida[-700:])
        (raiz / rel).write_text(caro.replace(".Where(p => p.ClienteId == id)", ".AsSplitQuery().AsNoTracking()"
                                             ".Where(p => p.ClienteId == id)"), encoding="utf-8")
        codigo, saida = validar(False)
        checar("fluxo: AsSplitQuery e AsNoTracking resolvem as duas", "explosão cartesiana" not in saida
               and "leitura rastreada" not in saida, saida[-500:])
        (pasta / "catalogo.json").write_text(json.dumps(catalogo), encoding="utf-8")

        mensageria = ("namespace Loja.App;\npublic class AprovarHandler(LojaDbContext db, IPublishEndpoint publishEndpoint)\n{\n"
                      "    public async Task Handle(Guid id, CancellationToken ct)\n    {\n        await db.SaveChangesAsync(ct);\n"
                      "        await publishEndpoint.Publish(new PedidoAprovado(id), ct);\n    }\n}\n")
        rel2 = "src/Loja.App/AprovarHandler.cs"
        (raiz / rel2).parent.mkdir(parents=True)
        (raiz / rel2).write_text(mensageria, encoding="utf-8")
        (raiz / rel).write_text(base, encoding="utf-8")
        lista2 = f"veredito: aprovado\n\n## Arquivos autorizados\n- `{rel}`\n- `{rel2}`\n"
        trabalho.write_text(lista2, encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: plano que commita e publica sem `## Consistência e cancelamento` sai 8 no fechamento",
               codigo == 8 and "CONSISTÊNCIA E CANCELAMENTO" in saida, saida[-400:])
        trabalho.write_text(lista2 + "\n## Consistência e cancelamento\n- transação: fecha no SaveChangesAsync do handler\n"
                            "- cancelamento: o CancellationToken vale até o commit\n- outbox do MassTransit na mesma transação; "
                            "consumidor idempotente\n- saga: não precisa (um agregado, sem compensação)\n", encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: com a seção completa, segue", codigo == 0, saida[-400:])

        processo = ("namespace Loja.App;\npublic sealed class GerenciadorDeProcessos : BackgroundService\n{\n"
                    "    private readonly ConcurrentDictionary<Guid, int> _etapas = new();\n\n"
                    "    protected override Task ExecuteAsync(CancellationToken stoppingToken)\n    {\n"
                    "        _etapas[Guid.NewGuid()] = 1;\n        return Task.CompletedTask;\n    }\n}\n")
        rel3 = "src/Loja.App/GerenciadorDeProcessos.cs"
        (raiz / rel3).write_text(processo, encoding="utf-8")
        lista3 = f"veredito: aprovado\n\n## Arquivos autorizados\n- `{rel}`\n- `{rel3}`\n"
        trabalho.write_text(lista3, encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: processo em memória (sem commit nem broker) exige a seção com o estado do processo (8)",
               codigo == 8 and "processo de fundo, fila ou estado de vida longa" in saida
               and "estado do processo" in saida and "GerenciadorDeProcessos.cs:4" in saida, saida[-500:])
        trabalho.write_text(lista3 + "\n## Consistência e cancelamento\n- transação: cada transição do processo fecha num "
                            "SaveChangesAsync\n- cancelamento: stoppingToken até o commit da transição\n- idempotente: a etapa "
                            "confere o estado antes de agir\n- saga: não (um serviço, sem compensação)\n", encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: seção sem dizer de onde o processo retoma após reiniciar ainda sai 8",
               codigo == 8 and "estado do processo" in saida, saida[-400:])
        trabalho.write_text(lista3 + "\n## Consistência e cancelamento\n- transação: cada transição do processo fecha num "
                            "SaveChangesAsync\n- cancelamento: stoppingToken até o commit da transição\n- idempotente: a etapa "
                            "confere o estado antes de agir\n- saga: não (um serviço, sem compensação)\n- estado: tabela "
                            "Processos; ao reiniciar, o worker retoma do banco os que estão em andamento\n", encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: com o estado do processo respondido, segue", codigo == 0, saida[-400:])

        escrita = ("namespace Loja.App;\npublic sealed class CadastrarClienteHandler(IClienteRepositorio repositorio)\n{\n"
                   "    public async Task Handle(string documento, CancellationToken ct)\n    {\n"
                   "        if (await repositorio.ExisteAsync(documento, ct))\n"
                   "            throw new RegraDeNegocioException(\"documento já cadastrado\");\n"
                   "        await repositorio.AdicionarAsync(Cliente.Criar(documento), ct);\n    }\n}\n")
        rel4 = "src/Loja.App/CadastrarClienteHandler.cs"
        (raiz / rel4).write_text(escrita, encoding="utf-8")
        lista4 = f"veredito: aprovado\n\n## Arquivos autorizados\n- `{rel}`\n- `{rel4}`\n"
        trabalho.write_text(lista4, encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: verificar e depois gravar no mesmo alvo exige a seção só com o comando atômico (8), sem regra registrada",
               codigo == 8 and "verifica e depois grava no mesmo alvo" in saida
               and "escrita que depende de leitura (o comando atômico" in saida and "CadastrarClienteHandler.cs:8" in saida
               and "estado do processo" not in saida and "saga" not in saida.split("não cobre:")[-1], saida[-500:])
        trabalho.write_text(lista4 + "\n## Consistência e cancelamento\n- escrita que depende de leitura: índice único em "
                            "Clientes(Documento); a violação (23505) vira o mesmo erro de negócio do ExisteAsync\n",
                            encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: com o índice único e a violação respondidos, segue", codigo == 0, saida[-400:])
        (raiz / rel4).write_text(escrita.replace(
            "        await repositorio.AdicionarAsync(Cliente.Criar(documento), ct);\n",
            "        try { await repositorio.AdicionarAsync(Cliente.Criar(documento), ct); }\n"
            "        catch (DbUpdateException e) when (e.InnerException is PostgresException { SqlState: \"23505\" })\n"
            "        { throw new RegraDeNegocioException(\"documento já cadastrado\"); }\n"), encoding="utf-8")
        trabalho.write_text(lista4, encoding="utf-8")
        codigo, saida = validar(True)
        checar("fluxo: com a violação de unicidade tratada no código, a seção não é exigida", codigo == 0, saida[-400:])
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


def contrato_de_erro_do_plano() -> None:
    print("\n=== contrato de erro: plano com porta HTTP ou validação de entrada precisa da seção (A1)")
    import argparse
    import io
    from contextlib import redirect_stdout
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    raiz = Path(tempfile.mkdtemp(prefix="validar-erro-"))
    try:
        pasta = raiz / ".harness"
        (pasta / "trabalhos").mkdir(parents=True)
        controller = "src/Loja.Api/Pedidos/PedidosController.cs"
        servico = "src/Loja.Application/Pedidos/PrazoService.cs"
        (raiz / controller).parent.mkdir(parents=True)
        (raiz / servico).parent.mkdir(parents=True)
        (raiz / controller).write_text("namespace Loja.Api.Pedidos;\n[ApiController]\npublic class PedidosController : ControllerBase\n"
                                       "{\n    [HttpPost]\n    public IActionResult Criar() => Ok();\n}\n", encoding="utf-8")
        (raiz / servico).write_text("namespace Loja.Application.Pedidos;\npublic class PrazoService { public int Dias() => 1; }\n",
                                    encoding="utf-8")
        trabalho = pasta / "trabalhos" / "t.md"
        trabalho.write_text("veredito: aprovado\n\n## Arquivos autorizados\n", encoding="utf-8")
        portas, faltas = v.contrato_de_erro(raiz, pasta, "t", [servico])
        checar("plano sem porta HTTP nem validação não exige a seção", portas == [] and faltas == [])
        portas, faltas = v.contrato_de_erro(raiz, pasta, "t", [controller, servico])
        checar("plano com controller sem a seção: falta tudo", portas == [controller] and len(faltas) == 5, str(faltas))
        trabalho.write_text("veredito: aprovado\n\n## Contrato de erro\n- formato: ProblemDetails (RFC 9457) com `errors`\n"
                            "- campo: `errors[campo]` aponta a propriedade do corpo\n", encoding="utf-8")
        _, faltas = v.contrato_de_erro(raiz, pasta, "t", [controller])
        checar("seção incompleta lista só o que falta (código, status, front)",
               faltas == ["código estável", "status HTTP", "o que o front faz"], str(faltas))
        trabalho.write_text("veredito: aprovado\n\n## Contrato de erro\n- formato: ProblemDetails com `errors`\n"
                            "- campo: `errors[campo]` aponta a propriedade\n- código estável: `PEDIDO_CLIENTE_INVALIDO`\n"
                            "- status HTTP: 422\n- front: mostra a mensagem sob o campo e foca nele\n", encoding="utf-8")
        _, faltas = v.contrato_de_erro(raiz, pasta, "t", [controller])
        checar("seção completa passa", faltas == [], str(faltas))
        (raiz / "src/Loja.Application/Pedidos/PedidoValidator.cs").write_text(
            "namespace Loja.Application.Pedidos;\npublic class PedidoValidator : AbstractValidator<PedidoCommand> { }\n", encoding="utf-8")
        trabalho.write_text("veredito: aprovado\n", encoding="utf-8")
        portas, _ = v.contrato_de_erro(raiz, pasta, "t", ["src/Loja.Application/Pedidos/PedidoValidator.cs"])
        checar("validator de entrada também exige o contrato de erro", len(portas) == 1)

        v.detectar_pilha = lambda *a, **k: "dotnet"
        v.checar_ambiente = lambda *a, **k: None
        v.build_dotnet = lambda *a, **k: []
        v.fora_do_escopo = lambda *a, **k: []
        v.testes_dotnet = lambda *a, **k: ([], 1, None)
        v.testes_direcionados = lambda *a, **k: None
        v.etapa_estrutura = lambda *a, **k: ([], [])
        v.etapa_estilo = lambda *a, **k: ([], [])
        for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, check=True, **UTF8)
        trabalho.write_text(f"veredito: aprovado\n\n## Arquivos autorizados\n- `{controller}`\n", encoding="utf-8")

        def validar(fechamento: bool) -> tuple[int, str]:
            (pasta / "trabalhos/t.rodadas.json").unlink(missing_ok=True)
            args = argparse.Namespace(raiz=str(raiz), trabalho="t", unidade="u", nova_unidade=True, meta=None,
                                      sem_cobertura=True, fechamento=fechamento)
            saida = io.StringIO()
            with redirect_stdout(saida):
                codigo = v.executar(args)
            return codigo, saida.getvalue()

        codigo, saida = validar(False)
        checar("rodada comum: avisa o contrato de erro faltando, mas segue",
               codigo == 0 and "CONTRATO DE ERRO" in saida and "reprova com a saída 8" in saida, saida[-400:])
        codigo, saida = validar(True)
        checar("fechamento: plano de porta HTTP sem a seção sai 8", codigo == 8 and "CONTRATO DE ERRO" in saida, saida[-400:])
        trabalho.write_text(f"veredito: aprovado\n\n## Arquivos autorizados\n- `{controller}`\n\n## Contrato de erro\n"
                            "- formato: ProblemDetails\n- campo: `errors[campo]`\n- código: `CLIENTE_INVALIDO`\n"
                            "- status: 422\n- front: destaca o campo\n", encoding="utf-8")
        codigo, saida = validar(True)
        checar("fechamento com a seção completa segue", codigo == 0 and "contrato de erro: seção presente" in saida, saida[-400:])
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


def seguranca_da_mudanca(casa: Path) -> None:
    print("\n=== segurança no fluxo do validador: base vencida, falha nova, adiada, a confirmar e desligada")
    import argparse
    import io
    from contextlib import redirect_stdout
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    raiz = Path(tempfile.mkdtemp(prefix="validar-seg-"))
    estado = casa / "harness" / "seguranca" / "estado.json"
    em_dia = estado.read_text(encoding="utf-8")
    try:
        pasta, trabalho = raiz / ".harness", raiz / ".harness" / "trabalhos" / "t.md"
        trabalho.parent.mkdir(parents=True)
        controller, selo = "src/Loja.Api/RecibosController.cs", "src/Loja.Api/Selo.cs"
        cabeca = ("using Microsoft.AspNetCore.Authorization;\nusing Microsoft.AspNetCore.Mvc;\nnamespace Loja.Api;\n[ApiController]\n[Route(\"api/recibos\")]\n[Authorize]\n"
                  "public sealed class RecibosController(LojaDb db) : ControllerBase\n{\n")
        for rel, texto in (("src/Loja.Api/Loja.Api.csproj", '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>'),
                           (controller, cabeca + "    [HttpGet]\n    public IActionResult Situacao() => Ok();\n}\n"), (selo, "namespace Loja.Api;\npublic static class Selo { }\n")):
            (raiz / rel).parent.mkdir(parents=True, exist_ok=True)
            (raiz / rel).write_text(texto, encoding="utf-8")
        for comando in (["git", "init", "-q"], ["git", "add", "src"], ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, check=True, **UTF8)
        v.detectar_pilha = lambda *a, **k: "dotnet"
        v.checar_ambiente = lambda *a, **k: None
        v.build_dotnet = lambda *a, **k: []
        v.fora_do_escopo = lambda *a, **k: []
        v.testes_dotnet = lambda *a, **k: ([], 1, None)
        v.testes_direcionados = lambda *a, **k: None
        v.etapa_estrutura = lambda *a, **k: ([], [])
        v.etapa_estilo = lambda *a, **k: ([], [])
        v.etapa_consultas = lambda *a, **k: ([], [], [], [])

        def plano(extra: str = "") -> None:
            trabalho.write_text(f"veredito: aprovado\n\n## Arquivos autorizados\n- `{controller}`\n- `{selo}`\n\n## Contrato de erro\n- formato: ProblemDetails\n- campo: `errors[campo]`\n"
                                f"- código: `RECIBO_INVALIDO`\n- status: 422\n- front: destaca o campo\n{extra}", encoding="utf-8")

        def validar(fechamento: bool = False) -> tuple[int, str]:
            (pasta / "trabalhos/t.rodadas.json").unlink(missing_ok=True)
            saida = io.StringIO()
            with redirect_stdout(saida):
                codigo = v.executar(argparse.Namespace(raiz=str(raiz), trabalho="t", unidade="u", nova_unidade=True, meta=None, sem_cobertura=True, fechamento=fechamento))
            return codigo, saida.getvalue()

        plano()
        estado.write_text(json.dumps({"atualizado_em": "2020-01-15"}), encoding="utf-8")
        try:
            v._cascata(argparse.Namespace(raiz=str(raiz), trabalho="t", unidade="u", nova_unidade=True, meta=None, sem_cobertura=True, fechamento=False))
            motivo = ""
        except v.Ambiente as exc:
            motivo = str(exc)
        checar("base vencida: para antes de tudo, com o comando", "ATUALIZAR LISTA DE FRAGILIDADES" in motivo and "seguranca.py --atualizar" in motivo, motivo)
        checar("e não conta rodada", not (pasta / "trabalhos/t.rodadas.json").exists())
        estado.write_text(em_dia, encoding="utf-8")

        (raiz / selo).write_text("using System.Security.Cryptography;\nnamespace Loja.Api;\npublic static class Selo { public static byte[] Novo() { using var des = DES.Create(); return des.Key; } }\n", encoding="utf-8")
        codigo, saida = validar()
        checar("falha nova provada reprova com a saída 6, com regra, CWE, conserto e exemplo",
               codigo == 6 and "cripto-fraca, CWE-" in saida and "Conserto:" in saida and "harness_exemplo criptografia" in saida, f"{codigo} {saida[-900:]}")
        plano(f"\n## Exceções estruturais\n- `{selo}` — regra-adiada:cripto-fraca — integração antiga — decisão: Ana 2026-12-24\n")
        codigo, saida = validar()
        checar("adiada por uma pessoa no trabalho: passa e fica escrito", codigo == 0 and "adiada por decisão humana" in saida and selo in saida, f"{codigo} {saida[-700:]}")
        subprocess.run(["git", "checkout", "-q", "--", selo], cwd=raiz, check=True, **UTF8)

        plano()
        (raiz / controller).write_text(cabeca + '    [HttpGet("{id:int}")]\n    public async Task<IActionResult> Obter(int id) => Ok(await db.Recibos.FirstOrDefaultAsync(r => r.Id == id));\n}\n', encoding="utf-8")
        codigo, saida = validar()
        chave = next((x.split(" ")[1] for x in saida.splitlines() if x.startswith("- ") and "objeto-sem-dono" in x), "")
        checar("dúvida (id sem conferir o dono): a rodada passa e a pergunta sai com a chave", codigo == 0 and "SEGURANÇA A CONFIRMAR (1)" in saida and len(chave) == 10, f"{codigo} {saida[-900:]}")
        checar("no fechamento, dúvida sem resposta reprova com a saída 8", validar(True)[0] == 8)
        plano(f"\n## Segurança\n- {chave}: ok\n")
        checar("resposta sem prova não vale", validar(True)[0] == 8)
        plano(f"\n## Segurança\n- `{chave}`: recibo é público por contrato (docs/recibo.md:12), sem dado do cliente\n")
        codigo, saida = validar(True)
        checar("respondida com prova: fecha e registra a conclusão", codigo == 0 and "1 conclusão(ões)" in saida, f"{codigo} {saida[-700:]}")
        plano()
        codigo, saida = validar(True)
        checar("registrada, não volta a perguntar enquanto o trecho não muda", codigo == 0 and "SEGURANÇA A CONFIRMAR" not in saida, f"{codigo} {saida[-700:]}")

        (raiz / selo).write_text("using System.Security.Cryptography;\nnamespace Loja.Api;\npublic static class Selo { public static byte[] Novo() { using var des = DES.Create(); return des.Key; } }\n", encoding="utf-8")
        (pasta / "validacao.json").write_text('{"seguranca": false}', encoding="utf-8")
        codigo, saida = validar()
        checar("desligada em validacao.json: não confere e diz que está desligada", codigo == 0 and "segurança: desligada" in saida, f"{codigo} {saida[-500:]}")
    finally:
        estado.write_text(em_dia, encoding="utf-8")
        shutil.rmtree(raiz, ignore_errors=True)


def main() -> int:
    """A pasta pessoal do harness é trocada por uma temporária com a base em dia: nada da máquina é lido nem escrito."""
    from datetime import date
    sys.path.insert(0, str(NUCLEO))
    casa = Path(tempfile.mkdtemp(prefix="validar-casa-"))
    os.environ["HARNESS_HOME"] = str(casa)
    (casa / "harness" / "seguranca").mkdir(parents=True)
    (casa / "harness" / "seguranca" / "estado.json").write_text(json.dumps({"atualizado_em": date.today().isoformat()}), encoding="utf-8")
    try:
        leitores()
        etapa_com_git()
        lista_autorizada()
        codigo_executavel()
        executar_simulado()
        direcionados()
        consultas_do_banco()
        chave_unica_sob_filtro()
        contrato_de_erro_do_plano()
        seguranca_da_mudanca(casa)
        regras_arquitetura()
        arvore_de_trabalhos()
        integracao_dotnet()
    finally:
        shutil.rmtree(casa, ignore_errors=True)
    print(f"\nfalhas: {falhas}")
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
