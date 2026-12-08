# Contexto do projeto

## Visão geral

EnergIA Document Review Hub é um pacote Python independente, executado localmente com FastAPI, PostgreSQL e Docker Compose. O sistema cadastra documentos, armazena PDFs, produz análises generativas estruturadas como sugestões e registra decisões de revisão feitas por pessoas autenticadas. Esta entrega inclui autenticação, autorização por perfil, auditoria e processamento documental opcional; não é uma aplicação Lovable.

A análise usa PyMuPDF e, quando necessário, Tesseract OCR; OpenAI ou Ollama podem ser configurados como provedor. A saída é uma sugestão versionada, não constitui parecer regulatório nem substitui revisão humana. O fluxo usa OAuth2 Password Flow para contas locais e deve ser integrado a um provedor OIDC e a uma gestão de segredos antes de uso em produção.

## Componentes e responsabilidades

- `main.py`: fábrica da aplicação, ciclo de vida e endpoint de saúde; valida a chave JWT, configura engine/sessões, cria/fecha clientes LLM, inicializa embeddings/Agno quando RAG está habilitado e PostgreSQLSaver/LangGraph quando multiagentes estão habilitados. Importar o módulo não cria diretórios nem conecta ao banco.
- `app/api/routes.py` e `app/api/assistant_routes.py`: rotas de documentos, análise, indexação RAG, execução/consulta multiagente e consulta do assistente, validação HTTP e upload; operações exigem usuário autenticado. Não devem conter SQL.
- `app/api/auth_routes.py`: endpoints `/login`, `/refresh` e `/audit-logs`.
- `app/api/dependencies.py`: injeta sessão por requisição, resolve usuário pelo access token e aplica dependências de autorização por perfil; configura os serviços de documento, análise, tool calling, RAG e multiagentes.
- `app/domain/schemas.py`: schemas Pydantic v2, enums, validação e formatos de entrada/saída. `HumanReview` não aceita um nome de revisor enviado pelo cliente; `AnalysisResult` valida a saída do modelo; schemas RAG limitam perguntas e incluem fontes rastreáveis; contratos multiagentes validam as saídas de cada etapa.
- `app/domain/models.py`: modelos ORM de `Document` (com status de revisão e estado de workflow separados), `Analysis` (resultados versionados e proveniência), `DocumentChunk` (trecho, página e embedding pgvector), `MultiAgentRun` (execução, etapa, resultados e falha), `Review`, `User`, `RefreshToken` e `AuditLog`.
- `app/core/security.py`: hash/validação de senha, normalização de username e validação de `JWT_SECRET_KEY`.
- `app/core/config.py`: configurações via `pydantic-settings` e `.env`, incluindo segredo JWT e durações dos tokens.
- `app/core/database.py`: configuração da engine PostgreSQL/psycopg e sessões SQLAlchemy.
- `app/services/observability.py`: métricas Prometheus e configuração de tracing OpenTelemetry; labels/atributos são controlados e não incluem conteúdo documental.
- `app/services/`: regras de documentos, autenticação, extração de PDF/OCR, tool calling, RAG e multiagentes. `rag_service.py` coordena extração, chunking por página, embeddings, recuperação com fontes e resposta Agno; `multi_agent_graph.py` define os nós LangGraph e `multi_agent_service.py` coordena execução, retomada e integração com o domínio.
- `app/repositories/`: SQL para documentos, análises, chunks vetoriais, execuções multiagentes, usuários/tokens e auditoria; a busca pgvector e persistência de chunks ficam em `rag_repository.py`, e a execução/etapas multiagentes em `multi_agent_repository.py`.
- `app/cli.py`: provisiona contas locais sem cadastro público; solicita a senha sem exibi-la.
- `migrations/`: histórico versionado do schema via Alembic.
- PostgreSQL com extensão pgvector: persistência em Docker Compose; `data/uploads/`: PDFs com nomes internos gerados, em volume persistente.
- PyMuPDF extrai texto e Tesseract trata páginas digitalizadas; um cliente OpenAI configurado por startup acessa OpenAI ou uma API compatível do Ollama. Agno e o embedder escolhido só são inicializados no startup quando `RAG_ENABLED=true`; LangGraph e o pool de checkpoints só são inicializados quando `MULTI_AGENT_ENABLED=true`.
- `tests/`: testes pytest com banco PostgreSQL dedicado e diretórios temporários para uploads.
- `observability/`: scraping Prometheus e provisionamento do dashboard/datasource Grafana.
- `.github/workflows/ci.yml` e `azure-pipelines.yml`: lint Ruff, testes com PostgreSQL/pgvector efêmero e build Docker; não executam deploy.
- `pyproject.toml`: regras de lint Ruff aplicadas ao código Python.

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
        +----> PostgreSQL (documentos, análises, usuários, tokens, revisões e auditoria)
        |
        +----> diretório/volume de uploads (PDFs)
        |
        +----> provedor LLM configurado (saída estruturada)
        |
        +----> ferramentas allowlist → repositórios → PostgreSQL
        |
        +----> Agno RAG → embeddings → repositório pgvector → fontes por documento/página
        |
        +----> LangGraph → Classifier → Extractor → Compliance → Reviewer
                     |                         |
                     +---- PostgreSQLSaver ----+----> resultados versionados/auditoria
        |
        +----> Prometheus /metrics → Grafana
        |
        +----> spans OpenTelemetry → Jaeger
```

## Autenticação e autorização

- `POST /login` recebe `username` e `password` como formulário OAuth2; senhas são armazenadas com Argon2.
- A resposta inclui um JWT de acesso (15 minutos) e um refresh token (7 dias). A chave HS256 vem de `JWT_SECRET_KEY`, deve ter ao menos 32 caracteres aleatórios e não pode ser o placeholder do `.env.example`.
- `POST /refresh` recebe o refresh token no corpo JSON. A rotação é de uso único: o token anterior é revogado e uma nova dupla é emitida; o `jti` do refresh token fica persistido no PostgreSQL.
- Endpoints de documentos exigem `Authorization: Bearer <access_token>`. Usuários e perfil são resolvidos no banco; payloads não definem identidade.
- Admin acessa todos os recursos da API; Supervisor consulta documentos, decide revisões e consulta auditoria; Analista cadastra/consulta documentos, sem decidir revisões nem consultar auditoria.
- Contas são criadas pela CLI, sem endpoint público de registro. O comando de criação registra `user_created`.
- `/audit-logs` é acessível a Admin e Supervisor; registra `document_created`, `document_uploaded`, `workflow_transitioned`, `analysis_requested`, `analysis_succeeded`, `analysis_failed`, `tool_invoked`, `tool_invocation_denied`, `tool_invocation_failed`, eventos de autenticação/refresh e `review_approved`/`review_rejected`. Conteúdo de documentos, perguntas, argumentos de busca, senhas, tokens e respostas completas do modelo não são incluídos nos eventos.
- `POST /assistant/query` exige usuário autenticado. As três ferramentas são read-only e respeitam o acesso a metadados já concedido aos perfis autenticados. Chamadas e negações ficam auditadas sem pergunta ou argumentos de busca.
- `POST /assistant/rag` e `POST /documents/{id}/index` exigem autenticação. RAG usa somente PDFs enviados, registra fontes por página e audita sucesso/falha sem pergunta ou conteúdo. Indexação e respostas não mudam workflow nem status de revisão.
- O workflow multiagente é opcional (`MULTI_AGENT_ENABLED=false` por padrão) e exige um provedor LLM ativo. `POST /documents/{id}/multi-agent-analysis` enfileira a execução e responde `202`; uma tarefa local de background usa sessão independente, e o `GET` consulta o estado/resultado. Os quatro nós sequenciais produzem classificação, extração, triagem documental preliminar e checklist humano com schemas Pydantic.
- O estado de domínio e os resultados validados por etapa ficam em `multi_agent_runs`; o checkpoint do grafo fica nas tabelas gerenciadas por PostgreSQLSaver. O texto extraído é passado pelo contexto de runtime e não é serializado no estado/checkpoint do LangGraph. Os resultados podem conter dados do documento. Reexecuções reutilizam etapas concluídas; uma execução ativa não pode ser reclamada antes do limite de inatividade configurado.
- Multiagentes só aceita documentos enviados, ainda `pending_review` e em `PROCESSING`, `ANALYZED` ou `PENDING_REVIEW`. O fluxo não altera estado, status ou revisão; Compliance não emite parecer jurídico/regulatório, e Reviewer não decide. A decisão humana continua exclusiva de `POST /documents/{id}/review`.
- A execução multiagente em background é local ao processo, sem fila distribuída. Estado e saídas por etapa persistem no PostgreSQL; após reinício, `POST` pode retomar uma execução interrompida quando o bloqueio expirar, sem repetir etapas salvas.
- `/metrics` expõe métricas Prometheus sem autenticação para scrape local. `documents_processed_total` conta execuções de análise/multiagentes persistidas por outcome, `analysis_duration_seconds` mede a solicitação de análise, `llm_requests_total` separa provedor/operação/outcome e `multi_agent_runs_total` conta execuções por outcome. Labels não usam valores controlados por usuário.
- Quando `OTEL_ENABLED=true`, OpenTelemetry exporta traces OTLP; spans cobrem análise, extração, OCR, chamada LLM, validação e cada nó multiagente. Não adicionar prompts, respostas, conteúdo, identificadores de documentos nem mensagens completas de exceção em atributos/eventos. Exportador e recursos são configurados no startup e fechados no lifespan.
- Análises de PDF são opcionais (`LLM_PROVIDER=disabled` por padrão); OpenAI exige `OPENAI_API_KEY`, Ollama usa endpoint compatível com API OpenAI. O cliente é criado e fechado no lifespan da aplicação.

## Workflow, fluxo principal e invariantes

1. `POST /documents` e `POST /documents/upload` exigem autenticação. Documento novo nasce com `status=pending_review` e `workflow_state=NEW`; status de revisão e workflow são campos distintos.
2. Estados permitidos: `NEW` → `PROCESSING` → `ANALYZED` → `PENDING_REVIEW` → `APPROVED` → `ARCHIVED`, com `REJECTED` como resultado alternativo da revisão. `REJECTED` e `ARCHIVED` são terminais.
3. `POST /documents/{id}/workflow/transitions` avança apenas uma transição adjacente. Todos os perfis autenticados podem avançar até `PENDING_REVIEW`; Admin/Supervisor podem arquivar um documento aprovado. O endpoint não pode definir `APPROVED` ou `REJECTED`.
4. Somente `POST /documents/{id}/review`, acessível a Admin/Supervisor, muda `PENDING_REVIEW` para `APPROVED` ou `REJECTED`. A decisão precisa ser explícita; o endpoint genérico de workflow nunca aprova nem rejeita.
5. O revisor vem do usuário autenticado. O serviço valida as regras e o repositório grava mudança de estado/status e evento de auditoria na mesma transação. Atualizações condicionais impedem transições inválidas por corrida; uma concorrente recebe `409`.
6. Os status válidos continuam `pending_review`, `approved` e `rejected`. Em processamento e análise, `status` continua `pending_review`; aprovação/rejeição humana atualiza também o estado do workflow. Ao arquivar, `status` continua `approved`.
7. Filtros de listagem podem usar `status` e `workflow_state`. Eventos `workflow_transitioned` preservam estado anterior e destino em `audit_logs`.
8. Upload aceita PDF com extensão adequada, assinatura inicial `%PDF-`, conteúdo não vazio e até `MAX_UPLOAD_BYTES` (10 MiB por padrão). É validação básica, não inspeção integral nem antivírus. O arquivo usa nome interno aleatório; metadados são persistidos.
9. `POST /documents/{id}/analysis` exige PDF enviado e documento ainda pendente em `PROCESSING` ou `ANALYZED`. Extrai texto com PyMuPDF e aciona OCR Tesseract em páginas com pouco texto; limites de páginas/texto evitam processamento excessivo.
10. `AnalysisResult` valida `document_type`, `supplier`, `value` e `risks`. Uma resposta válida cria uma versão ligada ao SHA-256 do PDF e à origem do processamento; resultados e falhas ficam em `analyses`, e eventos correspondentes em `audit_logs`.
11. Uma análise válida move `PROCESSING` para `ANALYZED`, mas mantém `status=pending_review`. Falha do provedor, extração ou validação é persistida e retorna erro HTTP explícito; não altera a decisão nem aprova/rejeita documento.
12. Consultas e downloads não mudam status ou workflow. PostgreSQL e uploads persistem em volumes Docker; um backup deve incluir banco e volume de arquivos, que não compartilham transação distribuída.
13. `POST /assistant/query` permite somente as ferramentas read-only `search_documents`, `search_contracts` e `get_pending_reviews`. Argumentos são validados por Pydantic, cada invocação é autorizada e auditada, e não há ferramenta para SQL arbitrário ou decisão de revisão.
14. `POST /documents/{id}/index` extrai o PDF, divide o texto por página e substitui chunks/embeddings em uma transação. `POST /assistant/rag` busca evidências via pgvector e retorna referências, sem alterar estado de workflow ou decisão humana. Com evidência insuficiente, não chama o LLM.

## Ferramentas e execução

- Python 3.11+; FastAPI, Pydantic v2, SQLAlchemy 2.1, PostgreSQL/psycopg/pgvector, Alembic, PyMuPDF, pytesseract, Agno, LangGraph/PostgreSQLSaver, sentence-transformers, Prometheus client e OpenTelemetry SDK/OTLP.
- PyJWT para tokens; `pwdlib[argon2]` para hash; `python-multipart` para formulários/upload; Uvicorn para servir a API.
- Docker Compose executa API e banco; `/docs` expõe Swagger UI e `/redoc` a documentação alternativa.
- Tesseract OCR é instalado na imagem Docker com português e inglês. `LLM_PROVIDER` escolhe `disabled`, `openai` ou `ollama`.
- `RAG_ENABLED` controla a inicialização do agente Agno e do embedder. Embeddings locais usam Sentence Transformers; embeddings externos podem usar uma API OpenAI-compatible. Ambos devem produzir 384 dimensões para a tabela vetorial.
- `MULTI_AGENT_ENABLED` controla a inicialização do grafo e do pool/checkpointer PostgreSQL; exige `LLM_PROVIDER=openai` ou `ollama`. O pool e PostgreSQLSaver são criados e fechados no lifespan da API; o endpoint usa uma sessão SQLAlchemy injetada por requisição.
- `OTEL_ENABLED` controla a configuração do exportador OTLP no startup; `OTEL_EXPORTER_OTLP_ENDPOINT` aponta para Jaeger. Prometheus consulta `/metrics`; Grafana consome Prometheus e carrega o dashboard provisionado. Compose liga os serviços locais e limita as portas publicadas a loopback.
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
- Análises são sugestões versionadas ligadas ao hash do PDF; falhas e proveniência devem permanecer consultáveis. Nunca converter saída de IA em aprovação/rejeição.
- Nunca confiar em identidade ou perfil enviados no corpo da requisição; derivar ambos da conta autenticada.
- Restringir endpoints novos por autenticação e perfil; não criar cadastro público ou devolver hashes, tokens ou segredos.
- Tool calling deve manter allowlist explícita, argumentos validados, limite de chamadas, autorização por ferramenta e auditoria sem conteúdo sensível. Nunca oferecer ferramentas de aprovação/rejeição ou SQL arbitrário.
- RAG deve limitar-se a fontes carregadas/autorizadas, preservar documento e página de cada trecho, aplicar limiar de similaridade e declarar evidência insuficiente. Não persistir perguntas ou conteúdo nos logs e nunca produzir decisão automática.
- O grafo multiagente deve manter nós sequenciais e saídas estruturadas, persistir resultados por etapa para retomada e não guardar texto bruto no estado/checkpoint. Prompts tratam conteúdo documental e resultados de agentes como dados não confiáveis; nenhum agente pode aprovar, rejeitar ou avançar workflow.
- Métricas devem usar labels enumeradas/de baixa cardinalidade. Traces devem conter apenas metadados operacionais necessários; nunca registrar dados documentais, prompts/respostas, tokens, credenciais ou mensagens de exceção que possam incluir entrada do modelo.
- Configurar recursos durante o startup e injetar sessões por requisição. Imports não devem conectar/criar banco ou diretórios.
- Manter explícitos erros de domínio/HTTP; não substituir erros por sucesso ou defaults silenciosos.
- Criar testes focados para novos comportamentos e executar os testes existentes relacionados; persistência deve ser testada com PostgreSQL.
- Toda mudança de schema deve incluir uma migração Alembic revisável. A API não deve criar schema via `create_all`.

## Endpoints atuais

| Método | Caminho | Acesso / função |
|---|---|---|
| GET | `/health` | Público; verificar se o processo responde |
| GET | `/metrics` | Público na configuração local; métricas Prometheus |
| POST | `/login` | Público; OAuth2 Password Flow, emite tokens |
| POST | `/refresh` | Público com refresh token; rotaciona token |
| GET | `/audit-logs` | Admin/Supervisor; consulta paginada |
| POST | `/assistant/query` | Autenticado; consulta de documentos via ferramentas read-only |
| POST | `/assistant/rag` | Autenticado; busca semântica e resposta com fontes |
| POST | `/documents` | Autenticado; cadastrar metadados |
| POST | `/documents/upload` | Autenticado; cadastrar e armazenar PDF |
| GET | `/documents` | Autenticado; listar com filtro e paginação |
| GET | `/documents/{document_id}` | Autenticado; consultar documento |
| GET | `/documents/{document_id}/file` | Autenticado; baixar PDF |
| POST | `/documents/{document_id}/analysis` | Autenticado; solicitar análise estruturada de PDF |
| GET | `/documents/{document_id}/analyses` | Autenticado; consultar versões e falhas da análise |
| POST | `/documents/{document_id}/index` | Autenticado; indexar trechos do PDF no pgvector |
| POST | `/documents/{document_id}/multi-agent-analysis` | Autenticado; executar ou retomar o workflow multiagente |
| GET | `/documents/{document_id}/multi-agent-analysis` | Autenticado; consultar execução multiagente mais recente |
| POST | `/documents/{document_id}/workflow/transitions` | Autenticado; avançar etapa permitida |
| POST | `/documents/{document_id}/review` | Admin/Supervisor; decisão humana explícita |
| GET | `/documents/{document_id}/reviews` | Autenticado; histórico da revisão |

Mais detalhes de uso e configuração estão no `README.md`; os tutoriais de segurança, workflow, multiagentes e observabilidade estão em `data/tutorials/03-tutorial-seguranca-governanca.html`, `data/tutorials/04-tutorial-workflow-corporativo.html`, `data/tutorials/08-tutorial-multiagentes-langgraph.html` e `data/tutorials/09-tutorial-observabilidade.html`; as fases futuras estão em `CRONOGRAMA.md`.
