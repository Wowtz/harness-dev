#!/usr/bin/env python3
"""
coletar_cloudwatch.py — exporta erros do CloudWatch Logs no CSV que `extrair.py --saude --logs` espera.

NÃO TESTADO contra uma conta real (escrito sem acesso à AWS). Trate como esqueleto: a query e os nomes de campo
dependem do formato de log da aplicação. Ajuste `QUERY` olhando 5 linhas reais do log group antes de confiar.

Uso:
  pip install boto3
  python .harness/coletar_cloudwatch.py --grupo /aws/ecs/minha-api --dias 7 --saida erros.csv [--perfil nome] [--regiao sa-east-1]
  python .harness/extrair.py --saude --dias 90 --logs erros.csv

Pré-requisitos: credenciais AWS na máquina (aws configure / SSO) com logs:StartQuery, logs:GetQueryResults.
"""
import argparse, csv, sys, time
from datetime import datetime, timedelta, timezone

# Query do CloudWatch Logs Insights. Assume log estruturado (JSON) do ASP.NET com Serilog/OTel.
# Campos comuns: RequestPath, RequestMethod, StatusCode, TraceId/CorrelationId, Exception, @message.
# Chamadas de SAÍDA (HttpClient) costumam logar em "System.Net.Http.HttpClient.<nome>.LogicalHandler" com RequestUri.
QUERY = r"""
fields @timestamp,
       coalesce(RequestPath, Properties.RequestPath, "") as rota,
       coalesce(RequestMethod, Properties.RequestMethod, "") as verbo,
       coalesce(StatusCode, Properties.StatusCode, "") as status,
       coalesce(TraceId, CorrelationId, Properties.TraceId, Properties.CorrelationId, @requestId) as correlation_id,
       coalesce(Exception, Properties.ExceptionType, "") as excecao,
       coalesce(Properties.RequestUri, RequestUri, "") as uri_saida,
       SourceContext as origem
| filter status >= 500 or ispresent(Exception) or excecao != ""
| sort @timestamp desc
| limit 10000
"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--grupo", required=True, help="log group, ex.: /aws/ecs/custodia-api")
    ap.add_argument("--dias", type=int, default=7)
    ap.add_argument("--saida", default="erros.csv")
    ap.add_argument("--perfil", default=None)
    ap.add_argument("--regiao", default=None)
    a = ap.parse_args()
    try:
        import boto3
    except ImportError:
        print("pip install boto3", file=sys.stderr); sys.exit(1)
    sess = boto3.Session(profile_name=a.perfil, region_name=a.regiao)
    logs = sess.client("logs")
    fim = datetime.now(timezone.utc); ini = fim - timedelta(days=a.dias)
    q = logs.start_query(logGroupName=a.grupo, startTime=int(ini.timestamp()), endTime=int(fim.timestamp()), queryString=QUERY)
    qid = q["queryId"]
    while True:
        r = logs.get_query_results(queryId=qid)
        if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
            break
        time.sleep(1.5)
    if r["status"] != "Complete":
        print(f"query terminou com status {r['status']}", file=sys.stderr); sys.exit(2)
    linhas = []
    for row in r["results"]:
        d = {c["field"]: c["value"] for c in row}
        uri = d.get("uri_saida", "")
        origem = d.get("origem", "")
        saida = bool(uri) or "HttpClient" in origem
        host = ""
        if uri:
            host = uri.split("//", 1)[-1].split("/", 1)[0]
        linhas.append({"data": d.get("@timestamp", "")[:19], "rota": d.get("rota", ""), "verbo": d.get("verbo", ""),
                       "status": d.get("status", ""), "correlation_id": d.get("correlation_id", ""), "excecao": d.get("excecao", ""),
                       "direcao": "saida" if saida else "entrada", "destino": host})
    with open(a.saida, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["data", "rota", "verbo", "status", "correlation_id", "excecao", "direcao", "destino"])
        w.writeheader(); w.writerows(linhas)
    print(f"{len(linhas)} linhas → {a.saida}  (entrada: {sum(1 for l in linhas if l['direcao']=='entrada')}, saída: {sum(1 for l in linhas if l['direcao']=='saida')})")
    print("Confira 5 linhas do CSV contra o log real antes de usar: nomes de campo variam por formato de log.")

if __name__ == "__main__":
    main()
