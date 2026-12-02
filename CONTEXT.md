# Contexto do projeto

## Visão geral

EnergIA Document Review Hub é um pacote Python independente para um MVP local de cadastro e revisão humana de documentos do setor elétrico. Não é uma aplicação que roda no Lovable. Nesta fase, o sistema cadastra documentos, recebe e disponibiliza PDFs, lista e consulta registros, e guarda uma decisão humana explícita.

Não há processamento por IA, OCR, extração de conteúdo, análise regulatória, autenticação ou implantação em nuvem. O nome de revisor recebido pela API é declarado pelo solicitante, não uma identidade verificada. O produto não deve ser exposto à rede nem usado com documentos sensíveis sem implementar e revisar controles de segurança.

## Componentes e responsabilidades

- `main.py`: fábrica da aplicação FastAPI, endpoint de saúde e ciclo de vida. No início da aplicação, cria o diretório de uploads e configura engine e fábrica de sessões; a criação/evolução do schema é responsabilidade das migrações Alembic. No encerramento, libera a engine. Importar o módulo define a aplicação, mas não cria diretórios nem conecta ao banco.
- `app/api/routes.py`: endpoints HTTP, parâmetros e validação de uploads. Não deve conter decisões de negócio nem SQL.
- `app/api/dependencies.py`: injeta uma sessão SQLAlchemy por requisição e monta o serviço com seu repositório.
- `app/domain/schemas.py`: schemas Pydantic v2, enums, validação e formatos de entrada/saída.
- `app/domain/models.py`: modelos ORM SQLAlchemy para documentos e revisões.
- `app/services/document_service.py`: regras de negócio, como criar documentos pendentes, localizar documentos e rejeitar revisão repetida.
- `app/repositories/document_repository.py`: operações SQL para cadastro, consulta, listagem e gravação atômica do status e do histórico de revisão.
- `app/core/config.py`: configurações via `pydantic-settings` e `.env`.
- `app/core/database.py`: configuração da engine PostgreSQL/psycopg e sessões SQLAlchemy.
- `migrations/`: histórico versionado de schema com Alembic.
- PostgreSQL: banco principal em Docker Compose; `data/uploads/`: PDFs enviados com nomes internos gerados (volume no Compose).
- `tests/`: testes pytest com banco PostgreSQL dedicado e diretórios temporários para uploads.

Fluxo de dependências:

```text
Cliente / Swagger UI
        |
        v
FastAPI (rotas e validação Pydantic)
        |
        v
Serviço (regras de negócio)
        |
        v
Repositório (SQLAlchemy / consultas SQL)
        |
        +----> PostgreSQL (metadados e revisões)
        |
        +----> diretório local (PDFs)
```

## Fluxo principal e invariantes

1. Cadastro com `POST /documents` ou `POST /documents/upload` valida os dados na API e cria todo documento como `pending_review`.
2. Upload aceita PDF com extensão adequada, assinatura inicial `%PDF-`, tamanho não vazio e até `MAX_UPLOAD_BYTES` (10 MiB por padrão). É uma validação básica, não uma inspeção integral nem antivírus. O arquivo fica na pasta local com nome interno aleatório; nome original e metadados são persistidos.
3. Consultas e downloads não mudam o status.
4. `POST /documents/{id}/review` recebe booleano estrito, nome declarado do revisor e comentário opcional. O serviço aplica as regras; o repositório atualiza apenas um documento ainda pendente e insere o registro de revisão na mesma transação. Uma revisão concorrente ou repetida não pode sobrescrever a decisão existente.
5. Os status válidos são `pending_review`, `approved` e `rejected`. A decisão atual é final; reabertura/versionamento não fazem parte do MVP.
6. O histórico e o status ficam no mesmo banco/transação. O PDF fica no sistema de arquivos: não existe transação única entre banco e disco. Em interrupções abruptas, pode ser necessário inspecionar armazenamento e banco.
7. PostgreSQL e arquivos persistem em volumes Docker entre reinicializações. Um backup deve incluir o banco e o volume de uploads juntos.

## Ferramentas e execução

- Python 3.11+.
- FastAPI para a API HTTP e OpenAPI; `/docs` expõe o Swagger UI e `/redoc` a documentação alternativa.
- Pydantic v2 para validação de schemas.
- SQLAlchemy para ORM, engine, sessões e persistência; PostgreSQL com psycopg.
- Alembic para migrações do schema; Docker Compose para API e banco.
- Uvicorn para servir a aplicação local.
- `pydantic-settings` para configuração, incluindo `.env`; `python-multipart` para upload multipart.
- pytest e HTTPX para testes da API.

Execução recomendada pelo Docker Compose:

```bash
cp .env.example .env
docker compose up --build -d
```

O container da API aplica `alembic upgrade head` e inicia Uvicorn. Abra `http://127.0.0.1:8000/docs`. Para acompanhar o startup, use `docker compose logs -f api`; para parar sem apagar os dados, use `docker compose down` (sem `-v`).

Para executar Uvicorn no host durante o desenvolvimento, suba apenas o banco com `docker compose up -d postgres`, instale `requirements.txt`, execute `python -m alembic upgrade head` e depois `python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000`. O `.env` usa `localhost` para essa conexão; no Compose, a API usa o hostname de serviço `postgres`. Não inicie simultaneamente o serviço `api` do Compose, pois ambos tentariam ocupar a porta 8000.

Para executar os testes, configure `.env`, suba o PostgreSQL e rode `python -m pip install -r requirements-dev.txt` e `python -m pytest`; `TEST_DATABASE_URL` deve apontar ao banco dedicado `energia_test`.

## Regras para mudanças futuras

- Manter validação HTTP nos schemas Pydantic/rotas, decisões nos serviços e SQL nos repositórios.
- Todos os documentos devem nascer como `pending_review`; nunca adicionar aprovação automática.
- Registrar mudança de decisão e seu histórico de forma atômica. Preservar a proteção contra decisões repetidas/concorrentes.
- Configurar recursos durante o startup da aplicação e injetar sessões por requisição. Imports não devem conectar/criar banco ou diretórios.
- Manter explícitos os erros de domínio/HTTP; não substituir erros por respostas de sucesso ou defaults silenciosos.
- Criar testes focados para novos comportamentos e executar os testes existentes relacionados; manter testes de persistência no PostgreSQL.
- Toda mudança de schema deve incluir uma migração Alembic revisável. A API não deve criar schema via `create_all`.

## Endpoints atuais

| Método | Caminho | Função |
|---|---|---|
| GET | `/health` | Verificar se o processo responde |
| POST | `/documents` | Cadastrar metadados sem arquivo |
| POST | `/documents/upload` | Cadastrar e armazenar PDF |
| GET | `/documents` | Listar com filtro de status e paginação |
| GET | `/documents/{document_id}` | Consultar documento |
| GET | `/documents/{document_id}/file` | Baixar PDF armazenado |
| POST | `/documents/{document_id}/review` | Registrar decisão humana |
| GET | `/documents/{document_id}/reviews` | Consultar histórico da revisão |

Mais detalhes de uso, erros e fases futuras estão no `README.md` e `CRONOGRAMA.md`.
