# Fixture mínima .NET + Angular

Este exemplo demonstra extração schema 2, identidade C# por assinatura, migração de conhecimento e planejamento adaptativo sem instalar o harness em outro repositório.

A fotografia em `.harness/` foi gerada pelos scripts atuais do diretório `harness-template/` contra estes fontes. Os principais resultados são:

- `catalogo.md/json`: 46 nós, 46 relações, 13 arquivos inventariados (10 fontes com parser + README e dois `.csproj`) e duas chamadas Angular→.NET casadas por verbo+rota;
- 23 métodos/endpoints C# com `nome`, `dono`, `id_base`, `assinatura` e ID `__sig_` validado por digest;
- overloads `Buscar(Guid)`/`Buscar(string)`, tipos genéricos de aridades distintas, implementação explícita de interface, tuple/nullable/array rank e partial method consolidado;
- `plano-mapeamento.md/json`: inventário e triagem 100%, filas atuais forte 3, média 14 e econômica 9;
- `arquitetura.md`: receitas e próximos lotes consumidos deterministicamente;
- `.harness-saida/catalogo.md`: cópia curta do catálogo para inspeção direta.

A anotação e o evento de `OrdemRepositorio.Buscar(Guid)` demonstram o resultado da migração de uma chave legada ambígua pelo par `símbolo + hash`: ambos apontam somente para o ID assinado do overload correto, sem alias antigo.

Para reproduzir o pipeline completo dentro deste repositório:

```powershell
python ..\harness-template\extrair.py --raiz . --harness-dir .harness
python ..\harness-template\planejar_mapeamento.py --raiz . --harness-dir .harness
python -c "import sys; from pathlib import Path; sys.path.insert(0, str(Path('../harness-template').resolve())); import arquitetura; arquitetura.AQUI = Path('.harness').resolve(); arquitetura.main()"
```

Em uma instalação real, o terceiro comando permanece simplesmente `python .harness\arquitetura.py`; o comando expandido acima apenas faz a fixture consumir o script atual sem duplicar todo o runtime instalado.

Observe em `plano-mapeamento.md`:

1. a regra `CustodiaService.Liquidar` está no tier forte antes de DTOs/wrappers;
2. `ng.CustodiaService` e suas chamadas HTTP estão no tier médio de integração;
3. o overload anotado `OrdemRepositorio.Buscar(Guid)` preserva a classificação revisada depois da migração;
4. `Api/Program.cs`, os dois `.csproj` e este README permanecem no inventário mesmo sem produzir nós;
5. handlers MediatR aparecem como `handler/orquestracao`, enquanto somente o consumer real conta como mensageria/porta externa;
6. o primeiro lote forte reúne arquivos distintos, preparando reclassificação antes dos tiers mais baratos.

Observe em `catalogo.md` a seção **Angular → .NET**: `custodia.service.ts` casa GET e POST com os IDs assinados de `CustodiaController` sem anotações especiais no código.
