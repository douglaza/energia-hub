# Contexto do projeto

## Visão geral

EnergIA Document Review Hub é um pacote Python independente, executado localmente com FastAPI, PostgreSQL e Docker Compose. O sistema cadastra documentos, armazena PDFs e registra decisões de revisão feitas por pessoas autenticadas. Esta entrega inclui autenticação, autorização por perfil e auditoria; não é uma aplicação Lovable.

Não há processamento por IA, OCR, extração de conteúdo, análise regulatória ou implantação corporativa OIDC. O fluxo usa OAuth2 Password Flow para contas locais e deve ser integrado a um provedor OIDC e a uma gestão de segredos antes de uso em produção.

## Componentes e responsabilidades

- `main.py`: fábrica da aplicação, ciclo de vida e endpoint de saúde; valida a chave JWT e configura engine/sessões no startup. Importar o módulo não cria diretórios nem conecta ao banco.
- `app/api/routes.py`: rotas de documentos, validação HTTP e upload; todas exigem usuário autenticado. Não deve conter SQL.
- `app/api/auth_routes.py`: endpoints `/login`, `/refresh` e `/audit-logs`.
- `app/api/dependencies.py`: injeta sessão por requisição, resolve usuário pelo access token e aplica dependências de autorização por perfil.
- `app/domain/schemas.py`: schemas Pydantic v2, enums, validação e formatos de entrada/saída. `HumanReview` não aceita um nome de revisor enviado pelo cliente.
- `app/domain/models.py`: modelos ORM de `Document` (com status de revisão e estado de workflow separados), `Review`, `User`, `RefreshToken` e `AuditLog`.
- `app/core/security.py`: hash/validação de senha, normalização de username e validação de `JWT_SECRET_KEY`.
- `app/core/config.py`: configurações via `pydantic-settings` e `.env`, incluindo segredo JWT e durações dos tokens.
- `app/core/database.py`: configuração da engine PostgreSQL/psycopg e sessões SQLAlchemy.
- `app/services/`: regras de documentos, autenticação e acesso à auditoria.
- `app/repositories/`: SQL para documentos, usuários/tokens e auditoria; a gravação da decisão e seu evento de auditoria é atômica.
- `app/cli.py`: provisiona contas locais sem cadastro público; solicita a senha sem exibi-la.
- `migrations/`: histórico versionado do schema via Alembic.
- PostgreSQL: persistência em Docker Compose; `data/uploads/`: PDFs com nomes internos gerados, em volume persistente.
- `tests/`: testes pytest com banco PostgreSQL dedicado e diretórios temporários para uploads.

Fluxo de dependências:

```text
Cliente / Swagger UI
        |
        v
FastAPI (autenticação, autorização, validação Pydantic)
        |
        v
Serviços (regras de negócio)
        |
        v
Repositórios (SQLAlchemy / consultas SQL)
        |
        +----> PostgreSQL (documentos, usuários, tokens, revisões e auditoria)
        |
        +----> diretório/volume de uploads (PDFs)
```

## Autenticação e autorização

- `POST /login` recebe `username` e `password` como formulário OAuth2; senhas são armazenadas com Argon2.
- A resposta inclui um JWT de acesso (15 minutos) e um refresh token (7 dias). A chave HS256 vem de `JWT_SECRET_KEY`, deve ter ao menos 32 caracteres aleatórios e não pode ser o placeholder do `.env.example`.
- `POST /refresh` recebe o refresh token no corpo JSON. A rotação é de uso único: o token anterior é revogado e uma nova dupla é emitida; o `jti` do refresh token fica persistido no PostgreSQL.
- Endpoints de documentos exigem `Authorization: Bearer <access_token>`. Usuários e perfil são resolvidos no banco; payloads não definem identidade.
- Admin acessa todos os recursos da API; Supervisor consulta documentos, decide revisões e consulta auditoria; Analista cadastra/consulta documentos, sem decidir revisões nem consultar auditoria.
- Contas são criadas pela CLI, sem endpoint público de registro. O comando de criação registra `user_created`.
- `/audit-logs` é acessível a Admin e Supervisor; registra `document_created`, `document_uploaded`, `workflow_transitioned`, eventos de autenticação/refresh e `review_approved`/`review_rejected`. Conteúdo de documentos, senhas e tokens não são incluídos nos eventos.

## Workflow, fluxo principal e invariantes

1. `POST /documents` e `POST /documents/upload` exigem autenticação. Documento novo nasce com `status=pending_review` e `workflow_state=NEW`; status de revisão e workflow são campos distintos.
2. Estados permitidos: `NEW` → `PROCESSING` → `ANALYZED` → `PENDING_REVIEW` → `APPROVED` → `ARCHIVED`, com `REJECTED` como resultado alternativo da revisão. `REJECTED` e `ARCHIVED` são terminais.
3. `POST /documents/{id}/workflow/transitions` avança apenas uma transição adjacente. Todos os perfis autenticados podem avançar até `PENDING_REVIEW`; Admin/Supervisor podem arquivar um documento aprovado. O endpoint não pode definir `APPROVED` ou `REJECTED`.
4. Somente `POST /documents/{id}/review`, acessível a Admin/Supervisor, muda `PENDING_REVIEW` para `APPROVED` ou `REJECTED`. A decisão precisa ser explícita; o endpoint genérico de workflow nunca aprova nem rejeita.
5. O revisor vem do usuário autenticado. O serviço valida as regras e o repositório grava mudança de estado/status e evento de auditoria na mesma transação. Atualizações condicionais impedem transições inválidas por corrida; uma concorrente recebe `409`.
6. Os status válidos continuam `pending_review`, `approved` e `rejected`. Em processamento e análise, `status` continua `pending_review`; aprovação/rejeição humana atualiza também o estado do workflow. Ao arquivar, `status` continua `approved`.
7. Filtros de listagem podem usar `status` e `workflow_state`. Eventos `workflow_transitioned` preservam estado anterior e destino em `audit_logs`.
8. Upload aceita PDF com extensão adequada, assinatura inicial `%PDF-`, conteúdo não vazio e até `MAX_UPLOAD_BYTES` (10 MiB por padrão). É validação básica, não inspeção integral nem antivírus. O arquivo usa nome interno aleatório; metadados são persistidos.
9. Consultas e downloads não mudam status ou workflow. PostgreSQL e uploads persistem em volumes Docker; um backup deve incluir banco e volume de arquivos, que não compartilham transação distribuída.

## Ferramentas e execução

- Python 3.11+; FastAPI, Pydantic v2, SQLAlchemy 2.1, PostgreSQL/psycopg e Alembic.
- PyJWT para tokens; `pwdlib[argon2]` para hash; `python-multipart` para formulários/upload; Uvicorn para servir a API.
- Docker Compose executa API e banco; `/docs` expõe Swagger UI e `/redoc` a documentação alternativa.
- pytest e HTTPX para testes; `TEST_DATABASE_URL` deve apontar ao banco PostgreSQL dedicado `energia_test`.

Configure `.env` antes de iniciar: copie `.env.example`, gere uma chave com `openssl rand -hex 32` e substitua o placeholder `JWT_SECRET_KEY`; também troque a senha local de PostgreSQL. O Compose aplica migrações e inicia a API. Em seguida, crie o primeiro usuário:

```bash
docker compose up --build -d
docker compose exec api python -m app.cli create-user --username admin --role admin
```

Para executar Uvicorn no host, suba só `postgres` com `docker compose up -d postgres`, instale `requirements.txt`, aplique `python -m alembic upgrade head`, crie usuário com `python -m app.cli create-user ...` e inicie Uvicorn. No host, `DATABASE_URL` usa `localhost`; no Compose, a API usa o hostname `postgres`. Não inicie também o serviço `api` do Compose quando Uvicorn já ocupar a porta 8000.

## Regras para mudanças futuras

- Manter validação HTTP nos schemas Pydantic/rotas, decisões nos serviços e SQL nos repositórios.
- Todos os documentos devem nascer como `pending_review`; nunca adicionar aprovação automática.
- Registrar mudança de decisão, histórico e evento de auditoria na mesma transação. Preservar a proteção contra decisões repetidas/concorrentes.
- Nunca confiar em identidade ou perfil enviados no corpo da requisição; derivar ambos da conta autenticada.
- Restringir endpoints novos por autenticação e perfil; não criar cadastro público ou devolver hashes, tokens ou segredos.
- Configurar recursos durante o startup e injetar sessões por requisição. Imports não devem conectar/criar banco ou diretórios.
- Manter explícitos erros de domínio/HTTP; não substituir erros por sucesso ou defaults silenciosos.
- Criar testes focados para novos comportamentos e executar os testes existentes relacionados; persistência deve ser testada com PostgreSQL.
- Toda mudança de schema deve incluir uma migração Alembic revisável. A API não deve criar schema via `create_all`.

## Endpoints atuais

| Método | Caminho | Acesso / função |
|---|---|---|
| GET | `/health` | Público; verificar se o processo responde |
| POST | `/login` | Público; OAuth2 Password Flow, emite tokens |
| POST | `/refresh` | Público com refresh token; rotaciona token |
| GET | `/audit-logs` | Admin/Supervisor; consulta paginada |
| POST | `/documents` | Autenticado; cadastrar metadados |
| POST | `/documents/upload` | Autenticado; cadastrar e armazenar PDF |
| GET | `/documents` | Autenticado; listar com filtro e paginação |
| GET | `/documents/{document_id}` | Autenticado; consultar documento |
| GET | `/documents/{document_id}/file` | Autenticado; baixar PDF |
| POST | `/documents/{document_id}/workflow/transitions` | Autenticado; avançar etapa permitida |
| POST | `/documents/{document_id}/review` | Admin/Supervisor; decisão humana explícita |
| GET | `/documents/{document_id}/reviews` | Autenticado; histórico da revisão |

Mais detalhes de uso estão no `README.md`; os tutoriais de segurança e workflow estão em `data/tutorials/03-tutorial-seguranca-governanca.html` e `data/tutorials/04-tutorial-workflow-corporativo.html`; as fases futuras estão em `CRONOGRAMA.md`.
