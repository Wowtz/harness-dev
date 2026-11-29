#!/usr/bin/env python3
"""Testa harness-core/validar_entrega.py de verdade.

Integração .NET: monta num diretório temporário uma solução com biblioteca e
projeto xUnit (restaurada só do cache local do NuGet, sem rede) e percorre a
cascata inteira — build quebrado, teste falhando, cobertura abaixo, tudo verde —
e o teto de rodadas. Jest e tsc: os leitores são testados com saídas de exemplo.

Uso: python testar_validar_entrega.py
"""
from __future__ import annotations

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
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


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


def _juncao(link: Path, alvo: Path) -> None:
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(alvo), str(link))
    else:
        link.symlink_to(alvo, target_is_directory=True)


def _trabalho(pasta: Path, slug: str, cabecalho: str, corpo: str) -> None:
    (pasta / "trabalhos" / f"{slug}.md").write_text(f"---\n{cabecalho}\n---\n# {slug}\n{corpo}", encoding="utf-8")


def _parte(pasta: Path, slug: str, veredito: str, *arquivos: str, onda: int = 0, extra: str = "") -> None:
    _trabalho(pasta, slug, f"veredito: {veredito}\npapel: parte\npai: cl\nonda: {onda}",
              "## Arquivos autorizados\n" + "".join(f"- `{a}`\n" for a in arquivos) + extra)


def arvore_de_trabalhos() -> None:
    print("\n=== árvore do /reuso-granular no validador (lista do raiz, partição, vez, escopo entre irmãs, worktree)")
    import argparse
    import io
    from contextlib import redirect_stdout
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)

    def recusa(funcao, trecho: str) -> bool:
        try:
            funcao()
        except v.Ambiente as exc:
            return trecho in str(exc)
        return False

    raiz = Path(tempfile.mkdtemp(prefix="validar-arvore-"))
    worktree = raiz.parent / f"{raiz.name}.worktrees" / "cl--a"
    try:
        a, b, novo, solto = "src/Pedidos/A.cs", "src/Pedidos/B.cs", "src/Pedidos/Novo.cs", "src/Solto.cs"
        for rel in (a, b, solto):
            (raiz / rel).parent.mkdir(parents=True, exist_ok=True)
            (raiz / rel).write_text("// x\n", encoding="utf-8")
        _git_base(raiz)
        pasta = raiz / ".harness"
        (pasta / "trabalhos").mkdir(parents=True)

        def raiz_em(veredito: str) -> None:
            _trabalho(pasta, "cl", f"veredito: {veredito}\npapel: raiz\nfilhos: [cl--a, cl--b, cl--front]",
                      "## Partição\n- tabela de donos\n")

        raiz_em("particionado")
        _parte(pasta, "cl--a", "aprovado", a, extra="\n## Exceções estruturais\n- `src/Pedidos/A.cs` — reforma-adiada — "
               "legado — decisão: Walter 2026-11-26\n\n## Alterações alheias\n- `docs/x.md`\n")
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
        checar("parte sozinha em aprovado, raiz particionado: valida", v.checar_arvore(raiz, pasta, "cl--a") == [])
        raiz_em("pendente")
        checar("raiz fora de particionado trava a parte", recusa(lambda: v.checar_arvore(raiz, pasta, "cl--a"), "particionado"))
        raiz_em("particionado")
        _parte(pasta, "cl--b", "aprovado", b, novo)
        checar("duas partes em aprovado no mesmo checkout travam",
               recusa(lambda: v.checar_arvore(raiz, pasta, "cl--a"), "uma parte por vez"))
        _parte(pasta, "cl--b", "na-fila", b, novo, a)
        checar("arquivo em duas partes para o raiz e a parte",
               recusa(lambda: v.checar_arvore(raiz, pasta, "cl"), "src/Pedidos/A.cs em cl--a, cl--b")
               and recusa(lambda: v.checar_arvore(raiz, pasta, "cl--a"), "partição"))
        _parte(pasta, "cl--b", "na-fila", b, novo)
        (raiz / a).write_text("// a mudou\n", encoding="utf-8")
        (raiz / b).write_text("// b mudou\n", encoding="utf-8")
        (raiz / "docs").mkdir()
        (raiz / "docs" / "x.md").write_text("x\n", encoding="utf-8")
        fora = v.fora_do_escopo(raiz, pasta, "cl--a", [a])
        checar("irmã na-fila não soma: arquivo dela alterado é escopo, e a alteração alheia declarada vale",
               fora == [b], str(fora))
        _parte(pasta, "cl--b", "concluido", b, novo)
        fora = v.fora_do_escopo(raiz, pasta, "cl--a", [a])
        checar("irmã concluída sem registro de entrega não soma", len(fora) == 1 and "sem registro de entrega" in fora[0],
               str(fora))
        v.registrar_entrega(raiz, pasta, "cl--b")
        checar("irmã concluída: o conteúdo entregue soma", v.fora_do_escopo(raiz, pasta, "cl--a", [a]) == [])
        (raiz / b).write_text("// b mudou de novo\n", encoding="utf-8")
        fora = v.fora_do_escopo(raiz, pasta, "cl--a", [a])
        checar("arquivo da irmã mudado depois da entrega é escopo", len(fora) == 1 and "depois do fechamento" in fora[0],
               str(fora))
        checar("na validação integrada do raiz, a união e as alheias das partes cobrem tudo",
               v.fora_do_escopo(raiz, pasta, "cl", v.arquivos_autorizados(pasta, "cl")) == [])
        cascata, v._cascata = v._cascata, lambda args: 0
        try:
            saida = io.StringIO()
            with redirect_stdout(saida):
                codigo = v.executar(argparse.Namespace(raiz=str(raiz), trabalho="cl--a", fechamento=True))
            checar("fechamento verde de parte grava a entrega", codigo == 0
                   and (pasta / "trabalhos" / "cl--a.entrega.json").exists() and "entrega registrada" in saida.getvalue())
            (pasta / "trabalhos" / "solto.md").write_text("veredito: aprovado\n## Arquivos autorizados\n- `src/Solto.cs`\n",
                                                          encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                v.executar(argparse.Namespace(raiz=str(raiz), trabalho="solto", fechamento=True))
            checar("trabalho fora da árvore não grava entrega", not (pasta / "trabalhos" / "solto.entrega.json").exists())
        finally:
            v._cascata = cascata
        subprocess.run(["git", "worktree", "add", "--detach", "-q", str(worktree), "HEAD"], cwd=raiz, check=True, **UTF8)
        _juncao(worktree / ".harness", pasta)
        dentro = worktree / ".harness"
        checar("raiz só valida no checkout principal",
               recusa(lambda: v.checar_arvore(worktree, dentro, "cl"), "checkout principal"))
        checar("parte sem registro de worktree não valida nele",
               recusa(lambda: v.checar_arvore(worktree, dentro, "cl--a"), "ligada ao checkout"))
        (pasta / "worktrees.json").write_text(json.dumps({"cl--a": {"caminho": str(worktree.resolve())}}), encoding="utf-8")
        checar("parte registrada valida no worktree dela", v.checar_arvore(worktree, dentro, "cl--a") == [])
        checar("e não mais no principal", recusa(lambda: v.checar_arvore(raiz, pasta, "cl--a"), "ligada ao checkout"))
        checar("trabalho fora da árvore não valida no worktree",
               recusa(lambda: v.checar_arvore(worktree, dentro, "solto"), "worktree de parte"))
        (worktree / a).write_text("// a no worktree\n", encoding="utf-8")
        (worktree / solto).write_text("// solto no worktree\n", encoding="utf-8")
        fora = v.fora_do_escopo(worktree, dentro, "cl--a", [a])
        checar("no worktree só a lista da parte vale (o .harness ligado não aparece)", fora == [solto], str(fora))
    finally:
        if (worktree / ".harness").exists():
            (os.unlink if (worktree / ".harness").is_symlink() else os.rmdir)(worktree / ".harness")
        subprocess.run(["git", "worktree", "remove", "--force", str(worktree)], cwd=raiz, **UTF8)
        shutil.rmtree(raiz, ignore_errors=True)
        shutil.rmtree(worktree.parent, ignore_errors=True)


def worktree_de_parte() -> None:
    print("\n=== worktree.py: criar, integrar e remover o worktree de uma parte; pipeline recusa no worktree")
    spec = importlib.util.spec_from_file_location("validar_entrega", NUCLEO / "validar_entrega.py")
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    base = Path(tempfile.mkdtemp(prefix="worktree-"))
    principal = base / "repo"
    caminho = base / "repo.worktrees" / "cl--a"
    try:
        a, b, novo = "src/A.cs", "src/B.cs", "src/Novo.cs"
        (principal / "src").mkdir(parents=True)
        for rel in (a, b):
            (principal / rel).write_text("// x\n", encoding="utf-8")
        _git_base(principal)
        h = principal / ".harness"
        (h / "trabalhos").mkdir(parents=True)
        for nome in ("worktree.py", "arvore_trabalhos.py", "validar_entrega.py"):
            shutil.copy2(NUCLEO / nome, h / nome)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=principal, **UTF8).stdout.strip()
        (h / "catalogo.json").write_text(json.dumps({"geracao": {"head": head}}), encoding="utf-8")
        (h / "sonda.py").write_text("import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve()"
                                    ".parent))\nfrom arvore_trabalhos import recusar_em_worktree\n"
                                    "recusar_em_worktree(__file__, 'sonda')\nprint('rodou')\n", encoding="utf-8")
        _trabalho(h, "cl", "veredito: particionado\npapel: raiz\nfilhos: [cl--a, cl--b]", "## Partição\n")
        _parte(h, "cl--a", "na-fila", a, novo)
        _parte(h, "cl--b", "na-fila", b, onda=1)

        def wt(*args: str, cwd: Path = principal):
            return subprocess.run([sys.executable, str(cwd / ".harness" / "worktree.py"), *args], cwd=cwd, **UTF8)

        (h / "catalogo.json").write_text(json.dumps({"geracao": {"head": "0" * 40}}), encoding="utf-8")
        r = wt("criar", "cl--a")
        checar("criar recusa com o mapa de outro HEAD", r.returncode == 2 and "rode o" in r.stderr, r.stderr[-300:])
        (h / "catalogo.json").write_text(json.dumps({"geracao": {"head": head}}), encoding="utf-8")
        r = wt("criar", "cl--a")
        registro = json.loads((h / "worktrees.json").read_text(encoding="utf-8")) if (h / "worktrees.json").exists() else {}
        checar("criar: worktree fora do principal, .harness ligado ao do principal e registro",
               r.returncode == 0 and (caminho / ".harness" / "catalogo.json").exists() and "cl--a" in registro,
               r.stdout + r.stderr)
        status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=caminho, **UTF8).stdout
        checar("criar: o worktree nasce limpo (a ligação fica fora do git)", status.strip() == "", status)
        checar("criar de novo recusa", wt("criar", "cl--a").returncode == 2)
        r = wt("estado", cwd=caminho)
        checar("chamado do worktree, o script manda ao principal", r.returncode == 2 and "checkout principal" in r.stderr,
               r.stderr[-300:])
        r = subprocess.run([sys.executable, ".harness/sonda.py"], cwd=caminho, **UTF8)
        checar("pipeline chamado do worktree recusa (saída 2)",
               r.returncode == 2 and "só roda no checkout principal" in r.stderr, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, ".harness/sonda.py"], cwd=principal, **UTF8)
        checar("e roda no principal", r.returncode == 0 and "rodou" in r.stdout, r.stderr[-300:])
        (caminho / a).write_text("// a da parte\n", encoding="utf-8")
        (caminho / novo).write_text("// novo\n", encoding="utf-8")
        r = wt("integrar", "cl")
        checar("integrar recusa parte não concluída", r.returncode == 2 and "não concluída" in r.stderr, r.stderr[-300:])
        _parte(h, "cl--a", "concluido", a, novo)
        r = wt("integrar", "cl")
        checar("integrar recusa parte sem registro de entrega", r.returncode == 2 and "entrega" in r.stderr, r.stderr[-300:])
        v.registrar_entrega(caminho, caminho / ".harness", "cl--a")
        r = wt("integrar", "cl", "--simular")
        checar("--simular mostra e não copia", r.returncode == 0 and "src/A.cs" in r.stdout
               and (principal / a).read_text(encoding="utf-8") == "// x\n", r.stdout + r.stderr)
        r = wt("integrar", "cl")
        checar("integrar copia para o principal, sem commit", r.returncode == 0
               and (principal / a).read_text(encoding="utf-8") == "// a da parte\n" and (principal / novo).exists(),
               r.stdout + r.stderr)
        r = wt("criar", "cl--b")
        checar("onda seguinte não nasce com a integração anterior sem commit", r.returncode == 2 and "onda anterior" in r.stderr,
               r.stderr[-300:])
        (caminho / a).write_text("// mexi depois\n", encoding="utf-8")
        r = wt("integrar", "cl")
        checar("mudança depois do fechamento recusa a integração inteira",
               r.returncode == 2 and "depois do --fechamento" in r.stderr, r.stderr[-300:])
        r = wt("remover", "cl--a")
        checar("remover recusa com mudança que o principal não tem", r.returncode == 2 and "integre antes" in r.stderr,
               r.stderr[-300:])
        (caminho / a).write_text("// a da parte\n", encoding="utf-8")
        (principal / a).write_text("// alguém mexeu no principal\n", encoding="utf-8")
        r = wt("integrar", "cl")
        checar("arquivo mexido no principal por fora recusa", r.returncode == 2 and "por fora" in r.stderr, r.stderr[-300:])
        (principal / a).write_text("// a da parte\n", encoding="utf-8")
        checar("repetir a integração substitui a anterior", wt("integrar", "cl").returncode == 0)
        (caminho / b).write_text("// b não é desta parte\n", encoding="utf-8")
        r = wt("integrar", "cl")
        checar("arquivo fora da lista da parte recusa", r.returncode == 2 and "fora da lista" in r.stderr, r.stderr[-300:])
        (caminho / b).write_text("// x\n", encoding="utf-8")
        r = wt("remover", "cl--a")
        registro = json.loads((h / "worktrees.json").read_text(encoding="utf-8"))
        checar("remover: some o worktree e o registro, e o .harness do principal fica intacto",
               r.returncode == 0 and not caminho.exists() and (h / "catalogo.json").exists() and "cl--a" not in registro,
               r.stdout + r.stderr)
    finally:
        if (caminho / ".harness").exists():
            (os.unlink if (caminho / ".harness").is_symlink() else os.rmdir)(caminho / ".harness")
        subprocess.run(["git", "worktree", "remove", "--force", str(caminho)], cwd=principal, **UTF8)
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
         "class A { void F() { var p = new Pedido(); var h = new HttpClient(); } }"),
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
    ]
    checar("um caso por detector do catálogo (contrato-papel tem casos próprios)",
           {c[0] for c in casos} == set(rc.DETECTORES) - {"contrato-papel"})
    for detector, positivo, negativo in casos:
        checar(f"detector {detector}: acusa o positivo", bool(rc.detectar(positivo, "src/App/A.cs", detector)))
        checar(f"detector {detector}: ignora o negativo", rc.detectar(negativo, "src/App/A.cs", detector) == [],
               str(rc.detectar(negativo, "src/App/A.cs", detector)))
    achados_erro = rc.detectar(casos[-1][1], "src/Api/A.cs", "erro-sem-campo")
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


if __name__ == "__main__":
    leitores()
    etapa_com_git()
    lista_autorizada()
    codigo_executavel()
    executar_simulado()
    direcionados()
    contrato_de_erro_do_plano()
    regras_arquitetura()
    arvore_de_trabalhos()
    worktree_de_parte()
    integracao_dotnet()
    print(f"\nfalhas: {falhas}")
    raise SystemExit(1 if falhas else 0)
