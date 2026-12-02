# EnergIA Document Review Hub — Python + PostgreSQL

Plataforma local para cadastrar contratos, laudos técnicos, ordens de serviço, pareceres regulatórios e solicitações de clientes do setor elétrico. **A pessoa decide: nenhum documento é aprovado automaticamente.**

Python 3.11+, verificado com Python 3.13. PostgreSQL persiste os dados, Alembic controla a evolução do schema e Docker Compose executa a API e o banco localmente. Não existe integração com a Energisa, Cemig ou ANEEL; os nomes nos exemplos são ilustrativos.

## Documentação complementar

- [Tutorial didático da Fase 1 - MVP local](data/tutorials/01-tutorial-mvp-local.html): visão geral da arquitetura e das tecnologias, com exemplos para iniciantes.
- [Tutorial didático da Fase 2 - PostgreSQL, Alembic e Docker](data/tutorials/02-tutorial-postgresql-alembic-docker.html): explica a persistência corporativa e as formas de executar a API.
- [Tutorial didático da Fase 3 - Segurança e Governança](data/tutorials/03-tutorial-seguranca-governanca.html): explica login, JWT, refresh, perfis, auditoria e provisionamento de usuários.
- [Tutorial didático da Fase 4 - Workflow Corporativo](data/tutorials/04-tutorial-workflow-corporativo.html): explica a máquina de estados, transições válidas, revisão humana e auditoria.
- [Contexto do projeto](CONTEXT.md): responsabilidades dos componentes, invariantes e orientações para futuras mudanças.

## Execução rápida

O modo recomendado sobe a API e o PostgreSQL juntos. Na raiz do projeto:

```bash
cp .env.example .env
# Gere uma chave com `openssl rand -hex 32` e substitua JWT_SECRET_KEY no .env.
# Troque change-me-local por uma senha local própria também nas URLs do banco.
docker compose up --build -d
docker compose ps
docker compose exec api python -m app.cli create-user --username admin --role admin
```

O Compose aguarda o PostgreSQL ficar saudável, executa `alembic upgrade head` dentro do container da API e inicia o Uvicorn. **Não é necessário iniciar outro `uvicorn` no host** nesse modo. Abra **http://127.0.0.1:8000/docs** para operar pelo Swagger, ou `/redoc` para ler a documentação. `GET /health` verifica se o processo responde. Para acompanhar a inicialização: `docker compose logs -f api`.

O PostgreSQL persiste no volume `postgres_data` e os uploads no volume `uploaded_documents`. O limite padrão de upload é **10 MiB (10.485.760 bytes)**. Para parar os serviços sem apagar os dados, use `docker compose down` (não use `-v` se quiser preservar os volumes). `.env.example` é apenas um modelo; `.env` contém a configuração local e é ignorado pelo Git. Use senhas URL-safe ou codifique caracteres especiais nas URLs. Nunca use credenciais locais em uma implantação compartilhada.

O comando `create-user` solicita a senha duas vezes sem exibi-la e grava somente o hash Argon2. Crie o primeiro usuário com o perfil `admin`; os perfis aceitos são `admin`, `supervisor` e `analyst`. O provisionamento é feito pela CLI e não há cadastro público.

### Executar Uvicorn no host (opcional)

Use este modo para desenvolver/recarregar o código Python no host, mantendo o PostgreSQL no Docker. Não suba também o serviço `api` do Compose, pois ele já ocupa a porta 8000:

```bash
cp .env.example .env
# Troque change-me-local no POSTGRES_PASSWORD e nas URLs antes de iniciar.
docker compose up -d postgres
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m app.cli create-user --username admin --role admin
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

O `.env` fornece `DATABASE_URL` com host `localhost` e `JWT_SECRET_KEY` para a aplicação no host. Antes de iniciar o Uvicorn, aplique as migrações manualmente com Alembic e crie o primeiro usuário: o comando automático `alembic upgrade head` está no entrypoint do container da API, não no lifespan do FastAPI. No PowerShell, ative o ambiente com `.venv\Scripts\Activate.ps1`; os demais comandos Python são os mesmos.

## Fluxo de ponta a ponta pelo Swagger

1. Use **Authorize** no Swagger com usuário e senha provisionados pela CLI.
2. Em `POST /documents/upload`, informe título, tipo e PDF. O documento nasce com `status=pending_review` e `workflow_state=NEW`.
3. Avance o workflow uma etapa por vez pelo endpoint `POST /documents/{document_id}/workflow/transitions`, enviando o próximo estado:

```json
{"target_state": "PROCESSING"}
```

Faça três chamadas sequenciais: primeiro `PROCESSING`, depois `ANALYZED` e, por fim, `PENDING_REVIEW`. O `status` continua `pending_review` nessas etapas; `workflow_state` representa o andamento do processo. O estado pode ser consultado em `GET /documents/{document_id}` ou filtrado em `GET /documents?workflow_state=...`.
4. Em `GET /documents/{document_id}/file`, consulte o arquivo enviado e confira o conteúdo manualmente.
5. Quando o estado chegar a `PENDING_REVIEW`, um Admin ou Supervisor registra a decisão em `POST /documents/{document_id}/review`:

```json
{
  "approved": true,
  "comments": "Conferência manual concluída."
}
```

6. Consulte `GET /documents/{document_id}` e `GET /documents/{document_id}/reviews`: `status` e `workflow_state` passam para `approved` e `APPROVED`, com identidade autenticada do revisor e comentários.
7. Opcionalmente, Admin ou Supervisor pode enviar `{"target_state":"ARCHIVED"}` para `POST /documents/{document_id}/workflow/transitions`. O workflow fica `ARCHIVED`; o status de revisão permanece `approved`.
8. Pare e inicie o processo novamente: documento, arquivo e histórico permanecem.

Para rejeitar, envie `"approved": false` na etapa 5: status `rejected` e workflow `REJECTED`. `APPROVED` e `REJECTED` não podem ser definidos pelo endpoint genérico de transição; exigem uma decisão humana explícita. `REJECTED` e `ARCHIVED` são estados terminais. Uma revisão repetida retorna **409**, sem sobrescrever o histórico.

### Cadastro sem arquivo

`POST /documents` aceita metadados, sem upload:

```json
{"title": "Contrato de fornecimento 2027", "document_type": "contract"}
```

Tipos: `contract`, `technical_report`, `service_order`, `regulatory_opinion`, `customer_request`.

### Endpoints

| Método | Caminho | Resultado |
|---|---|---|
| GET | `/health` | Saúde do processo |
| POST | `/login` | OAuth2 Password Flow; retorna access e refresh tokens |
| POST | `/refresh` | Rotaciona o refresh token de uso único |
| GET | `/audit-logs` | Consulta paginada; Admin e Supervisor |
| POST | `/documents` | Cadastro de metadados; 201 |
| POST | `/documents/upload` | Upload multipart de PDF; 201 |
| GET | `/documents` | Lista, filtros `status`/`workflow_state`, `offset` e `limit` (1–100) |
| GET | `/documents/{id}` | Consulta individual |
| GET | `/documents/{id}/file` | Download do PDF |
| POST | `/documents/{id}/workflow/transitions` | Avança uma transição válida do workflow |
| POST | `/documents/{id}/review` | Aprovação/rejeição explícita |
| GET | `/documents/{id}/reviews` | Histórico da decisão |

## Como funciona a autenticação

1. **Provisionar a conta:** não há cadastro público. Crie o primeiro Admin pela CLI após subir a API; informe a senha quando o terminal solicitar. Ela não é exibida e o banco recebe apenas um hash Argon2.
2. **Fazer login:** `POST /login` recebe `username` e `password` como formulário `application/x-www-form-urlencoded` (OAuth2 Password Flow). No Swagger, use **Authorize** e informe as credenciais provisionadas. A resposta contém `access_token`, `refresh_token` e `token_type`.
3. **Acessar a API:** envie `Authorization: Bearer <access_token>`. O Swagger gerencia esse header depois do Authorize. Todas as rotas de documentos exigem autenticação; `/health` e `/login` são públicos. `/refresh` não exige access token, mas exige um refresh token válido.
4. **Renovar a sessão:** o access token expira em 15 minutos. Envie o refresh token atual em `POST /refresh` como JSON (`{"refresh_token":"..."}`). A API devolve uma nova dupla de tokens e revoga o refresh anterior, que não pode ser reutilizado. Refresh tokens expiram em 7 dias.
5. **Identidade e permissões:** o revisor é identificado pelo usuário autenticado, nunca por um campo `reviewer` enviado pelo cliente. Admin e Supervisor podem decidir revisões e arquivar documentos aprovados. Todos os perfis autenticados podem avançar as etapas `NEW` → `PROCESSING` → `ANALYZED` → `PENDING_REVIEW`; apenas Admin/Supervisor podem consultar auditoria. Analista pode cadastrar/consultar documentos, mas não aprovar, rejeitar, arquivar nem consultar auditoria. O provisionamento de contas permanece restrito à CLI.

## Workflow Corporativo

O workflow é separado do status de revisão. Um documento novo tem `status=pending_review` e `workflow_state=NEW`; a primeira condição mantém a regra HITL, enquanto a segunda representa o estágio do processo. `POST /documents/{id}/workflow/transitions` aceita apenas o próximo estado permitido: `NEW` → `PROCESSING` → `ANALYZED` → `PENDING_REVIEW`. Todos os perfis autenticados podem avançar essas etapas; não é possível pular nem retroceder.

Somente `POST /documents/{id}/review` pode levar `PENDING_REVIEW` a `APPROVED` ou `REJECTED`, gravando decisão, histórico e auditoria atomicamente. Um documento aprovado pode avançar para `ARCHIVED` por Admin ou Supervisor; rejeitado e arquivado são terminais. Transições válidas ficam registradas como `workflow_transitioned` em `audit_logs`.

`JWT_SECRET_KEY` deve ser um segredo aleatório com pelo menos 32 caracteres. Gere-o com `openssl rand -hex 32`, coloque o valor no `.env` e nunca o versione. O fluxo de senha local é adequado ao ambiente de desenvolvimento deste projeto; produção deve usar TLS, gestão de segredos e um provedor OIDC como Azure AD ou Keycloak.

O endpoint `GET /audit-logs` é restrito a Admin e Supervisor e aceita `event_type`, `offset` e `limit`. Upload/criação, autenticação, rotação de refresh, transições de workflow e decisões humanas geram eventos sem incluir senha, token ou conteúdo do documento.

Erros: **401** credencial ausente/inválida ou refresh já utilizado, **403** perfil sem permissão, **404** documento/arquivo inexistente, **409** decisão já registrada ou transição inválida/concorrente, **413** upload acima do limite, **415** extensão/assinatura inadequada, **422** dados inválidos ou arquivo vazio. Falhas inesperadas de infraestrutura retornam 500 e devem ser diagnosticadas no terminal. Não há retentativa automática.

## Testes

Os testes também usam PostgreSQL, em um banco separado (`energia_test`) criado na primeira inicialização do serviço. Com o `.env` configurado:

```bash
docker compose up -d postgres
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest
```

No Windows PowerShell, ative o ambiente com `.venv\Scripts\Activate.ps1`. As migrações são aplicadas automaticamente ao banco de teste antes da suíte; cada teste limpa os registros no banco dedicado e usa diretório temporário para uploads. Nunca configure `TEST_DATABASE_URL` para apontar ao banco de desenvolvimento.

Os testes cobrem autenticação, rotação de refresh tokens, permissões por perfil, identidade do revisor, auditoria atômica, transições válidas/inválidas e concorrentes, estados terminais, HITL, proteção contra sobrescrita, persistência ao reiniciar, upload/download, filtros, uploads inválidos e OpenAPI. `requirements.txt` fixa dependências diretas; `requirements-lock.txt` registra o ambiente completo.

## Estrutura

```text
energia-review-hub/
├── main.py
├── app/
│   ├── api/            # Rotas, autenticação e dependências por requisição
│   ├── core/           # Configuração, conexão, ciclo de vida e segurança
│   ├── domain/         # Modelos SQLAlchemy e schemas Pydantic v2
│   ├── repositories/   # Persistência de documentos, usuários e auditoria
│   └── services/       # Regras de negócio, autenticação e decisões humanas
├── migrations/        # Migrações Alembic
├── docker/            # Inicialização do banco de teste
├── tests/
├── Dockerfile
├── docker-compose.yml
├── data/
│   └── tutorials/     # Tutorial; banco e uploads locais não são versionados
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── requirements-lock.txt
├── pytest.ini
├── CRONOGRAMA.md
└── README.md
```

## Segurança e limitações

- OAuth2 Password Flow com JWT HS256; configure `JWT_SECRET_KEY` com pelo menos 32 caracteres aleatórios. Em produção, use gestão de segredos, rotação de chaves, TLS e um provedor OIDC (Azure AD/Keycloak) em vez do fluxo local de senha.
- Senhas são armazenadas com Argon2; refresh tokens têm rotação de uso único persistida no PostgreSQL. As contas são criadas pela CLI, sem cadastro público ou API de administração de usuários.
- `audit_logs` registra criação/upload, autenticação, rotação de token e decisões humanas; eventos da análise (`analysis_requested`) serão acrescentados quando a análise existir. Admin e Supervisor consultam a trilha.
- Sem IA, OCR, extração, RAG, embeddings, tool calling ou agentes. O MVP **não faz análise automática nem avaliação regulatória**; só organiza o documento e registra a decisão humana.
- A assinatura `%PDF-` é uma verificação básica, não valida a estrutura inteira do PDF nem detecta malware. A leitura segura, antivírus e proteção de arquivos virão depois.
- PostgreSQL e uploads persistidos em volumes locais; backups devem incluir **banco e volume de arquivos juntos**. Transações protegem decisão e histórico, mas banco e sistema de arquivos não compartilham uma transação distribuída: encerramento abrupto durante upload pode deixar um arquivo órfão.
- As migrações são executadas automaticamente no startup do container da API. Para executar a aplicação fora do Compose, configure `DATABASE_URL`, aplique `alembic upgrade head` e então inicie o Uvicorn.
- Sem OIDC corporativo, Prometheus, OpenTelemetry, CI/CD ou Azure Pipeline nesta entrega. Consulte o cronograma para a ordem de implementação.
