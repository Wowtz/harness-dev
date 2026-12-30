#!/usr/bin/env python3
"""Catálogo de fragilidades: o que cada regra de segurança procura, como se explora e como se conserta.

Um detector devolve `Achado`; o texto que o humano e o agente leem vem daqui, um lugar só. Cada regra aponta a
fragilidade no MITRE CWE, a categoria no OWASP Top 10 2025 (ou API Security Top 10 2023) e a folha de consulta do OWASP
que a base local guarda, para o detalhe sair sem internet (`harness_seguranca`, `seguranca.py --explicar <regra>`).

Gravidade é a do código como está; quem a muda é a exposição (`seguranca.py`): o mesmo template montado com texto do
usuário é crítico quando alguém sem login chega até ele. Certeza `provado`: o trecho é a falha. `candidato`: o trecho só é
falha se a origem do valor ou o uso confirmar, e quem confirma é a leitura do código, nunca o detector.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from dataclasses import dataclass, field

GRAVIDADES = ("critica", "alta", "media", "baixa")
ROTULO = {"critica": "CRÍTICA", "alta": "ALTA", "media": "MÉDIA", "baixa": "BAIXA"}
PROVADO, CANDIDATO = "provado", "candidato"

# De onde vem o valor que chega ao ponto perigoso, do inofensivo ao pior.
FIXO, CONFIG, DESCONHECIDA, GUARDADO, PARAMETRO, ENTRADA = range(6)
NOME_ORIGEM = {FIXO: "texto fixo", CONFIG: "configuração", DESCONHECIDA: "origem não provada",
               GUARDADO: "banco, arquivo ou outro serviço", PARAMETRO: "parâmetro do método",
               ENTRADA: "entrada do usuário"}


@dataclass(frozen=True)
class Regra:
    titulo: str
    gravidade: str
    cwe: str
    owasp: str
    ataque: str
    conserto: str
    folha: str = ""
    exemplo: str = ""


REGRAS: dict[str, Regra] = {
    # ------------------------------------------------------------ injeção (A05)
    "template-de-entrada": Regra(
        "Texto de fora vira template (SSTI)", "alta", "CWE-1336", "A05:2025",
        "Quem controla o texto do template escreve código do motor: em Razor é C# rodando no servidor (comando, arquivo, "
        "credencial da AWS); em Scriban, Fluid, DotLiquid ou Handlebars é ler o modelo, travar o processo ou fugir da "
        "sandbox por uma falha da versão.",
        "Template é código: fica em arquivo ou recurso do projeto, escolhido por uma chave de lista fechada; o que vem de "
        "fora entra só como variável. Se o negócio exige template editável, use motor sem lógica, só para papel "
        "autorizado, com auditoria, modelo mínimo e processo isolado sem credencial.",
        "Server_Side_Template_Injection_Prevention", "template-seguro"),
    "codigo-dinamico": Regra(
        "Texto de fora vira código ou expressão", "alta", "CWE-94", "A05:2025",
        "CSharpScript, motor de JavaScript, eval, Function, expressão do Dynamic LINQ ou tipo escolhido por nome executam o "
        "que o invasor mandar, com o acesso do processo.",
        "Troque a avaliação por uma lista fechada de operações (dicionário chave → função). Ordenação e filtro dinâmicos: "
        "dicionário nome público → expressão.", "Injection_Prevention"),
    "comando-do-sistema": Regra(
        "Comando do sistema montado com valor de fora", "alta", "CWE-78", "A05:2025",
        "Um `; curl …` ou `&&` no valor roda outro programa no servidor; com argumento, troca opções do executável.",
        "Use a API da linguagem no lugar do comando. Se não houver, executável fixo, `UseShellExecute = false` e cada "
        "argumento em `ArgumentList` (no Node, `execFile` com lista), validado por lista fechada.",
        "OS_Command_Injection_Defense", "comando-seguro"),
    "sql-concatenado": Regra(
        "SQL montado com texto", "alta", "CWE-89", "A05:2025",
        "`' OR 1=1` ou `; DROP` no valor lê, altera ou apaga o banco; em alguns bancos executa comando do sistema.",
        "Valor vira parâmetro (`FromSql`/`ExecuteSql` com $\"\" no EF Core, `@nome` no Dapper e no SqlCommand). Nome de "
        "coluna ou tabela só de lista fechada.", "SQL_Injection_Prevention", "consulta-sql-bruta"),
    "nosql-concatenado": Regra(
        "Filtro de NoSQL montado com texto", "alta", "CWE-943", "A05:2025",
        "`{\"$ne\": null}` ou `$where` no valor muda o filtro e devolve o registro dos outros.",
        "Monte o filtro com o construtor tipado (`Builders<T>.Filter`), nunca com JSON interpolado; desligue `$where`.",
        "NoSQL_Security"),
    "ldap-xpath-concatenado": Regra(
        "Filtro LDAP ou XPath montado com texto", "alta", "CWE-90", "A05:2025",
        "`*)(uid=*` no login vira \"qualquer usuário\" no diretório; no XPath, a condição passa a ser sempre verdadeira.",
        "Escape o valor pelo RFC 4515 (LDAP) ou use variável no XPath; valide por lista de caracteres permitidos.",
        "LDAP_Injection_Prevention"),
    "filtro-do-cliente": Regra(
        "Quem chama escolhe por qual campo filtrar", "media", "CWE-943", "A01:2025 · API3:2023",
        "O campo não aparece na resposta, mas dá para filtrar por ele: `$filter=startswith(SenhaHash,'a')` responde sim ou não, e "
        "letra por letra o valor inteiro sai (ORM leak).",
        "Lista fechada: nome público → expressão, só do que a tela usa. OData: esconda a propriedade no EDM e fixe `PageSize`, "
        "`AllowedQueryOptions` e `AllowedOrderByProperties`. GraphQL: tipo de filtro próprio. Prisma, Sequelize e Django: monte o "
        "`where` campo a campo, nunca com a query string inteira.", "Injection_Prevention"),
    "formula-em-planilha": Regra(
        "Texto do usuário vira fórmula na planilha exportada", "media", "CWE-1236", "A05:2025",
        "Um nome cadastrado como `=HYPERLINK(…)` ou `@SUM(…)` executa quando alguém do time abre o CSV: manda o conteúdo das outras "
        "células para fora ou abre um programa.",
        "Apóstrofo na frente do texto que começa com `=`, `+`, `-`, `@`, tabulação ou quebra de linha, só nas colunas de texto: em "
        "coluna numérica ele estraga o valor negativo. XLSX com célula tipada não tem o problema.", "Input_Validation", "exportar-planilha"),
    "html-sem-escape": Regra(
        "HTML montado sem escape (XSS)", "alta", "CWE-79", "A05:2025",
        "Um `<script>` ou `onerror=` no valor roda no navegador da vítima: rouba o token, age como ela ou troca a tela de "
        "pagamento.",
        "Deixe o escape do framework ligado (Razor, `{{ }}` do Angular, `textContent`). HTML de verdade passa por "
        "sanitizador (HtmlSanitizer, DOMPurify) e por CSP com nonce e Trusted Types.",
        "Cross_Site_Scripting_Prevention", "cabecalhos-de-seguranca"),
    "regex-catastrofica": Regra(
        "Expressão regular que trava com entrada maliciosa", "media", "CWE-1333", "A06:2025",
        "Um texto curto feito para o retrocesso (`aaaaaaaa!`) ocupa um núcleo por minutos: poucas requisições derrubam a API.",
        "`[GeneratedRegex(…, matchTimeoutMilliseconds: …)]` ou `RegexOptions.NonBacktracking`, e limite de tamanho antes.",
        "Denial_of_Service"),
    # ------------------------------------------------------------ acesso (A01, A07, API)
    "endpoint-sem-autenticacao": Regra(
        "Endpoint que qualquer um chama", "alta", "CWE-306", "A07:2025 · API2:2023",
        "Quem acha a URL usa a função. \"É só interna\" e \"ninguém conhece a rota\" não são controle: varredura e código do front "
        "entregam o endereço.",
        "Política padrão que exige login no host (`FallbackPolicy = RequireAuthenticatedUser`) e `[Authorize(Policy = …)]` "
        "no endpoint; aberto só com `[AllowAnonymous]` explícito, limite de taxa e motivo registrado.",
        "Authorization", "autorizacao-padrao"),
    "api-sem-autenticacao": Regra(
        "API inteira sem autenticação", "alta", "CWE-306", "A07:2025 · API2:2023",
        "Nenhum endpoint do projeto pede credencial. Se o balanceador, o API Gateway ou um pod vizinho chega nela, qualquer "
        "um chega: rede interna não é controle depois de uma invasão.",
        "Autentique também entre serviços (JWT do provedor, mTLS ou IAM), com política padrão que exige login; a rede fechada "
        "fica como segunda camada.", "Microservices_Security", "autorizacao-padrao"),
    "sem-politica-padrao": Regra(
        "Endpoint novo nasce aberto", "media", "CWE-862", "A01:2025 · API5:2023",
        "Sem política padrão, basta alguém esquecer o `[Authorize]` num controller novo para ele ficar público, sem erro nem "
        "aviso.",
        "`AddAuthorizationBuilder().SetFallbackPolicy(…RequireAuthenticatedUser().Build())`: o esquecimento passa a dar 401. O "
        "que é público declara `[AllowAnonymous]`.", "DotNet_Security", "autorizacao-padrao"),
    "autorizacao-ignorada": Regra(
        "[Authorize] anulado por [AllowAnonymous]", "alta", "CWE-863", "A01:2025 · API5:2023",
        "`[AllowAnonymous]` na classe vence o `[Authorize]` do método: o endpoint parece protegido e está aberto.",
        "Tire o `[AllowAnonymous]` da classe e ponha só nos métodos públicos.", "DotNet_Security", "autorizacao-padrao"),
    "objeto-sem-dono": Regra(
        "Id na rota sem conferir o dono (IDOR/BOLA)", "media", "CWE-639", "A01:2025 · API1:2023",
        "Logado com a própria conta, o invasor troca o id da URL e lê ou altera o registro dos outros.",
        "Filtre pela identidade do token na própria consulta (`Where(x => x.Id == id && x.ClienteId == usuario.ClienteId)`) ou "
        "chame `IAuthorizationService.AuthorizeAsync(User, recurso, politica)`; responda 404 quando não for dele.",
        "Insecure_Direct_Object_Reference_Prevention", "autorizacao"),
    "funcao-sem-permissao": Regra(
        "Função de administrador que qualquer logado chama", "alta", "CWE-285", "A01:2025 · API5:2023",
        "Com uma conta comum, o invasor chama direto o endpoint que a tela só mostra ao administrador: aprova, estorna, muda "
        "limite ou perfil.",
        "`[Authorize(Policy = …)]` com o papel no próprio endpoint; esconder o botão no front não protege.", "Authorization",
        "autorizacao"),
    "falha-de-negocio": Regra(
        "Regra de negócio que dá para burlar", "alta", "CWE-841", "A06:2025 · API6:2023",
        "Cada chamada é válida, a sequência não: pular a etapa do pagamento, mandar valor negativo, usar o cupom duas vezes ao "
        "mesmo tempo, repetir a requisição.",
        "A cada etapa o servidor confere o estado atual, os limites e o dono, com a condição no próprio comando que grava.",
        "Business_Logic_Security", "escrita-atomica"),
    "escrita-em-massa": Regra(
        "Entidade do banco recebida direto no corpo", "media", "CWE-915", "A08:2025 · API3:2023",
        "O invasor manda campos que a tela não mostra (`\"Perfil\":\"Admin\"`, `\"Saldo\":…`) e o binder grava.",
        "Receba um command/DTO só com os campos permitidos e mapeie para a entidade por método de intenção.",
        "Mass_Assignment", "command"),
    "redirecionamento-aberto": Regra(
        "Redireciona para a URL que vier", "media", "CWE-601", "A01:2025",
        "`?returnUrl=https://falso` manda a vítima do seu domínio para a página clonada; em login, entrega o código do OAuth.",
        "`LocalRedirect(url)` ou `Url.IsLocalUrl(url)`; destino externo só de lista fechada.",
        "Unvalidated_Redirects_and_Forwards"),
    "caminho-de-entrada": Regra(
        "Caminho de arquivo montado com valor de fora", "alta", "CWE-22", "A01:2025",
        "`../../appsettings.json` lê segredo; na gravação ou no unzip (`../` dentro do zip), sobrescreve arquivo do sistema.",
        "O usuário informa um id, e o servidor acha o arquivo. Se precisar do nome: `Path.GetFileName`, depois "
        "`Path.GetFullPath` e conferir que começa pela pasta base.", "Path_Traversal_Prevention", "arquivo-seguro"),
    "upload-sem-controle": Regra(
        "Upload sem limite, tipo ou nome controlado", "media", "CWE-434", "A06:2025",
        "Um `.aspx`, `.html` ou `.svg` servido pelo próprio domínio vira código ou XSS; arquivo gigante enche o disco.",
        "Nome gerado no servidor, lista de extensões com assinatura conferida, limite de tamanho, antivírus e guarda fora da "
        "pasta pública (bucket privado).", "File_Upload", "arquivo-seguro"),
    "requisicao-para-url-de-entrada": Regra(
        "Servidor chama a URL que vier (SSRF)", "alta", "CWE-918", "A01:2025 · API7:2023",
        "`http://169.254.169.254/latest/meta-data/` devolve a credencial da AWS da máquina; a mesma porta alcança serviços "
        "internos que a internet não vê.",
        "Destino vem de configuração ou de lista fechada de hosts, só https, sem seguir redirecionamento. Se a URL precisa vir de "
        "fora, bloqueie o IP interno na conexão (`Microsoft.Security.AntiSSRF`); na AWS, exija IMDSv2.", "Server_Side_Request_Forgery_Prevention", "http-de-saida"),
    "html-para-documento": Regra(
        "HTML de fora renderizado no servidor", "alta", "CWE-918", "A01:2025 · API7:2023",
        "`<iframe src=\"http://169.254.169.254/…\">` ou `file:///` no HTML faz o gerador de PDF trazer credencial e arquivo do "
        "servidor dentro do documento.",
        "Escape o valor antes do template, bloqueie rede e `file:` no motor e renderize em processo descartável sem "
        "credencial.", "Server_Side_Document_and_Media_Rendering", "template-seguro"),
    "cors-aberto": Regra(
        "CORS que aceita qualquer site", "media", "CWE-942", "A02:2025",
        "Com credencial liberada, uma página do invasor lê a API como se fosse a vítima logada.",
        "`WithOrigins(…)` com a lista dos seus domínios; nunca `SetIsOriginAllowed(_ => true)` com `AllowCredentials()`.",
        "CORS_Security", "cabecalhos-de-seguranca"),
    "csrf-desligado": Regra(
        "Proteção contra CSRF desligada", "media", "CWE-352", "A01:2025",
        "Em login por cookie, um formulário escondido em outro site transfere, troca a senha ou apaga como a vítima.",
        "Mantenha o antiforgery em tudo que muda dado com cookie, e o cookie `SameSite=Lax` ou `Strict`.",
        "Cross-Site_Request_Forgery_Prevention", "sessao-no-navegador"),
    "autorizacao-falha-aberta": Regra(
        "Erro na verificação libera o acesso", "alta", "CWE-636", "A10:2025",
        "Derrubar ou confundir o serviço de permissão (token malformado, tempo esgotado) passa a valer como \"autorizado\".",
        "No erro, negue: `catch` da verificação devolve falso ou relança, nunca `true` nem `Succeed`.",
        "Error_Handling", "autorizacao-padrao"),
    "webhook-sem-assinatura": Regra(
        "Webhook que aceita qualquer remetente", "alta", "CWE-345", "A08:2025",
        "Quem descobre a URL manda \"pagamento aprovado\" falso.",
        "Confira o HMAC do corpo bruto com `CryptographicOperations.FixedTimeEquals`, recuse carimbo de tempo velho e id "
        "repetido.", "Webhook_Security", "webhook-assinado"),
    "webhook-incompleto": Regra(
        "Webhook que confere a assinatura e esquece o resto", "media", "CWE-294", "A07:2025 · API10:2023",
        "O aviso assinado e verdadeiro é capturado e mandado de novo: sem hora nem id único, cada repetição credita outra vez. "
        "Sem conferir na API do provedor, a chave que vazou basta para fabricar \"pago\".",
        "Hora do envio com tolerância de 5 minutos quando o provedor a assina, id do aviso com índice único, gravar ou enfileirar "
        "antes de responder 2xx e, para dinheiro, buscar valor, situação e destinatário na API do provedor antes do efeito. "
        "HMAC sobre os bytes recebidos, nunca sobre o JSON refeito.", "Webhook_Security", "webhook-assinado"),
    "mtls-sem-efeito": Regra(
        "Certificado do cliente pedido e não conferido", "alta", "CWE-295", "A07:2025 · API2:2023",
        "O mTLS aparece na configuração, mas entra quem não manda certificado, quem fez o próprio em casa ou quem escreve o "
        "cabeçalho que o proxy deveria preencher: o certificado é público, a chave é que não é.",
        "Exija o certificado na borda (`ssl_verify_client on`, `RequireCertificate`), confira a cadeia **e** de quem ele é "
        "(`OnCertificateValidated` com a digital ou o titular esperado), apague na borda o cabeçalho de certificado que vem de fora "
        "e feche o caminho que não passa por ela.", "Transport_Layer_Security", "webhook-pix"),
    "painel-aberto": Regra(
        "Painel de operação aberto", "alta", "CWE-306", "A07:2025",
        "O painel do Hangfire, o Elmah ou o CrystalQuartz mostra parâmetros, erros e credenciais, e deixa disparar tarefa.",
        "Exija papel de operador no painel (`IDashboardAuthorizationFilter` que confere o usuário) ou publique só na rede de "
        "gestão.", "Attack_Surface_Analysis", "autorizacao-padrao"),
    "sem-limite-de-tentativas": Regra(
        "Login, código ou e-mail sem limite de tentativas", "media", "CWE-307", "A07:2025 · API4:2023 · API6:2023",
        "Lista de senhas vazadas testada à vontade; código de 6 dígitos quebrado em minutos; e-mail ou SMS disparado às suas "
        "custas.",
        "`AddRateLimiter` com 429 por IP e por conta nesses endpoints, bloqueio progressivo e MFA.",
        "Credential_Stuffing_Prevention", "limite-de-taxa"),
    "identidade-por-cabecalho": Regra(
        "Identidade lida de cabeçalho da requisição", "alta", "CWE-290", "A07:2025 · API2:2023",
        "Quem alcança o serviço direto (outro contêiner, rede invadida, rota esquecida no gateway) manda `X-User-Id: 1` e vira "
        "esse usuário.",
        "Identidade só de token assinado, validado no próprio serviço (`User.FindFirst`). Se o gateway injeta o cabeçalho, ele "
        "apaga o que vier de fora e o serviço exige mTLS ou token do gateway.", "Microservices_Security", "autorizacao-padrao"),
    "resposta-com-dado-sensivel": Regra(
        "Resposta leva campo sensível da entidade", "alta", "CWE-213", "A01:2025 · API3:2023",
        "A tela mostra o nome, mas o JSON traz `SenhaHash`, `Token` ou `Salt`: basta abrir o console do navegador.",
        "Projete para um DTO de resposta só com o que a tela usa (`Select(x => new …)`); `[JsonIgnore]` é a segunda barreira.",
        "REST_Security", "consultas"),
    "segredo-na-url": Regra(
        "Senha ou chave na URL", "media", "CWE-598", "A06:2025",
        "A URL fica no log do balanceador, do CloudFront e do proxy, no histórico do navegador e no `Referer`.",
        "Credencial vai no corpo de um POST ou no cabeçalho `Authorization`, nunca na rota nem na query.",
        "REST_Security"),
    "email-de-entrada": Regra(
        "E-mail com destinatário e texto escolhidos por quem chama", "media", "CWE-441", "A01:2025 · API6:2023",
        "O invasor manda golpe pelo seu servidor: o e-mail sai assinado (SPF e DKIM) pela empresa, com o link que ele quiser.",
        "O destinatário vem do cadastro (pelo id), o texto de template fechado no servidor com valor escapado; login, limite de "
        "taxa e auditoria no envio.", "Attack_Surface_Analysis", "template-seguro"),
    # ------------------------------------------------------------ autenticação e sessão (A07)
    "jwt-frouxo": Regra(
        "Token aceito sem conferir tudo", "alta", "CWE-347", "A04:2025 · API2:2023",
        "Sem conferir a assinatura, o invasor fabrica o token com o papel que quiser; sem emissor, público ou validade, usa o "
        "token de outro sistema ou um vencido.",
        "Chave do provedor (`Authority`/JWKS) e, em `TokenValidationParameters`, `RequireSignedTokens`, `ValidateIssuer`, "
        "`ValidateAudience` e `ValidateLifetime` verdadeiros (é o padrão: basta não desligar), com `ValidAlgorithms` fixo.",
        "JSON_Web_Token", "autorizacao-padrao"),
    "sessao-longa": Regra(
        "Sessão ou token que vale tempo demais", "media", "CWE-1463", "A07:2025",
        "Um token roubado serve até vencer: com 30 dias ou sem validade, o invasor volta depois do incidente fechado.",
        "Token de acesso de 5 a 60 minutos com renovação que gira e pode ser revogada; sessão com limite por inatividade (15 a 30 "
        "minutos, menos em operação de valor) e absoluto (4 a 8 horas, até 24 com MFA); trocar a senha encerra as outras.",
        "Session_Management", "sessao-no-navegador"),
    "cookie-fragil": Regra(
        "Cookie de sessão sem proteção", "media", "CWE-1004", "A02:2025",
        "Sem `HttpOnly`, um XSS lê a sessão; sem `Secure`, ela passa em http; com `SameSite=None`, outro site a usa.",
        "`HttpOnly = true`, `SecurePolicy = Always`, `SameSite = Lax` ou `Strict`, prefixo `__Host-`.",
        "Session_Management", "sessao-no-navegador"),
    "senha-fraca": Regra(
        "Regra de senha ou bloqueio fraca", "media", "CWE-521", "A07:2025",
        "Senha curta e tentativa sem bloqueio caem em ataque automático.",
        "Mínimo de 8 caracteres com MFA e 15 sem MFA, conferência contra senhas vazadas, `lockoutOnFailure: true`; sem "
        "exigir composição (o OWASP e o NIST pedem para não exigir).", "Authentication"),
    "token-no-navegador": Regra(
        "Token guardado no localStorage", "media", "CWE-922", "A01:2025",
        "Qualquer script da página, inclusive o de um pacote npm invadido, lê o token e o usa de outra máquina.",
        "Sessão em cookie `HttpOnly` por um BFF, ou token só em memória com renovação curta.", "HTML5_Security", "sessao-no-navegador"),
    "mensagem-sem-origem": Regra(
        "postMessage sem conferir a origem", "media", "CWE-346", "A07:2025",
        "Um site que abre a sua página manda mensagem que o código obedece, ou recebe o que ele envia para `*`.",
        "Compare `event.origin` com lista fechada antes de usar `event.data`; informe o destino exato no `postMessage`.",
        "HTML5_Security"),
    # ------------------------------------------------------------ criptografia e segredo (A04)
    "segredo-no-codigo": Regra(
        "Credencial gravada no repositório", "critica", "CWE-798", "A07:2025",
        "Quem copia o repositório (ou já copiou na invasão) entra no banco, na AWS ou assina token como o sistema.",
        "Revogue e troque a credencial agora: apagar do código não adianta, ela fica no histórico. Depois, AWS Secrets Manager "
        "ou Parameter Store com papel IAM; em desenvolvimento, `dotnet user-secrets`.", "Secrets_Management", "segredos"),
    "cripto-fraca": Regra(
        "Algoritmo de criptografia quebrado ou mal usado", "media", "CWE-327", "A04:2025",
        "MD5 e SHA-1 têm colisão pronta; DES, RC2 e ECB revelam o conteúdo; IV fixo permite comparar mensagens.",
        "SHA-256 ou mais; AES-GCM com nonce novo por mensagem e chave do KMS; RSA de 2048 bits ou mais.",
        "Cryptographic_Storage", "criptografia"),
    "senha-com-hash-rapido": Regra(
        "Senha guardada com hash rápido", "alta", "CWE-916", "A04:2025",
        "Vazou a tabela, uma placa de vídeo testa bilhões de senhas por segundo contra MD5, SHA-1 ou SHA-256.",
        "`PasswordHasher<T>` do ASP.NET Core Identity, com 220 mil iterações (o padrão do .NET é 100 mil), Argon2id (19 MiB, "
        "2 iterações) ou PBKDF2-SHA256 com 600 mil; migre no próximo login.", "Password_Storage", "criptografia"),
    "aleatorio-previsivel": Regra(
        "Token ou código gerado com Random", "alta", "CWE-338", "A04:2025",
        "`Random` é previsível: com alguns valores observados, o invasor calcula o próximo código de recuperação de senha.",
        "`RandomNumberGenerator.GetHexString`/`GetInt32` no .NET; `crypto.randomUUID`/`getRandomValues` no navegador.",
        "Cryptographic_Storage", "criptografia"),
    "tls-sem-validacao": Regra(
        "Certificado do servidor não é conferido", "alta", "CWE-295", "A07:2025",
        "Quem estiver no caminho da rede se passa pelo serviço e lê token, senha e dados.",
        "Remova o retorno que aceita tudo. Certificado interno: instale a autoridade raiz na imagem e deixe a validação "
        "ligada.", "Transport_Layer_Security", "http-de-saida"),
    "tls-antigo": Regra(
        "TLS antigo habilitado", "media", "CWE-326", "A04:2025",
        "SSL 3, TLS 1.0 e 1.1 têm ataques conhecidos de leitura da conexão.",
        "Não fixe versão (o sistema escolhe a mais nova) ou use TLS 1.2 e 1.3.", "Transport_Layer_Security"),
    "trafego-sem-cifra": Regra(
        "Tráfego sem cifra", "media", "CWE-319", "A04:2025",
        "Numa rede já invadida, `http://` ou banco sem TLS entrega credencial e dados a quem escuta.",
        "`https://` também entre serviços e `Encrypt=True` com o certificado conferido na conexão com o banco.",
        "Transport_Layer_Security"),
    "comparacao-de-segredo": Regra(
        "Segredo comparado com ==", "baixa", "CWE-208", "A04:2025",
        "O tempo de resposta revela quantos caracteres da assinatura ou da chave acertaram.",
        "`CryptographicOperations.FixedTimeEquals` sobre os bytes.", "Cryptographic_Storage", "webhook-assinado"),
    "chave-sem-protecao": Regra(
        "Chave do Data Protection gravada sem cifra", "media", "CWE-522", "A06:2025",
        "Quem lê o disco, o Redis ou o bucket decifra cookies e tokens e fabrica sessão de qualquer usuário.",
        "Junto do `PersistKeysTo…`, `ProtectKeysWithCertificate`; na AWS, `PersistKeysToAWSSystemsManager` (pacote "
        "`Amazon.AspNetCore.DataProtection.SSM`) já guarda cifrado pelo KMS.", "DotNet_Security", "segredos"),
    # ------------------------------------------------------------ integridade (A08)
    "desserializacao-insegura": Regra(
        "Desserialização que cria qualquer tipo", "alta", "CWE-502", "A08:2025",
        "O conteúdo escolhe a classe que o servidor instancia: há ferramenta pronta (ysoserial.net) que transforma isso em "
        "comando no servidor.",
        "System.Text.Json com tipo fechado e `[JsonDerivedType]` para polimorfismo; no Newtonsoft, `TypeNameHandling.None`; "
        "BinaryFormatter e NetDataContractSerializer, nunca.", "Deserialization", "desserializacao-segura"),
    "script-externo-sem-integridade": Regra(
        "Script de terceiro sem conferência (W3C SRI)", "media", "CWE-353", "A08:2025",
        "Se o CDN for invadido, o script trocado roda na sua página com a sessão de todos os usuários.",
        "Sirva a biblioteca do próprio domínio ou use `integrity=\"sha384-…\" crossorigin=\"anonymous\"` com versão fixa, e CSP "
        "que só libera essa origem.", "Third_Party_Javascript_Management", "cabecalhos-de-seguranca"),
    # ------------------------------------------------------------ configuração (A02)
    "erro-exposto": Regra(
        "Detalhe do erro devolvido ao cliente", "media", "CWE-209", "A10:2025",
        "Mensagem e pilha entregam nome de tabela, caminho, versão e consulta: é o mapa do próximo ataque.",
        "Tratador global devolve `ProblemDetails` com código e `traceId`; o detalhe vai para o log.", "Error_Handling",
        "tratador-de-excecao"),
    "documentacao-exposta": Regra(
        "Swagger publicado em produção", "media", "CWE-200", "A01:2025 · API9:2023",
        "Entrega a lista completa de rotas e campos, inclusive os esquecidos e sem login.",
        "Publique o OpenAPI só em desenvolvimento, ou atrás de autenticação.", "REST_Security", "autorizacao-padrao"),
    "xml-com-entidade-externa": Regra(
        "XML que aceita entidade externa (XXE)", "alta", "CWE-611", "A02:2025",
        "`<!ENTITY x SYSTEM \"file:///…\">` lê arquivo do servidor, chama serviço interno ou consome a memória.",
        "`DtdProcessing.Prohibit` e `XmlResolver = null` (o padrão do .NET atual); não reative.",
        "XML_External_Entity_Prevention", "desserializacao-segura"),
    "cabecalhos-de-seguranca": Regra(
        "Página sem os cabeçalhos de defesa do navegador (W3C)", "media", "CWE-693", "A06:2025",
        "Sem CSP, um XSS pequeno vira roubo de sessão; sem HSTS, a primeira visita pode ser rebaixada para http; sem "
        "`frame-ancestors`, a página é embutida em site falso.",
        "CSP com nonce e `frame-ancestors`, HSTS, `X-Content-Type-Options: nosniff`, `Referrer-Policy` e `Permissions-Policy`, "
        "num lugar só (middleware, nginx ou CloudFront).", "HTTP_Headers", "cabecalhos-de-seguranca"),
    "proxy-confiado": Regra(
        "Cabeçalho do proxy aceito de qualquer um", "media", "CWE-348", "A02:2025",
        "O invasor manda `X-Forwarded-For` e escolhe o próprio IP: fura limite de taxa, lista de IP e auditoria.",
        "Em `ForwardedHeadersOptions`, declare as redes do balanceador (`KnownIPNetworks`/`KnownProxies`) em vez de limpar a "
        "lista.", "HTTP_Headers", "pipeline"),
    "limite-desligado": Regra(
        "Limite de tamanho da requisição desligado", "media", "CWE-770", "A06:2025 · API4:2023",
        "Um corpo de gigabytes esgota memória e disco: uma máquina derruba a API.",
        "Limite por endpoint (`[RequestSizeLimit]`, `MultipartBodyLengthLimit`) no tamanho real do negócio.",
        "Denial_of_Service", "arquivo-seguro"),
    "configuracao-exposta": Regra(
        "Endpoint que devolve configuração ou variável de ambiente", "critica", "CWE-497", "A01:2025",
        "Uma chamada entrega senha do banco, chave que assina o JWT e credencial da AWS.",
        "Apague o endpoint e troque as credenciais que ele mostrava; diagnóstico fica em log interno, sem valor de segredo.",
        "Secrets_Management", "segredos"),
    "pasta-publicada": Regra(
        "Pasta do servidor publicada", "media", "CWE-552", "A01:2025",
        "Listagem de diretório ou a raiz da aplicação servida como estático entrega appsettings, backup, log e código.",
        "Sirva só `wwwroot` (ou a pasta do build); sem `UseDirectoryBrowser`, `autoindex` nem `ServeUnknownFileTypes`.",
        "Attack_Surface_Analysis"),
    "configuracao-de-depuracao": Regra(
        "Depuração ligada na configuração", "media", "CWE-489", "A02:2025",
        "`debug`, `customErrors=Off`, `trace` ou `DetailedErrors` mostram código, variáveis e pilha a quem provocar um erro.",
        "Desligado fora de desenvolvimento, com transformação de configuração conferida no pipeline.", "Error_Handling"),
    "contencao-do-iis-desligada": Regra(
        "Proteção do ASP.NET clássico desligada", "alta", "CWE-693", "A06:2025",
        "ViewState sem MAC ou machineKey conhecida vira execução de código; `validateRequest=false` abre XSS.",
        "Ligue `enableViewStateMac` e `validateRequest`, gere machineKey no servidor e troque a que está no repositório.",
        "DotNet_Security"),
    "banco-com-superusuario": Regra(
        "Aplicação entra no banco como administrador", "media", "CWE-250", "A02:2025",
        "Uma injeção de SQL deixa de ler uma tabela e passa a ler tudo, criar usuário e, no SQL Server, rodar comando no servidor.",
        "Um usuário por aplicação, só com as tabelas e operações dela; migração usa outro usuário, no pipeline.",
        "Database_Security", "segredos"),
    "container-fragil": Regra(
        "Contêiner com mais poder do que precisa", "media", "CWE-250", "A02:2025",
        "Rodando como root ou privilegiado, uma falha na aplicação vira controle da máquina e dos outros contêineres.",
        "Imagem com versão fixa, `USER app`, sistema de arquivos só leitura, sem `privileged` nem `docker.sock`.",
        "Docker_Security"),
    "nuvem-aberta": Regra(
        "Recurso da nuvem aberto ou com poder demais", "alta", "CWE-284", "A01:2025",
        "Porta, bucket, banco ou função aberta ao mundo é achada por varredura em minutos; papel com `*` transforma qualquer "
        "falha na conta inteira.",
        "Origem fechada no security group, bucket com bloqueio público, banco em sub-rede privada, IMDSv2 obrigatório, papel "
        "IAM com ação e recurso exatos.", "Infrastructure_as_Code_Security"),
    # ------------------------------------------------------------ cadeia de suprimentos (A03)
    "pacote-vulneravel": Regra(
        "Pacote com falha conhecida", "alta", "CWE-1395", "A03:2025",
        "A falha é pública e há varredura automática procurando exatamente essa versão.",
        "Suba para a versão corrigida; transitivo sobe com `CentralPackageTransitivePinningEnabled` ou `overrides`.",
        "Vulnerable_Dependency_Management"),
    "pacote-malicioso": Regra(
        "Pacote malicioso", "critica", "CWE-506", "A03:2025 · A08:2025",
        "O pacote rouba credencial ou abre porta na máquina que instala: a do desenvolvedor e a do pipeline.",
        "Remova, trate toda máquina que instalou como comprometida e troque as credenciais que ela tinha.",
        "Software_Supply_Chain_Security"),
    "pacote-suspeito": Regra(
        "Pacote novo sem lastro", "alta", "CWE-1357", "A03:2025 · A08:2025",
        "O assistente de IA escreve nome de pacote que parece certo e não existe, e há quem registre esses nomes à espera. Já o pacote "
        "conhecido, quando invadido, costuma ficar algumas horas no ar com a versão ruim.",
        "Ache o nome na documentação do projeto e prefira versão com mais de três dias. O prazo mínimo também fica no gerenciador: "
        "`min-release-age` no .npmrc (npm 11.10 em diante; o anterior ignora calado) e `minPublishAgeHours` na fonte do nuget.config (SDK 11).",
        "Software_Supply_Chain_Security", "pacotes"),
    "plataforma-sem-suporte": Regra(
        "Plataforma fora de suporte", "alta", "CWE-1104", "A03:2025",
        "Falha nova não recebe correção: a janela de ataque só cresce.",
        "Migre para versão com suporte (.NET 10 LTS, Node LTS atual) no TFM, no `global.json` e na imagem base.",
        "Legacy_Application_Management"),
    "servidor-com-falha-explorada": Regra(
        "Servidor precisa da correção de uma falha já explorada", "critica", "CWE-1395", "A03:2025",
        "A falha está na plataforma que roda o código, não nele: pacote em dia e revisão limpa não a fecham, e já há ataque usando.",
        ".NET Framework: instale em todo servidor com IIS a atualização cumulativa mais recente (ela traz as anteriores) e "
        "reinicie. Nas versões atuais do Windows ela é separada da atualização do sistema: confira o KB da sua versão na página do "
        "mês (learn.microsoft.com/dotnet/framework/release-notes) e, no servidor, em `Get-HotFix`. Em contêiner Windows, "
        "reconstrua com a imagem do mês. .NET moderno: reconstrua e publique as imagens com o runtime do mês (o que já está no ar "
        "não se atualiza sozinho), instale o Hosting Bundle novo no servidor com IIS e republique o que vai com o runtime junto. "
        "Conferido, registre: `--descartar <chave> --motivo \"KB… em todos os servidores\"`.",
        "Vulnerable_Dependency_Management"),
    "origem-de-pacote-insegura": Regra(
        "Origem de pacote insegura", "media", "CWE-427", "A03:2025 · A08:2025",
        "Com fonte pública e privada misturadas, o invasor publica no nuget.org um pacote com o nome do interno e versão maior, "
        "e o build instala o dele.",
        "`<clear />` e `packageSourceMapping` no nuget.config, escopo com registro próprio no `.npmrc`, sempre https e com TLS conferido.",
        "Software_Supply_Chain_Security", "pacotes"),
    "sem-arquivo-de-trava": Regra(
        "Dependências sem arquivo de trava", "baixa", "CWE-1357", "A03:2025",
        "Cada build pode baixar versão diferente, inclusive a publicada por um invasor há uma hora.",
        "Versione `package-lock.json` e use `npm ci`; no .NET, `RestorePackagesWithLockFile` com `--locked-mode`.",
        "NPM_Security", "pacotes"),
    "pipeline-injetavel": Regra(
        "Pipeline que executa texto de fora", "alta", "CWE-94", "A03:2025 · A05:2025",
        "Título de issue, nome de branch ou código de um fork roda no pipeline e leva os segredos e a permissão de deploy.",
        "Passe o valor por `env:` e use entre aspas; `pull_request` no lugar de `pull_request_target`; `permissions` mínimas.",
        "GitHub_Actions_Security"),
    "acao-sem-versao-fixa": Regra(
        "Ação do pipeline sem versão fixa", "baixa", "CWE-829", "A03:2025 · A08:2025",
        "Quem invade o repositório da ação move a tag e roda no seu pipeline (foi o caso do tj-actions).",
        "Fixe pelo SHA do commit, com a versão em comentário, e deixe o Dependabot atualizar.", "GitHub_Actions_Security"),
    "agente-exposto": Regra(
        "Arquivo do repositório que manda no agente de IA ou no editor", "media", "CWE-829", "A08:2025",
        "Quem consegue um commit (ou um fork que alguém abre) escolhe o comando que roda na máquina do desenvolvedor, com os tokens "
        "dela: gancho do agente, servidor MCP baixado na hora, tarefa que dispara ao abrir a pasta.",
        "Trate esses arquivos como código: revisão obrigatória (CODEOWNERS), versão fixa em todo servidor MCP, sem modo que pula "
        "permissão e sem aprovação automática total. Endereço da API do modelo só o oficial ou o da empresa.",
        "Software_Supply_Chain_Security"),
    "texto-invisivel": Regra(
        "Caractere invisível no arquivo", "alta", "CWE-506", "A08:2025",
        "O que a pessoa revisa não é o que a máquina lê: marca de direção troca a ordem do código na tela (Trojan Source) e letra "
        "invisível leva ordem escondida ao agente de IA.",
        "Apague os caracteres, descubra quem os pôs e trate o commit como suspeito. No editor, ligue a exibição de Unicode "
        "invisível.", "Software_Supply_Chain_Security"),
    # ------------------------------------------------------------ registro (A09)
    "dado-sensivel-no-log": Regra(
        "Senha, token ou documento no log", "media", "CWE-532", "A09:2025",
        "Quem lê o CloudWatch ou o Kibana lê a credencial; log costuma ter mais leitores do que o banco.",
        "Tire o valor do log ou registre só o final mascarado; com LoggerMessage, `[LogProperties]` com redação.", "Logging"),
    "log-forjado": Regra(
        "Texto da requisição escrito cru no log", "baixa", "CWE-117", "A09:2025",
        "Uma quebra de linha no nome do usuário cria uma linha falsa no log (o CloudWatch a guarda como outro evento), e um código de "
        "cor esconde o que veio antes: a investigação segue a pista errada.",
        "Saída em JSON (`AddJsonConsole`, `CompactJsonFormatter`): ela escapa a quebra e o código de cor. Passar o valor como "
        "parâmetro do template é o certo para buscar, mas em saída de texto não resolve sozinho.", "Logging", "observabilidade"),
}

# Detectores que rodam o código do invasor ou lhe dão os dados: alcançados sem login, são críticos.
EXECUTAM = {"template-de-entrada", "codigo-dinamico", "comando-do-sistema", "sql-concatenado", "desserializacao-insegura"}
ALCANCAM = {"nosql-concatenado", "ldap-xpath-concatenado", "caminho-de-entrada", "requisicao-para-url-de-entrada",
            "html-para-documento", "xml-com-entidade-externa", "upload-sem-controle"}


@dataclass
class Achado:
    regra: str
    arquivo: str
    linha: int
    trecho: str
    detalhe: str = ""
    certeza: str = PROVADO
    gravidade: str = ""
    origem: int = -1
    portas: list[str] = field(default_factory=list)  # endpoints que chegam aqui
    chave: str = ""
    parametros: tuple[str, ...] = ()                 # parâmetros do método que levam o valor até o trecho
    funcao: str = ""                                 # função do Node que contém o trecho: liga o achado à rota que a usa
    caminho: list[str] = field(default_factory=list)  # da porta até o trecho, para o relatório
    marca: str = ""                                  # segredo: igual em dois repositórios quando a credencial é a mesma

    def __post_init__(self):
        self.gravidade = self.gravidade or REGRAS[self.regra].gravidade
        self.trecho = redigir(re.sub(r"\s+", " ", self.trecho).strip())[:180]
        self.detalhe = redigir(self.detalhe)


def ordem(achado: Achado) -> tuple:
    return (GRAVIDADES.index(achado.gravidade), achado.certeza != PROVADO, achado.regra, achado.arquivo, achado.linha)


def pior(*gravidades: str) -> str:
    return min((g for g in gravidades if g), key=GRAVIDADES.index)


def por_extenso(minutos: float) -> str:
    return f"{minutos / 1440:.0f} dias" if minutos >= 2880 else f"{minutos / 60:.0f} horas" if minutos >= 60 else f"{minutos:.0f} minutos"


def prazo_longo(sujeito: str, minutos: float) -> tuple[str, str, str]:
    """(frase, certeza, gravidade) de um prazo já acima do teto: com 30 dias ou mais não há o que confirmar."""
    longo = minutos >= 43_200
    return f"{sujeito} vale {por_extenso(minutos)}.", PROVADO if longo else CANDIDATO, "alta" if longo and "token" in sujeito else "media"


def rebaixar(gravidade: str, passos: int = 1) -> str:
    return GRAVIDADES[min(GRAVIDADES.index(gravidade) + passos, len(GRAVIDADES) - 1)]


def dar_chaves(achados: list[Achado]) -> list[Achado]:
    """Identidade que sobrevive a linha que mudou de lugar: regra + arquivo + trecho (e a ordem, quando repete)."""
    vistos: dict[str, int] = {}
    for a in achados:
        base = f"{a.regra}|{a.arquivo}|{re.sub(r'[^A-Za-z0-9_]+', '', a.trecho)}"
        vistos[base] = vistos.get(base, 0) + 1
        a.chave = hashlib.sha256(f"{base}|{vistos[base]}".encode()).hexdigest()[:10]
    return achados


# ---------------------------------------------------------------- segredo nunca aparece no relatório
RE_VALOR_SECRETO = re.compile(
    r"(?i)((?:password|passwd|pwd|senha|secret|segredo|token|api[_-]?key|access[_-]?key|account[_-]?key|chave|"
    r"signing[_-]?key|credential|authorization)[\"']?\s*(?::|=>?)\s*(?:\w+\s*=\s*)?@?\$?[\"'`]?(?:(?:Bearer|Basic)\s+)?)([^\s\"'`;,&<>)}]{4,})")
RE_VALOR_ENTRE_ASPAS = re.compile(
    r"(?i)((?:password|passwd|pwd|senha|secret|segredo|token|api[_-]?key|access[_-]?key|account[_-]?key|chave|signing[_-]?key|credential|authorization)\w*"
    r"[\"']?\s*(?::|=>?|,)\s*@?\$?)([\"'])([^\"'\r\n]{4,})\2")
RE_CREDENCIAL_NA_URL = re.compile(r"(://[^\s/:@\"']+:)([^\s/@\"']+)(@)")
RE_TOKENS = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}|\bglpat-[\w-]{15,}|"
                       r"\bxox[abprs]-[\w-]{10,}|\bAIza[\w-]{30,}|\b[sr]k_live_\w{10,}|\bSG\.[\w-]{10,}\.[\w-]{10,}|"
                       r"\beyJ[\w-]{10,}\.[\w-]{10,}\.?[\w-]*|\bnpm_\w{30,}|\boy2[a-z0-9]{40,}|\bsk-(?:ant|proj|svcacct|admin)-[\w-]{10,}|"
                       r"\bgl(?:dt|rt|oas|ptt|cbt|imt|agent|soat|ffct|ft)-[\w-]{15,}|\bGR1348941\w{10,}|\bxapp-[\w-]{20,}|"
                       r"\b(?:whsec_|pypi-AgEI|rubygems_|dckr_[po]at_|GOCSPX-|hf_|pplx-|pul-|do[opr]_v1_|HRKU-|pscale_\w+_|glsa_|glc_|sntry[su]_|sq[upa]_|PMAK-|"
                       r"shp(?:at|ca|pa|ss)_|sq0(?:atp|csp)-|xkeysib-|lin_api_|ntn_|hv[sb]\.)[\w.+/=-]{16,}")


# Sorteado a cada execução e herdado pelos processos da varredura: a marca compara credenciais, não revela.
_SAL = os.environ.setdefault("HARNESS_SAL", os.urandom(16).hex()).encode()


def marcar(valor: str) -> str:
    return hmac.new(_SAL, valor.strip().encode("utf-8", "replace"), "sha256").hexdigest()[:12]


def mascarar(valor: str) -> str:
    """Primeiros caracteres e o tamanho: dá para reconhecer a credencial, não para usá-la."""
    return f"{valor[:4] if len(valor) >= 12 else valor[:1]}…({len(valor)} caracteres)"


def _parece_codigo(valor: str) -> bool:
    return bool(re.match(r"^(?:true|false|null|none|undefined|string|var|new|await|this|process\.env|os\.environ)\b|"
                         r"^[A-Za-z_]\w*(?:\.\w+)+[(\[]?|^[A-Za-z_]\w*\(|^\$?\{|^%|^arn:|^\*+$", valor))


def redigir(texto: str) -> str:
    texto = RE_TOKENS.sub(lambda m: mascarar(m.group(0)), texto)
    texto = RE_CREDENCIAL_NA_URL.sub(lambda m: m.group(1) + mascarar(m.group(2)) + m.group(3), texto)
    texto = RE_VALOR_ENTRE_ASPAS.sub(lambda m: m.group(0) if "…(" in m.group(3) or _parece_codigo(m.group(3)) else
                                     f"{m.group(1)}{m.group(2)}{mascarar(m.group(3))}{m.group(2)}", texto)
    return RE_VALOR_SECRETO.sub(lambda m: m.group(0) if "…(" in m.group(2) or _parece_codigo(m.group(2))
                                else m.group(1) + mascarar(m.group(2)), texto)


RE_CAMINHO_DE_TESTE = re.compile(r"(^|/)(?:tests?|__tests__|specs?|e2e|testes?|fixtures?|mocks?|samples?|exemplos?|"
                                 r"benchmarks?)/|(^|/)[^/]*\.(?:[\w]*Tests?|[\w]*Testes?|Specs?|Benchmarks?)(?:\.[\w]+)?/|"
                                 r"(?-i:Tests?|Testes?|Specs?)\.cs$|\.(?:spec|test)\.[jt]sx?$|(^|/)test_[^/]+\.py$", re.I)


def de_teste(caminho: str) -> bool:
    return bool(RE_CAMINHO_DE_TESTE.search(caminho))
