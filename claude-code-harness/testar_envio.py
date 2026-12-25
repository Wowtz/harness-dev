#!/usr/bin/env python3
"""Testa o envio com conferência: o que o detector tem de achar, o que ele não pode acusar, e o commit, o push e o PR/MR.

Tudo em pasta temporária, com remoto local e `gh`/`glab` de mentira. Nenhum valor parecido com credencial, documento ou
telefone está escrito aqui: cada um é sorteado (com semente fixa) ou montado em partes na hora do teste.

Uso: python testar_envio.py
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

NUCLEO = Path(__file__).resolve().parent.parent / "harness-core"
sys.path.insert(0, str(NUCLEO))
sys.dont_write_bytecode = True
UTF8 = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}
falhas = 0

for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

import dados_sensiveis as dados  # noqa: E402
import enviar  # noqa: E402
from dados_sensiveis import ARQUIVO, CREDENCIAL, HARNESS, HASH, IDENTIFICADOR, INFRA, PESSOAL  # noqa: E402
from regras_codigo import e_pessoa  # noqa: E402

sorteio = random.Random(20)
MIN, MAI, NUM = "abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "0123456789"


def checar(descricao: str, condicao: bool, detalhe: str = "") -> None:
    global falhas
    falhas += not condicao
    print(f"  [{'ok ' if condicao else 'FALHA'}] {descricao}" + (f"  → {detalhe}" if detalhe and not condicao else ""))


# ---------------------------------------------------------------- valores sorteados
def misto(n: int, alfabeto: str = MIN + MAI + NUM) -> str:
    """Letra e número misturados: sempre com ao menos um de cada tipo que o alfabeto tem."""
    while True:
        valor = "".join(sorteio.choices(alfabeto, k=n))
        if all(set(valor) & set(tipo) for tipo in (MIN, MAI, NUM) if set(alfabeto) & set(tipo)) and valor[0].isalpha() and valor[-1].isalnum():
            return valor


def hexa(n: int) -> str:
    return "".join(sorteio.choices(NUM + "abcdef", k=n - 2)) + "a7"


def numero(n: int) -> str:
    return sorteio.choice("3456789") + "".join(sorteio.choices(NUM, k=n - 1))


def b64(octetos: int) -> str:
    while True:
        valor = base64.b64encode(sorteio.randbytes(octetos)).decode()
        if re.search(r"\d", valor) and re.search("[a-z]", valor) and re.search("[A-Z]", valor):
            return valor


def guid() -> str:
    h = hexa(32)
    return "-".join((h[:8], h[8:12], h[12:16], h[16:20], h[20:]))


def _verificador(digitos: list[int], pesos) -> int:
    resto = sum(d * p for d, p in zip(digitos, pesos)) % 11
    return 0 if resto < 2 else 11 - resto


def cpf(pontos: bool = True) -> str:
    d = [int(c) for c in numero(9)]
    d.append(_verificador(d, range(10, 1, -1)))
    d.append(_verificador(d, range(11, 1, -1)))
    s = "".join(map(str, d))
    return f"{s[:3]}.{s[3:6]}.{s[6:9]}-{s[9:]}" if pontos else s


def cnpj(pontos: bool = True, letras: bool = False) -> str:
    base = misto(8, MAI + NUM) + "0001" if letras else numero(8) + "0001"
    d = [ord(c) - 48 for c in base]
    d.append(_verificador(d, (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)))
    d.append(_verificador(d, (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)))
    s = base + f"{d[12]}{d[13]}"
    return f"{s[:2]}.{s[2:5]}.{s[5:8]}/{s[8:12]}-{s[12:]}" if pontos else s


def pis() -> str:
    d = [int(c) for c in numero(10)]
    s = "".join(map(str, d)) + str(_verificador(d, (3, 2, 9, 8, 7, 6, 5, 4, 3, 2)))
    return f"{s[:3]}.{s[3:8]}.{s[8:10]}-{s[10]}"


def cartao() -> str:
    corpo = "4" + "".join(sorteio.choices(NUM, k=14))
    soma = sum(int(c) if i % 2 else sum(divmod(2 * int(c), 10)) for i, c in enumerate(reversed(corpo)))
    return corpo + str(-soma % 10)


def celular() -> str:
    return f"(11) 9{numero(4)}-{sorteio.randint(1010, 9797)}"


SENHA = "Vz" + "7#" + misto(8)
JWT = "ey" + "JhbGciOiJIUzI1NiJ9.ey" + base64.urlsafe_b64encode(b'JzdWIiOiJmdWxhbm8ifQ' + sorteio.randbytes(12)).decode().rstrip("=") + "." + misto(43)
TEM_DE_ACHAR = [
    # (família, o que é, texto, arquivo; sem arquivo é mensagem de commit ou corpo de PR)
    # credencial pelo formato
    (CREDENCIAL, "AWS", f'var c = new BasicAWSCredentials("{"AK" + "IA" + misto(16, MAI + NUM)}", s);', "src/S3.cs"),
    (CREDENCIAL, "AWS secreta", f"aws_secret_access_key = {misto(40)}", "deploy/credenciais.ini"),
    (CREDENCIAL, "GitHub clássico", f"token: gh{'p_' + misto(36)}", ".github/workflows/ci.yml"),
    (CREDENCIAL, "GitHub fino", f"github{'_pat_' + misto(60)}", ""),
    *((CREDENCIAL, f"GitLab {p}", f"TOKEN={p + misto(24)}", "ci/publicar.sh") for p in ("gl" + s + "-" for s in ("pat", "dt", "rt", "oas", "ptt", "cbt", "imt", "agent", "soat", "ffct", "ft"))),
    (CREDENCIAL, "Slack", f'"xo{"xb-" + numero(12)}-{misto(24)}"', "src/avisos.ts"),
    (CREDENCIAL, "Slack webhook", f"https://hooks.slack{'.com/services/T' + misto(8, MAI + NUM)}/B{misto(8, MAI + NUM)}/{misto(24)}", "README.md"),
    (CREDENCIAL, "Teams webhook", f"https://loja.webhook.office{'.com/webhookb2/'}{guid()}@{guid()}/IncomingWebhook/{hexa(32)}/{guid()}", "appsettings.json"),
    (CREDENCIAL, "Stripe", f"sk{'_live_' + misto(24)}", "src/pagamento.py"),
    (CREDENCIAL, "Stripe webhook", f"whs{'ec_' + misto(32)}", "src/pagamento.py"),
    (CREDENCIAL, "Mercado Pago", f"APP{'_USR-' + numero(16)}-{numero(6)}-{hexa(32)}-{numero(9)}", "src/pagamento.ts"),
    (CREDENCIAL, "SendGrid", f"S{'G.' + misto(22)}.{misto(43)}", "src/email.cs"),
    (CREDENCIAL, "npm", f"//registry.npmjs.org/:_authToken=np{'m_' + misto(36)}", ".npmrc"),
    (CREDENCIAL, "PyPI", f"password = pyp{'i-AgEI' + misto(80)}", ".pypirc"),
    (CREDENCIAL, "Docker Hub", f"dck{'r_pat_' + misto(27)}", ""),
    (CREDENCIAL, "NuGet", f"dotnet nuget push x.nupkg -k oy{'2' + misto(43, MIN + NUM)}", "publicar.ps1"),
    (CREDENCIAL, "Google secret", f"GOC{'SPX-' + misto(28)}", "src/login.ts"),
    (CREDENCIAL, "Entra ID", f'"ClientSecret": "{misto(3)}8Q{"~" + misto(34)}"', "src/Api/appsettings.json"),
    (CREDENCIAL, "OpenAI", f"sk{'-proj-' + misto(48)}", "src/ia.py"),
    (CREDENCIAL, "Vault", f"hv{'s.' + misto(90)}", "ci.sh"),
    (CREDENCIAL, "Grafana", f"gls{'a_' + misto(32)}_{hexa(8)}", "ci.sh"),
    (CREDENCIAL, "SonarQube", f"sonar.login=sq{'p_' + hexa(40)}", "sonar-project.properties"),
    (CREDENCIAL, "Postman", f"PM{'AK-' + hexa(24)}-{hexa(34)}", ""),
    (CREDENCIAL, "Terraform Cloud", f"{misto(14)}{'.atlas' + 'v1.' + misto(67)}", ".terraformrc"),
    (CREDENCIAL, "Azure Storage", f"DefaultEndpointsProtocol=https;AccountName=loja;Account{'Key=' + b64(64)};EndpointSuffix=core", "src/Api/appsettings.json"),
    (CREDENCIAL, "Service Bus", f"Endpoint=sb://x/;SharedAccessKeyName=Root;SharedAccess{'Key=' + b64(32)}", "src/Api/appsettings.json"),
    (CREDENCIAL, "SAS", f"https://x/arquivo.pdf?sv=2022&sr=b&s{'ig=' + misto(46)}%3D", "src/links.ts"),
    (CREDENCIAL, "Telegram", f"{numero(10)}:A{'A' + misto(33)}", "bot.py"),
    (CREDENCIAL, "JWT", f"curl -H 'Authorization: Bearer {JWT}'", "docs/teste.md"),
    (CREDENCIAL, "chave privada", "-----BEGIN RSA PRIV" + "ATE KEY-----\n" + "\n".join(misto(64) for _ in range(4)) + "\n-----END RSA PRIV" + "ATE KEY-----", "certs/loja.txt"),
    (CREDENCIAL, "chave privada em base64", f'var rsa = "MII{misto(3)}IBADANBgkqhkiG9w0BA{"QEFAASC" + misto(200)}";', "src/Assinatura.cs"),
    # credencial pelo nome
    (CREDENCIAL, "senha em C#", f'var senha = "{SENHA}";', "src/Conexao.cs"),
    (CREDENCIAL, "senha por índice", f'builder.Configuration["Smtp:Password"] = "{SENHA}";', "src/Program.cs"),
    (CREDENCIAL, "senha em argumento", f'client.Credentials = new NetworkCredential("svc", password: "{SENHA}");', "src/Email.cs"),
    (CREDENCIAL, "conexão", f"Server=db01.lojacentral-7k2q.com.br;Database=Loja;User Id=svc_loja;Password={SENHA};", "src/Api/appsettings.Production.json"),
    (CREDENCIAL, "URL do banco", f"DATABASE_URL=postgres://loja:{SENHA.replace('#', '')}@db.lojacentral-7k2q.com.br:5432/loja", "deploy/producao.yml"),
    (CREDENCIAL, "variável em YAML", f"  JWT_SECRET: {misto(40)}", "k8s/deploy.yaml"),
    (CREDENCIAL, "web.config", f'<add key="ApiKey" value="{misto(32)}" />', "Web.config"),
    (CREDENCIAL, "senha na mensagem", f"corrige login\n\nsenha: {SENHA} no ambiente de homologação", ""),
    (CREDENCIAL, "chave de API na descrição", f"Testado com api key `{misto(32)}`" .replace("key `", "key: `"), ""),
    (CREDENCIAL, "senha em SQL", f"CREATE LOGIN app WITH PASSWORD = '{SENHA}';", "sql/usuarios.sql"),
    (CREDENCIAL, "Authorization Basic", "Authorization: Basic " + base64.b64encode(f"svc_loja:{SENHA}".encode()).decode(), "chamadas/api.http"),
    (CREDENCIAL, "Authorization Bearer", f'req.Headers.Add("Authorization", "Bearer {misto(40)}");', "src/Cliente.cs"),
    (CREDENCIAL, "cookie", f"Cookie: ASP.NET{'_SessionId=' + misto(24, MIN + NUM)}", "docs/reproduzir.md"),
    # hash
    (HASH, "bcrypt", f"INSERT INTO usuario VALUES (1, '$2{'b$12$' + misto(53)}');", "sql/carga.sql"),
    (HASH, "Argon2", f"$argon{'2id$v=19$m=65536,t=3,p=4$' + misto(22)}${misto(43)}", "sql/carga.sql"),
    (HASH, "ASP.NET Identity", f"'AQ{'AAAAIAAYagAAAAE' + misto(68)}=='", "sql/carga.sql"),
    (HASH, "crypt", f"loja:$6${misto(16)}${misto(86)}:19000:0", "docs/usuarios.txt"),
    (HASH, "PBKDF2", f"pbkdf2_sha256$600000${misto(22)}${misto(43)}=", "fixtures/usuarios.json"),
    (HASH, "PostgreSQL", f"SCRAM-SHA-256$4096:{misto(22)}==${misto(43)}=:{misto(43)}=", "sql/papeis.sql"),
    (HASH, "MD5", f"INSERT INTO acesso VALUES (7, '{hexa(32)}')", "sql/ajuste.sql"),
    (HASH, "SHA-256 no código", f'if (Resumo(senha) == "{hexa(64)}")', "src/Login.cs"),
    (HASH, "SHA-256 maiúsculo", f'const string Esperado = "{hexa(64).upper()}";', "src/Login.cs"),
    (HASH, "hash na mensagem", f"usuário 12 estava com {hexa(40)} gravado", ""),
    (HASH, "sal", f'private const string Salt = "{misto(20)}";', "src/Cripto.cs"),
    (HASH, "pepper", f"PasswordPepper: {misto(28)}", "deploy/valores.yaml"),
    (HASH, "chave AES em base64", f'var iv = Convert.FromBase64String("{b64(16)}");', "src/Cripto.cs"),
    (HASH, "SecurityStamp", f'SecurityStamp = "{misto(32, MAI + NUM)}"', "src/Seed.cs"),
    # identificador
    (IDENTIFICADOR, "client id", f'"ClientId": "{guid()}"', "src/Api/appsettings.json"),
    (IDENTIFICADOR, "client_id em YAML", f"client_id: {misto(26, MIN + NUM)}", "deploy/valores.yaml"),
    (IDENTIFICADOR, "clientId em TypeScript", f"  clientId: '{misto(32)}',", "src/environments/environment.prod.ts"),
    (IDENTIFICADOR, "client id no texto", f"Client ID: {guid()}", ""),
    (IDENTIFICADOR, "tenant", f"TenantId = \"{guid()}\"", "src/Auth.cs"),
    (IDENTIFICADOR, "tenant na URL", f"https://login.microsoftonline.com/{guid()}/v2.0", "src/Auth.cs"),
    (IDENTIFICADOR, "assinatura do Azure", f"subscription_id = \"{guid()}\"", "infra/main.tf"),
    (IDENTIFICADOR, "client id do Google", f"{numero(12)}-{misto(32, MIN + NUM)}.apps.google{'usercontent.com'}", "src/login.ts"),
    (IDENTIFICADOR, "client id na URL", f"https://sso.loja.com.br/authorize?response_type=code&client_id={misto(20)}&scope=openid", "docs/login.md"),
    (IDENTIFICADOR, "Application Insights", f"Instrumentation{'Key=' + guid()};IngestionEndpoint=x", "src/Api/appsettings.json"),
    (IDENTIFICADOR, "Cognito", f"userPoolId: 'sa-east-1_{misto(9)}'", "src/environments/environment.ts"),
    (IDENTIFICADOR, "Sentry", f"dsn: 'https://{hexa(32)}@o12345.ingest.sentry.io/67890'", "src/main.ts"),
    # infraestrutura
    (INFRA, "conta da AWS", f"arn:aws:sqs:sa-east-1:{numero(12)}:pedidos", "src/Fila.cs"),
    (INFRA, "ECR", f"image: {numero(12)}.dkr.ecr.sa-east-1.amazonaws.com/loja:1.0", "k8s/deploy.yaml"),
    (INFRA, "SQS", f"https://sqs.sa-east-1.amazonaws.com/{numero(12)}/pedidos", "src/Fila.cs"),
    (INFRA, "RDS", f"Host=loja-prod.{misto(12, MIN + NUM)}.sa-east-1.rds.amazonaws.com;Database=loja", "src/Api/appsettings.json"),
    (INFRA, "bucket", "https://loja-documentos.s3.sa-east-1.amazonaws.com/notas/1.pdf", "src/Arquivos.cs"),
    (INFRA, "VPC", f"vpc-0{hexa(16)}", "infra/main.tf"),
    (INFRA, "Azure SQL", "Server=tcp:loja-prod.database.windows.net,1433;Initial Catalog=Loja", "src/Api/appsettings.json"),
    (INFRA, "Key Vault", "https://loja-prod-kv.vault.azure.net/", "src/Program.cs"),
    (INFRA, "conta de serviço do Google", "publicador@loja-prod.iam.gserviceaccount.com", "deploy/publicar.sh"),
    (INFRA, "IP interno", "http://10.20.31.44:8080/health", "src/Cliente.cs"),
    (INFRA, "IP público", "ssh deploy@" + "198.18.44.207", "docs/publicar.md"),
    (INFRA, "endereço interno", "https://pedidos.producao.internal/api", "src/Cliente.cs"),
    (INFRA, "servidor de banco", "Server=SRVSQL01;Database=Loja;Trusted_Connection=True;", "src/Api/appsettings.json"),
    (INFRA, "usuário no caminho", r'"C:\\Users\\maria.souza\\source\\repos\\loja"', "src/teste.json"),
    # dado pessoal
    (CREDENCIAL, "chave no arquivo minificado", '(()=>{const a="gh' + f'p_{misto(36)}";b(a)}})();', "wwwroot/js/site.min.js"),
    (CREDENCIAL, "senha no endereço do lockfile", f'"resolved": "https://ci:{misto(24)}@pacotes.lojacentral-7k2q.com.br/x.tgz"', "package-lock.json"),
    (PESSOAL, "CPF", f"cliente {cpf()} não consegue entrar", ""),
    (PESSOAL, "CPF sem ponto", f'var cpf = "{cpf(False)}";', "src/Seed.cs"),
    (PESSOAL, "CPF em teste", f'Documento = "{cpf()}"', "tests/ClienteTests.cs"),
    (PESSOAL, "CNPJ", f"CNPJ {cnpj()}", ""),
    (PESSOAL, "CNPJ sem ponto", f"INSERT INTO empresa VALUES ('{cnpj(False)}')", "sql/carga.sql"),
    (PESSOAL, "CNPJ com letras", f'"{cnpj(letras=True)}"', "src/Seed.cs"),
    (PESSOAL, "cartão", f'numeroDoCartao: "{cartao()}"', "src/pagamento.ts"),
    (PESSOAL, "cartão com espaço", " ".join(re.findall("....", cartao())), "docs/teste.md"),
    (PESSOAL, "CVV", 'cvv: "' + numero(3) + '"', "src/pagamento.ts"),
    (PESSOAL, "PIS", f"PIS {pis()}", "docs/rh.md"),
    (PESSOAL, "RG", f'"rg": "{numero(2)}.{numero(3)}.{numero(3)}-{numero(1)}"', "fixtures/pessoa.json"),
    (PESSOAL, "e-mail", "maria.souza" + "@" + "lojacentral-7k2q.com.br", "src/Seed.cs"),
    (PESSOAL, "celular", f"ligar para {celular()}", ""),
    (PESSOAL, "chave PIX", f"chave pix: {guid()}", ""),
    (PESSOAL, "conta bancária", f'contaCorrente: "{numero(5)}-{numero(1)}"', "src/repasse.ts"),
]
NAO_PODE_ACUSAR = [
    ("texto comum", "corrige o cálculo do frete quando o CEP não existe\n\nA regra 3.2 do pedido passa a valer para entrega expressa.", ""),
    ("hash de commit citado", f"reverte o commit {hexa(40)}", ""),
    ("SHA da action", f"uses: actions/checkout@{hexa(40)} # v4", ".github/workflows/ci.yml"),
    ("submódulo", f"Subproject commit {hexa(40)}", "libs/comum"),
    ("integridade do npm", f'"integrity": "sha512-{b64(64)}"', "relatorio.json"),
    ("arquivo de trava", f'"resolved": "x", "integrity": "sha1-{b64(20)}", "hash": "{hexa(64)}"', "package-lock.json"),
    ("imagem fixada pelo resumo", f"FROM mcr.microsoft.com/dotnet/aspnet@sha256:{hexa(64)}", "Dockerfile"),
    ("senha que vem da configuração", 'var senha = builder.Configuration["Smtp:Password"];', "src/Program.cs"),
    ("senha por variável", 'Password=${DB_PASSWORD}', "deploy/producao.yml"),
    ("segredo do pipeline", "token: ${{ secrets.GITHUB_TOKEN }}", ".github/workflows/ci.yml"),
    ("lugar reservado", '"ClientSecret": "<seu client secret>", "ClientId": "<seu client id>"', "src/Api/appsettings.json"),
    ("nome legível de cliente", '"ClientId": "loja-web", "GroupId": "pedidos-consumidor"', "src/Api/appsettings.json"),
    ("nome legível com número", "clientId: 'loja-web-2'", "src/kafka.ts"),
    ("client id que vem de fora", "string clientId = context.Request.Headers[\"X-Client\"];", "src/Auth.cs"),
    ("banco local", "Host=localhost;Database=loja;Username=postgres;Password=postgres", "src/Api/appsettings.Development.json"),
    ("contêiner do compose", "Server=sqlserver;Database=Loja;User Id=sa;Password=Loja@12345;", "docker-compose.yml"),
    ("senha em teste", 'var pedido = new Login { Senha = "Senha@123" };', "tests/LoginTests.cs"),
    ("CPF de exemplo", "529.982.247-25 e 111.444.777-35 e 12345678909", "tests/CpfTests.cs"),
    ("CNPJ de exemplo", "11.222.333/0001-81, 11444777000161 e 12.ABC.345/01DE-35", "tests/CnpjTests.cs"),
    ("CPF com dígito errado", '"123.456.789-00"', "tests/CpfTests.cs"),
    ("cartão de teste", "4111 1111 1111 1111, 4242424242424242 e 5555-5555-5555-4444", "tests/cartao.spec.ts"),
    ("número comprido", "const long Codigo = 20260114153012345; // carimbo de data", "src/Codigo.cs"),
    ("e-mail de exemplo", "nome@example.com, contato@loja.com.br e x@teste.com", "src/Seed.cs"),
    ("telefone de exemplo", "(11) 98765-4321 e (11) 99999-9999", "src/Seed.cs"),
    ("GUID de exemplo", '"ClientId": "11111111-2222-3333-4444-555555555555"', "tests/AuthTests.cs"),
    ("GUID de tipo de projeto", 'Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Loja", "Loja.csproj", "{' + guid().upper() + '}"', "Loja.sln"),
    ("GUID solto no código", f'public static readonly Guid Padrao = new("{guid()}");', "src/Tipos.cs"),
    ("versão de quatro partes", '<PackageReference Include="X" Version="10.2.34.56" /> Version=10.0.0.0, Culture=neutral', "src/Loja.csproj"),
    ("faixa de rede", 'cidr_block = "10.20.0.0/16"', "infra/main.tf"),
    ("endereço local", "http://localhost:5000 http://127.0.0.1:8080 http://0.0.0.0:80", "src/Program.cs"),
    ("caminho do contêiner", "/home/app/.aspnet/https e /home/runner/work/loja", "Dockerfile"),
    ("política de senha", "PasswordHash e PasswordSalt ficam na tabela Usuario", "docs/login.md"),
    ("hash calculado", "var hash = SHA256.HashData(Encoding.UTF8.GetBytes(conteudo));", "src/Resumo.cs"),
    ("nome de algoritmo", 'hashAlgorithm: "HMACSHA256", passwordHashAlgorithm = "PBKDF2WithHmacSHA256"', "src/Cripto.ts"),
    ("hash do conteúdo", f'"contentHash": "{b64(64)}"', "obj.json"),
    ("SHA-256 do vazio", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", "tests/ResumoTests.cs"),
    ("rowversion", '"rowVersion": "AAAAAAAAB9E="', "tests/pedido.json"),
    ("Razor", '<label for="scopes_@Model.Value">message-@message.Role</label>', "src/Views/Escopo.cshtml"),
    ("pacote com escopo", "npm i @angular/core@20.1.0 rxjs@7.8.1", "docs/instalar.md"),
    ("conta de exemplo da AWS", "arn:aws:sqs:us-east-1:123456789012:fila", "docs/fila.md"),
    ("tabela de permissão", "Authorization: Bearer <token>", "docs/api.md"),
    ("imagem em base64", f'src="data:image/png;base64,{b64(300)}"', "src/logo.html"),
    ("mensagem de validação", 'throw new RegraException("Senha: mínimo de 8 caracteres, com letra e número");', "src/Regra.cs"),
]
ARQUIVOS_QUE_NAO_SOBEM = [
    ".env", "src/Api/.env.production", "certs/loja.pfx", "certs/loja.key", "id_rsa", "loja.jks", "secrets.json", "src/client_secret_123.json", ".aws/credentials", "terraform.tfstate", "infra/terraform.tfstate.backup",
    "banco/loja.bak", "dados/clientes.sqlite", "backup-2026.sql", "logs/api.log", "sessao.har", "captura.pcapng", "build.binlog", "Loja.csproj.user", ".vs/Loja/v17/.suo", ".idea/workspace.xml", "servidor.rdp", "clientes.xlsx",
    "contrato.pdf", "pacote.zip", "playwright/.auth/admin.json", "playwright-report/index.html", "Homologacao.postman_environment.json", "keys/key-" + guid() + ".xml", ".bash_history", "app.publishsettings", "kubeconfig",
    "conversa.eml", ".htpasswd", "vpn.ovpn", "senhas.kdbx",
]
ARQUIVOS_QUE_SOBEM = [".env.example", ".env.sample", "src/Api/appsettings.json", "src/Tokens/TokenService.cs", "docs/chaves.md", "src/key.ts", "Dockerfile", "src/Exportacao/ExportarPedidos.cs", "tests/dados/pedidos.csv", "src/assets/logo.png",
                      "keycloak/realm.json", "src/Backup/BackupService.cs", "src/logger.ts", "db/migrations/001_cria.sql"]


def testar_nomes() -> None:
    print("\nNome de pessoa e de ramo")
    checar("gente assina", all(map(e_pessoa, ("Ana", "Claudete Souza", "Claudemir", "Claude Dupont", "Agenor", "Iara"))))
    checar("agente não assina", not any(map(e_pessoa, ("", None, "?", "humano", "Claude", "claude code", "Agente mapear", "agente-1", "Kiro"))))
    checar("ramo compartilhado", all(map(enviar.RE_COMPARTILHADO.match, ("main", "develop", "homologacao", "release/2026.1", "producao", "produção", "production", "pre-prod", "uat"))))
    checar("ramo de trabalho", not any(map(enviar.RE_COMPARTILHADO.match, ("feature/frete", "produto", "produtos-novos", "bugfix/main", "develop-ana"))))


def testar_detector() -> None:
    print("\nO que tem de ser achado")
    for familia, nome, texto, arquivo in TEM_DE_ACHAR:
        achados = dados.procurar(texto, arquivo)
        checar(f"{familia}: {nome}", any(d.familia == familia for d in achados), f"achou {[(d.familia, d.tipo) for d in achados]} em {texto[:90]!r}")
    print("\nO que não pode ser acusado")
    for nome, texto, arquivo in NAO_PODE_ACUSAR:
        achados = dados.procurar(texto, arquivo)
        checar(nome, not achados, f"acusou {[(d.familia, d.tipo, d.valor[:50]) for d in achados]}")
    print("\nArquivo pelo nome")
    checar("os que não se versionam são barrados", not (passou := [a for a in ARQUIVOS_QUE_NAO_SOBEM if not dados.arquivo(a)]), str(passou))
    checar("os de código e modelo passam", not (barrou := [a for a in ARQUIVOS_QUE_SOBEM if dados.arquivo(a)]), str(barrou))
    checar("arquivo do harness é barrado", dados.arquivo(".harness/regras.md").familia == HARNESS)
    exif = b"\xff\xd8\xff\xe1\0\0Exif\0\0II*\0\x08\0\0\0\x01\0\x25\x88\x04\0\x01\0\0\0\x1a\0\0\0\0\0\0\0\x01\0\x02\0\x05\0\x03\0\0\0\0\0\0\0\0\0\0\0"
    checar("foto com GPS é reconhecida", dados.tem_gps(exif) and not dados.tem_gps(exif.replace(b"\x25\x88", b"\x26\x88")))
    checar("o valor nunca aparece por inteiro", all(d.valor not in d.mascarado and d.valor not in repr(d) for _, _, t, a in TEM_DE_ACHAR for d in dados.procurar(t, a) if d.familia not in (ARQUIVO, HARNESS)))


# ---------------------------------------------------------------- repositório, remoto, `gh` e `glab` de mentira
SSH = """import subprocess, sys
comando, caminho = sys.argv[-1].split(" ", 1)
sys.exit(subprocess.call(["git", comando.removeprefix("git-"), BASE + "/" + caminho.strip("'")]))
"""
GANCHO = """#!/bin/sh
i=0
while [ "$i" -lt "${GIT_PUSH_OPTION_COUNT:-0}" ]; do eval "printf '%s\\n' \\"\\$GIT_PUSH_OPTION_$i\\"" >> opcoes.txt; i=$((i+1)); done
[ "${GIT_PUSH_OPTION_COUNT:-0}" = 0 ] || echo "View merge request for x: https://gitlab.invalid/loja/api/-/merge_requests/7"
exit 0
"""
PROGRAMA = """import json, pathlib, sys
pasta = pathlib.Path(__file__).parent
(pasta / "chamada.json").write_text(json.dumps({"argumentos": sys.argv[1:], "entrada": sys.stdin.read()}), encoding="utf-8")
resposta = json.loads((pasta / "resposta.json").read_text(encoding="utf-8"))
print(resposta["texto"])
sys.exit(resposta["codigo"])
"""


class Bancada:
    """Um clone com remoto próprio. O endereço tem cara de servidor, num domínio que não existe (`.invalid`, RFC 2606); quem
    atende é um `ssh` de mentira nesta pasta."""

    def __init__(self, base: Path, nome: str, url: str = "git@gitlab.invalid:loja/api.git"):
        self.pasta = base / nome
        self.remoto = self.pasta / "servidor" / url.partition(":")[2]
        self.raiz = self.pasta / "clone"
        self.remoto.mkdir(parents=True)
        self.programas: dict[str, str] = {}
        (self.pasta / "ssh.py").write_text(SSH.replace("BASE", repr((self.pasta / "servidor").as_posix())), encoding="utf-8")
        python = Path(sys.executable).as_posix()
        self.ambiente = {"GIT_SSH_COMMAND": f'"{python}" "{(self.pasta / "ssh.py").as_posix()}"', "GIT_SSH_VARIANT": "ssh", "HARNESS_HOME": str(self.pasta / "casa"), "GIT_CONFIG_NOSYSTEM": "1",
                         "GIT_CONFIG_GLOBAL": str(self.pasta / "gitconfig"), "HOME": str(self.pasta), "USERPROFILE": str(self.pasta)}
        (self.pasta / "gitconfig").write_text("[user]\n\tname = Dev\n\temail = dev@lojacentral-7k2q.com.br\n[init]\n\tdefaultBranch = main\n[commit]\n\tgpgsign = false\n[core]\n\tautocrlf = false\n", encoding="utf-8")
        self.git("init", "-q", "--bare", ".", em=self.remoto)
        self.git("config", "receive.advertisePushOptions", "true", em=self.remoto)
        gancho = self.remoto / "hooks" / "post-receive"
        gancho.parent.mkdir(exist_ok=True)
        gancho.write_text(GANCHO, encoding="utf-8", newline="\n")
        gancho.chmod(0o755)
        self.raiz.mkdir()
        self.git("init", "-q", ".")
        self.git("remote", "add", "origin", url)
        self.escrever({"src/Pedido.cs": "class Pedido { }\n", "src/Velho.cs": "class Velho { }\n", ".gitignore": ".env\nbin/\n", "README.md": "# Loja\n"})
        self.git("add", "-A"), self.git("commit", "-qm", "base")
        self.git("push", "-q", "origin", "main:main", "main:develop"), self.git("remote", "set-head", "origin", "main")
        self.git("switch", "-qc", "feature/frete")

    def git(self, *argumentos: str, em: Path | None = None) -> str:
        feito = subprocess.run(["git", *argumentos], cwd=em or self.raiz, env={**os.environ, **self.ambiente}, **UTF8)
        if feito.returncode:
            raise RuntimeError(f"git {argumentos}: {feito.stdout}{feito.stderr}")
        return feito.stdout.strip()

    def escrever(self, arquivos: dict[str, str | bytes]) -> None:
        for nome, conteudo in arquivos.items():
            destino = self.raiz / nome
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(conteudo if isinstance(conteudo, bytes) else conteudo.encode("utf-8"))

    def commit(self, arquivos: dict[str, str | bytes], mensagem: str = "mexe") -> str:
        """Feito à mão, por fora da conferência."""
        self.escrever(arquivos)
        self.git("add", "-A", "-f"), self.git("commit", "-qm", mensagem)
        return self.git("rev-parse", "HEAD")

    def programa(self, nome: str, texto: str, codigo: int = 0) -> Path:
        pasta = self.pasta / nome
        pasta.mkdir(exist_ok=True)
        (pasta / "programa.py").write_text(PROGRAMA, encoding="utf-8")
        (pasta / "resposta.json").write_text(json.dumps({"texto": texto, "codigo": codigo}), encoding="utf-8")
        executavel = pasta / (f"{nome}.cmd" if os.name == "nt" else nome)
        executavel.write_text(f'@"{sys.executable}" "{pasta / "programa.py"}" %*\n' if os.name == "nt" else f'#!/bin/sh\nexec "{sys.executable}" "{pasta / "programa.py"}" "$@"\n', encoding="utf-8")
        executavel.chmod(0o755)
        self.programas[nome] = str(executavel)
        return pasta / "chamada.json"

    def rodar(self, *argumentos: str) -> tuple[int, str]:
        saida, aqui, antes = io.StringIO(), Path.cwd(), dict(os.environ)
        os.environ.update(self.ambiente)
        os.chdir(self.raiz)
        enviar.shutil = SimpleNamespace(which=self.programas.get)
        try:
            with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(saida):
                codigo = enviar.main(list(argumentos))
        except SystemExit as fim:
            codigo = int(fim.code or 0)
        finally:
            os.chdir(aqui)
            os.environ.clear(), os.environ.update(antes)
        return codigo, saida.getvalue()

    def no_remoto(self, ramo: str) -> str:
        feito = subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/heads/{ramo}"], cwd=self.remoto, **UTF8)
        return feito.stdout.strip()

    def ultimo(self) -> tuple[str, set[str]]:
        return self.git("log", "-1", "--format=%B"), set(self.git("show", "--name-only", "--format=", "-z", "HEAD").strip("\0").split("\0"))


CHAVE = re.compile(r"\[([0-9a-f]{8})\]")
for _nome in [n for n in os.environ if n.startswith("GIT_")]:  # configuração herdada (`insteadOf`, por exemplo) levaria o teste a um servidor de verdade
    del os.environ[_nome]


def testar_commit(base: Path) -> None:
    print("\nCommit")
    b = Bancada(base, "commit")
    b.escrever({"src/Pedido.cs": "class Pedido { int Frete; }\n", "src/Outro.cs": "class Outro { }\n", "src/rotas/[id].tsx": "export const x = 1;\n", "src/rotas/i.tsx": "export const y = 1;\n", "docs/guia do frete.md": "Olá\n"})
    codigo, saida = b.rodar("commit", "-m", "calcula o frete", "-m", "A regra nova vale para entrega expressa.", "src/Pedido.cs", "src/rotas/[id].tsx", "docs/guia do frete.md")
    mensagem, arquivos = b.ultimo()
    checar("leva só os arquivos nomeados, com colchete e espaço no nome", codigo == 0 and arquivos == {"src/Pedido.cs", "src/rotas/[id].tsx", "docs/guia do frete.md"}, f"{codigo} {arquivos} {saida}")
    checar("título e corpo viram parágrafos", mensagem == "calcula o frete\n\nA regra nova vale para entrega expressa.", mensagem)
    checar("diz o que ficou de fora", "Ficou fora do commit: " in saida and "src/Outro.cs" in saida and "src/rotas/i.tsx" in saida, saida)
    (b.raiz / "src/Velho.cs").rename(b.raiz / "src/Novo.cs")
    codigo, saida = b.rodar("commit", "-m", "renomeia", "src/Velho.cs", "src/Novo.cs")
    checar("arquivo renomeado e apagado", codigo == 0 and "src/Velho.cs" not in b.git("ls-files") and "src/Novo.cs" in b.git("ls-files"), saida)

    antes = b.git("rev-parse", "HEAD")
    client_id = guid()
    b.escrever({"src/appsettings.json": '{\n  "Nome": "Loja",\n  "Smtp": { "Password": "' + SENHA + '" },\n  "ClientId": "' + client_id + '"\n}\n'})
    codigo, saida = b.rodar("commit", "-m", "configura", "src/appsettings.json")
    checar("credencial e client id barram o commit", codigo == 1 and "credencial" in saida and "identificador" in saida and b.git("rev-parse", "HEAD") == antes, saida)
    checar("diz arquivo, linha, conserto e como liberar", "src/appsettings.json" in saida and "linha 3 " in saida and "linha 4 " in saida and "cofre" in saida and "liberar" in saida, saida)
    checar("o valor não aparece na mensagem", SENHA not in saida and client_id not in saida, saida)
    checar("nada fica preparado depois da recusa", not b.git("diff", "--cached", "--name-only"))
    documento = cpf()
    codigo, saida = b.rodar("commit", "-m", f"corrige o cadastro de {documento}", "src/Outro.cs")
    checar("CPF na mensagem barra", codigo == 1 and "mensagem do commit" in saida and documento not in saida, saida)
    codigo, saida = b.rodar("commit", "-m", "segue o .harness/regras.md", "src/Outro.cs")
    checar("menção ao harness na mensagem barra", codigo == 1 and "harness" in saida, saida)
    b.escrever({"src/Comentado.cs": "// ver .harness/regras.md\nclass C { }\n"})
    codigo, saida = b.rodar("commit", "-m", "comenta", "src/Comentado.cs")
    checar("menção ao harness no código barra", codigo == 1 and "linha 1 " in saida, saida)
    codigo, saida = b.rodar("commit", "-m", "tudo", "src")
    checar("pasta é recusada, com os nomes", codigo == 2 and "src/Outro.cs" in saida, saida)
    codigo, saida = b.rodar("commit", "-m", "tudo", ".")
    checar("ponto também", codigo == 2 and "src/Outro.cs" in saida, saida)
    b.escrever({".env": "A=1\n"})
    codigo, saida = b.rodar("commit", "-m", "ambiente", ".env")
    checar("ignorado pelo .gitignore é recusado", codigo == 1 and ".gitignore" in saida, saida)
    checar("arquivo fora do repositório é recusado", b.rodar("commit", "-m", "x", "../ssh.py")[0] == 2)
    checar("arquivo sem mudança é recusado", b.rodar("commit", "-m", "x", "README.md")[0] == 2)
    checar("sem mensagem é recusado", b.rodar("commit", "src/Outro.cs")[0] == 2)
    codigo, saida = b.rodar("commit", "-m", "outro\n\nCo-authored-by: Maria <maria.souza@lojacentral-7k2q.com.br>", "src/Outro.cs")
    checar("quem assina junto pode ser citado", codigo == 0, saida)

    b.escrever({"sql/carga.sql": ("insert into cliente values ('" + cpf() + "');\n").encode("utf-16"), "lib/calculo.dll": b"MZ\0\x01\x02", "img/logo.png": b"\x89PNG\r\n\x1a\n\0\0"})
    codigo, saida = b.rodar("commit", "-m", "carga", "sql/carga.sql")
    checar("script em UTF-16 é lido por dentro", codigo == 1 and "CPF" in saida, saida)
    checar("binário desconhecido barra, imagem comum não", b.rodar("commit", "-m", "lib", "lib/calculo.dll")[0] == 1 and b.rodar("commit", "-m", "logo", "img/logo.png")[0] == 0)

    b.escrever({".harness/trabalhos/frete.md": "veredito: aprovado\n\n## Arquivos autorizados\n- `src/Aberto.cs`\n", "src/Aberto.cs": "class Aberto { }\n"})
    b.git("config", "core.excludesFile", str(b.pasta / "fora")), (b.pasta / "fora").write_text(".harness/\n", encoding="utf-8")
    codigo, saida = b.rodar("commit", "-m", "frete", "src/Aberto.cs")
    checar("arquivo de trabalho aberto não é commitado", codigo == 1 and "`frete`" in saida and "--fechamento" in saida, saida)
    b.escrever({".harness/trabalhos/frete.md": "veredito: concluido\n\n## Arquivos autorizados\n- `src/Aberto.cs`\n"})
    checar("trabalho concluído libera o commit", b.rodar("commit", "-m", "frete", "src/Aberto.cs")[0] == 0)
    raiz = "veredito: particionado\npapel: raiz\nfilhos: [cotar, exibir]\n\n## Integração\n"
    parte = "veredito: concluido\npapel: parte\npai: pedido\nonda: {}\n\n## Arquivos autorizados\n- `src/{}.cs`\n"
    b.escrever({".harness/trabalhos/pedido.md": raiz, ".harness/trabalhos/cotar.md": parte.format(1, "Cotar"), ".harness/trabalhos/exibir.md": parte.format(2, "Exibir"),
                "src/Cotar.cs": "class Cotar { }\n", "src/Exibir.cs": "class Exibir { }\n"})
    codigo, saida = b.rodar("commit", "-m", "cotar", "src/Cotar.cs")
    checar("parte entregue espera a integração da onda dela", codigo == 1 and "onda 1 de `pedido`" in saida and "--integrar pedido" in saida, saida)
    b.escrever({".harness/trabalhos/pedido.md": raiz + "- onda 1 integrada | 2026-01-05 | validar_entrega.py | 0\n"})
    checar("onda integrada libera os arquivos dela", b.rodar("commit", "-m", "cotar", "src/Cotar.cs")[0] == 0)
    checar("e só os dela", b.rodar("commit", "-m", "exibir", "src/Exibir.cs")[0] == 1)

    gancho = b.raiz / ".git/hooks/pre-commit"
    gancho.parent.mkdir(exist_ok=True)
    gancho.write_text("#!/bin/sh\necho 'lint: ponto e vírgula faltando'\nexit 1\n", encoding="utf-8", newline="\n"), gancho.chmod(0o755)
    b.escrever({"src/Lint.cs": "class Lint { }\n"})
    codigo, saida = b.rodar("commit", "-m", "lint", "src/Lint.cs")
    checar("o gancho do próprio repositório roda, e a recusa dele aparece", codigo == 3 and "ponto e vírgula" in saida, saida)
    gancho.unlink()

    b.git("config", "user.email", "fulana.de.tal" + "@" + "gmail.com")
    codigo, saida = b.rodar("commit", "-m", "lint", "src/Lint.cs")
    checar("e-mail pessoal que o remoto não conhece barra", codigo == 1 and "autor do commit" in saida, saida)
    b.git("config", "--unset", "user.email")

    b.git("clean", "-fdxq"), b.git("switch", "-qc", "conflito", "origin/main"), b.commit({"src/Pedido.cs": "class Pedido { int A; }\n"}), b.git("switch", "-qc", "feature/junta", "origin/main"), b.commit({"src/Pedido.cs": "class Pedido { int B; }\n"})
    subprocess.run(["git", "merge", "-q", "conflito"], cwd=b.raiz, env={**os.environ, **b.ambiente}, **UTF8)
    codigo, saida = b.rodar("commit", "-m", "junta", "src/Pedido.cs")
    checar("marca de conflito barra", codigo == 1 and "marca de conflito" in saida, saida)
    b.escrever({"src/Pedido.cs": "class Pedido { int A; int B; }\n"})
    codigo, saida = b.rodar("commit", "-m", "junta", "src/Pedido.cs")
    checar("merge resolvido vira commit de merge", codigo == 0 and len(b.git("log", "-1", "--format=%P").split()) == 2, saida)


def testar_push(base: Path) -> None:
    print("\nPush")
    b = Bancada(base, "push")
    b.escrever({"src/Frete.cs": "class Frete { }\n"})
    b.rodar("commit", "-m", "frete", "src/Frete.cs"), b.git("config", "push.followTags", "true"), b.git("tag", "-a", "v9", "-m", "nove")
    codigo, saida = b.rodar("push")
    checar("commit limpo sobe para o ramo de mesmo nome", codigo == 0 and b.no_remoto("feature/frete") == b.git("rev-parse", "HEAD"), saida)
    checar("o ramo passa a acompanhar o remoto, e a tag não vai junto", b.git("rev-parse", "--abbrev-ref", "@{upstream}") == "origin/feature/frete" and not b.git("tag", em=b.remoto))
    codigo, saida = b.rodar("push")
    checar("sem novidade, avisa", codigo == 0 and "Nada a enviar" in saida, saida)

    segredo = "gl" + "pat-" + misto(20)
    com = b.commit({"src/Token.cs": f'class T {{ string t = "{segredo}"; }}\n'}, "põe")
    b.commit({"src/Token.cs": 'class T { string t = Ler("TOKEN"); }\n'}, "tira")
    codigo, saida = b.rodar("push")
    checar("segredo posto num commit e tirado no seguinte barra", codigo == 1 and com[:9] in saida and "GitLab" in saida and segredo not in saida and b.no_remoto("feature/frete") != b.git("rev-parse", "HEAD"), saida)
    volta = re.search(r"git reset --soft ([0-9a-f]+)", saida)
    checar("ensina a refazer os commits que não subiram", bool(volta), saida)
    b.git("reset", "-q", "--soft", volta.group(1)), b.git("commit", "-qm", "lê o token do ambiente")
    checar("refeito, sobe", b.rodar("push")[0] == 0 and b.no_remoto("feature/frete") == b.git("rev-parse", "HEAD"))

    b.commit({"src/A.cs": "class A { }\n"}, f"corrige\n\nsenha: {SENHA}")
    codigo, saida = b.rodar("push")
    checar("senha na mensagem de um commit feito à mão barra", codigo == 1 and "mensagem do commit" in saida, saida)
    b.git("commit", "-q", "--amend", "-m", "corrige")
    b.commit({".env": "A=1\n"}, "ambiente")
    codigo, saida = b.rodar("push")
    checar("arquivo de ambiente posto à força barra", codigo == 1 and "Arquivo de ambiente" in saida, saida)
    b.git("reset", "-q", "--hard", "HEAD~1"), b.commit({"bin/notas.txt": "x\n"}, "saída")
    codigo, saida = b.rodar("push")
    checar("o que o .gitignore deixa de fora também", codigo == 1 and "bin/notas.txt" in saida and ".gitignore" in saida, saida)
    b.git("reset", "-q", "--hard", "HEAD~1")

    b.git("switch", "-qc", "feature/lado", "HEAD~1"), b.commit({"src/Lado.cs": "class Lado { }\n"}), b.git("switch", "-q", "feature/frete"), b.git("merge", "-q", "--no-commit", "feature/lado")
    b.escrever({"src/Lado.cs": 'class Lado { string s = "' + "gh" + "p_" + misto(36) + '"; }\n'}), b.git("add", "-A"), b.git("commit", "-qm", "junta")
    codigo, saida = b.rodar("push")
    checar("segredo posto na resolução de um merge barra", codigo == 1 and "GitHub" in saida and "src/Lado.cs" in saida, saida)

    b.git("switch", "-q", "main"), b.commit({"src/Direto.cs": "class Direto { }\n"})
    checar("opção abreviada não vale: `--dir` escaparia da pergunta", b.rodar("push", "--dir")[0] == 2)
    codigo, saida = b.rodar("push")
    checar("ramo compartilhado é recusado", codigo == 1 and "compartilhado" in saida and b.no_remoto("main") != b.git("rev-parse", "HEAD"), saida)
    checar("com --direto, vai", b.rodar("push", "--direto")[0] == 0 and b.no_remoto("main") == b.git("rev-parse", "HEAD"))
    b.git("switch", "-qc", "feature/outra", "--track", "origin/main"), b.commit({"src/Outra.cs": "class Outra { }\n"})
    principal = b.no_remoto("main")
    checar("ramo criado de origin/main não sobe para o main", b.rodar("push")[0] == 0 and b.no_remoto("main") == principal and b.no_remoto("feature/outra") == b.git("rev-parse", "HEAD"))
    b.git("commit", "-q", "--amend", "-m", "outra história")
    codigo, saida = b.rodar("push")
    checar("histórico reescrito não vai à força", codigo == 3 and "à força" in saida, saida)
    b.git("switch", "-q", "--detach")
    checar("HEAD solto é recusado", b.rodar("push")[0] == 1)

    b.git("switch", "-q", "feature/frete"), b.git("reset", "-q", "--hard", "origin/feature/frete"), b.git("remote", "set-url", "origin", "git@gitlab.invalid:loja/nao-existe.git"), b.commit({"src/Z.cs": "class Z { }\n"})
    codigo, saida = b.rodar("push")
    checar("remoto que não responde devolve o erro do git", codigo == 3 and "recusou" in saida, saida)


def testar_proposta(base: Path) -> None:
    print("\nPR e MR")
    corpo = "## O que muda\nO frete expresso usa a tabela nova.\n\n## Como testar\n`dotnet test`"
    b = Bancada(base, "gitlab")
    b.git("switch", "-q", "main"), b.git("switch", "-qc", "develop", "origin/develop"), b.commit({"src/Dev.cs": "class Dev { }\n"}), b.git("push", "-q", "origin", "develop"), b.git("switch", "-qc", "feature/mr")
    b.commit({"src/Frete.cs": "class Frete { }\n"}, "frete")
    (b.pasta / "corpo.md").write_text(corpo, encoding="utf-8")
    codigo, saida = b.rodar("mr", "--titulo", f"Frete para {guid()}", "--corpo", f"client_id: {guid()}")
    checar("client id no corpo barra, e o ramo não sobe", codigo == 1 and "corpo do MR" in saida and not b.no_remoto("feature/mr"), saida)
    checar("menção ao harness no corpo barra", b.rodar("mr", "--titulo", "Frete", "--corpo", "ver .harness/trabalhos/frete.md")[0] == 1)
    codigo, saida = b.rodar("mr", "--titulo", "Frete expresso", "--corpo-de", str(b.pasta / "corpo.md"), "--rascunho")
    opcoes = (b.remoto / "opcoes.txt").read_text(encoding="utf-8").splitlines() if (b.remoto / "opcoes.txt").exists() else []
    checar("sem glab, o próprio push abre o MR", codigo == 0 and "merge_requests/7" in saida and "merge_request.create" in opcoes and "merge_request.title=Frete expresso" in opcoes and "merge_request.draft" in opcoes, f"{saida} {opcoes}")
    checar("o corpo vai inteiro, com as quebras de linha", f"merge_request.description={corpo}".replace("\n", "\\n") in opcoes, str(opcoes))
    checar("o destino é o ramo de onde este saiu", "merge_request.target=develop" in opcoes, str(opcoes))
    codigo, saida = b.rodar("mr", "--titulo", "Frete expresso", "--corpo", "x")
    link = re.search(r"https://\S+", saida)
    campos = parse_qs(urlsplit(link.group(0)).query) if link else {}
    checar("ramo que já subiu ganha o link preenchido", codigo == 0 and campos.get("merge_request[source_branch]") == ["feature/mr"] and campos.get("merge_request[target_branch]") == ["develop"], saida)
    chamada = b.programa("glab", "https://gitlab.invalid/loja/api/-/merge_requests/9")
    codigo, saida = b.rodar("mr", "--titulo", "Frete expresso", "--corpo", corpo, "--base", "main")
    argumentos = json.loads(chamada.read_text(encoding="utf-8"))["argumentos"]
    checar("com glab, é ele quem abre", codigo == 0 and "merge_requests/9" in saida and argumentos[:2] == ["mr", "create"] and argumentos[argumentos.index("--target-branch") + 1] == "main" and corpo in argumentos, f"{saida} {argumentos}")
    checar("destino que o remoto não tem é recusado", b.rodar("mr", "--titulo", "x", "--corpo", "x", "--base", "nada")[0] == 2)
    b.git("switch", "-q", "develop")
    checar("do ramo compartilhado não sai MR", b.rodar("mr", "--titulo", "x", "--corpo", "x")[0] == 1)
    b.git("switch", "-qc", "feature/vazia")
    codigo, saida = b.rodar("mr", "--titulo", "x", "--corpo", "x")
    checar("ramo sem commit próprio não tem o que propor", codigo == 1 and "não há o que propor" in saida, saida)

    b = Bancada(base, "github", "git@github.invalid:loja/api.git")
    b.commit({"src/Frete.cs": "class Frete { }\n"}, "frete")
    codigo, saida = b.rodar("pr", "--titulo", "Frete & prazo", "--corpo", corpo)
    link = re.search(r"https://github\.invalid/loja/api/compare/\S+", saida)
    campos = parse_qs(urlsplit(link.group(0)).query) if link else {}
    checar("sem gh, o ramo sobe e sai o link preenchido", codigo == 0 and b.no_remoto("feature/frete") and campos.get("title") == ["Frete & prazo"] and campos.get("body") == [corpo], saida)
    chamada = b.programa("gh", "https://github.invalid/loja/api/pull/12")
    codigo, saida = b.rodar("pr", "-t", "Frete", "-b", corpo, "-d")
    feito = json.loads(chamada.read_text(encoding="utf-8"))
    checar("com gh, o PR abre com corpo pela entrada", codigo == 0 and "pull/12" in saida and feito["entrada"] == corpo and "--draft" in feito["argumentos"] and "feature/frete" in feito["argumentos"], f"{saida} {feito}")
    b.programa("gh", 'a pull request for branch "feature/frete" into branch "main" already exists:\nhttps://github.invalid/loja/api/pull/12', 1)
    codigo, saida = b.rodar("pr", "-t", "Frete", "-b", corpo)
    checar("PR que já existe só recebe os commits", codigo == 0 and "já existia" in saida and "pull/12" in saida, saida)
    b.programa("gh", "To get started with GitHub CLI, please run:  gh auth login", 4)
    codigo, saida = b.rodar("pr", "-t", "Frete", "-b", corpo)
    checar("gh sem login mostra o erro e o link", codigo == 3 and "gh auth login" in saida and "/compare/main...feature/frete" in saida, saida)


def testar_liberacao(base: Path) -> None:
    print("\nConferir, liberar e o que já está publicado")
    b = Bancada(base, "liberar")
    antigo, novo = SENHA, "Kp" + "9!" + misto(9)
    b.git("switch", "-q", "main"), b.commit({"src/legado.json": f'{{ "Password": "{antigo}" }}\n'}), b.git("push", "-q", "origin", "main"), b.git("switch", "-qc", "feature/legado")
    b.escrever({"src/legado.json": f'{{ "Nome": "Loja", "Password": "{antigo}" }}\n'})
    codigo, saida = b.rodar("commit", "-m", "nomeia", "src/legado.json")
    checar("valor que o remoto já tem avisa, sem barrar", codigo == 0 and "Já estava no remoto" in saida, saida)
    b.escrever({"src/legado.json": f'{{ "Password": "{novo}", "cvv": "837" }}\n'})
    codigo, saida = b.rodar("conferir")
    chaves = CHAVE.findall(saida)
    checar("conferir mostra o que barraria, sem commitar", codigo == 1 and len(chaves) == 2 and "1 commit(s)" in saida and "Mensagens deste repositório" in saida, saida)
    checar("lembra o que só a leitura pega", "endereço" in saida and "salário" in saida, saida)
    checar("liberar exige nome de pessoa", b.rodar("liberar", chaves[0], "--quem", "Claude", "--motivo", "é valor de teste do time")[0] == 2 and b.rodar("liberar", chaves[0], "--motivo", "é valor de teste do time")[0] == 2)
    checar("liberar exige motivo", b.rodar("liberar", chaves[0], "--quem", "Maria", "--motivo", "ok")[0] == 2)
    checar("só se libera o que foi mostrado", b.rodar("liberar", "00000000", "--quem", "Maria", "--motivo", "é valor de teste do time")[0] == 2)
    codigo, saida = b.rodar("liberar", chaves[0], "--quem", "Maria", "--motivo", "é valor de teste do time")
    checar("a liberação é por valor", codigo == 0 and b.rodar("commit", "-m", "troca", "src/legado.json")[0] == 1)
    codigo, saida = b.rodar("conferir")
    checar("o liberado não volta", CHAVE.findall(saida) == [chaves[1]], saida)
    b.rodar("liberar", chaves[1], "--quem", "Maria", "--motivo", "é valor de teste do time")
    checar("tudo liberado, o commit e o push passam", b.rodar("commit", "-m", "troca", "src/legado.json")[0] == 0 and b.rodar("push")[0] == 0)
    guardado = "".join(p.read_text(encoding="utf-8") for p in (b.pasta / "casa").rglob("*.json"))
    massa = [cpf() for _ in range(30)]
    b.escrever({"tests/massa.json": json.dumps({"cpfs": massa}, indent=1) + "\n"})
    codigo, saida = b.rodar("commit", "-m", "massa", "tests/massa.json")
    checar("massa de dados mostra os primeiros e conta o resto", codigo == 1 and len(CHAVE.findall(saida)) == 8 and "22 de CPF" in saida and "nome do arquivo" in saida, saida)
    codigo, saida = b.rodar("liberar", "tests/massa.json", "--quem", "Claudete Souza", "--motivo", "gerados por ferramenta, de ninguém")
    checar("libera o arquivo inteiro de uma vez, e Claudete é gente", codigo == 0 and "30 de CPF" in saida and b.rodar("commit", "-m", "massa", "tests/massa.json")[0] == 0, saida)
    b.escrever({"tests/massa.json": json.dumps({"cpfs": [*massa, cpf()]}, indent=1) + "\n"})
    codigo, saida = b.rodar("commit", "-m", "mais um", "tests/massa.json")
    checar("o valor que entrou depois volta a perguntar", codigo == 1 and len(CHAVE.findall(saida)) == 1, saida)
    b.git("checkout", "-q", "--", "tests/massa.json")
    checar("o registro guarda quem e por quê, nunca o valor", "Maria" in guardado and "teste do time" in guardado and novo not in guardado and antigo not in guardado, guardado[:300])
    texto = b.pasta / "texto.txt"
    texto.write_text(f"o cliente {cpf()} reclamou", encoding="utf-8")
    checar("um texto solto também se confere", b.rodar("conferir", "--texto", str(texto))[0] == 1)

    feito = subprocess.run([sys.executable, str(NUCLEO / "enviar.py"), "commit", "-F", "-", "src/Acento.cs"], cwd=b.raiz, env={**os.environ, **b.ambiente}, input="título com acentuação\n\né só isso".encode(), capture_output=True) \
        if not b.escrever({"src/Acento.cs": "class Acento { }\n"}) else None
    checar("a mensagem pela entrada mantém o acento", feito.returncode == 0 and b.ultimo()[0] == "título com acentuação\n\né só isso", feito.stdout.decode("utf-8", "replace"))

    vazio = b.pasta / "novo"
    vazio.mkdir()
    b.raiz = vazio
    b.git("init", "-q", "."), b.escrever({"leia.md": "# Loja\n", "chave.pem": "-----BEGIN PRIV" + "ATE KEY-----\n" + misto(64) + "\n"})
    checar("primeiro commit de um repositório novo", b.rodar("commit", "-m", "começa", "leia.md")[0] == 0 and b.rodar("commit", "-m", "chave", "chave.pem")[0] == 1)
    codigo, saida = b.rodar("push", "--direto")
    checar("sem remoto, diz o que falta", codigo == 1 and "git remote add" in saida, saida)


def main() -> int:
    testar_nomes(), testar_detector()
    with tempfile.TemporaryDirectory(prefix="harness-envio-", ignore_cleanup_errors=True) as pasta:
        for teste in (testar_commit, testar_push, testar_proposta, testar_liberacao):
            teste(Path(pasta).resolve())
    print(f"\n{falhas} falha(s)")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
