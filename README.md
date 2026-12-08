# EnergIA Document Review Hub — Python + PostgreSQL

Plataforma local para cadastrar contratos, laudos técnicos, ordens de serviço, pareceres regulatórios e solicitações de clientes do setor elétrico. A análise generativa oferece sugestões estruturadas; **a pessoa decide e nenhum documento é aprovado automaticamente**. Métricas e traces locais ajudam a demonstrar os fluxos de IA sem incluir conteúdo documental na telemetria.

Python 3.11+, verificado com Python 3.13. PostgreSQL persiste os dados, Alembic controla a evolução do schema e Docker Compose executa a API e o banco localmente. Não existe integração com a Energisa, Cemig ou ANEEL; os nomes nos exemplos são ilustrativos.

## Documentação complementar

- [Menu principal dos tutoriais](data/tutorials/index.html): índice navegável das Fases 1 a 10, com atalhos para a trilha completa.
- [Tutorial didático da Fase 1 - MVP local](data/tutorials/01-tutorial-mvp-local.html): visão geral da arquitetura e das tecnologias, com exemplos para iniciantes.
- [Tutorial didático da Fase 2 - PostgreSQL, Alembic e Docker](data/tutorials/02-tutorial-postgresql-alembic-docker.html): explica a persistência corporativa e as formas de executar a API.
- [Tutorial didático da Fase 3 - Segurança e Governança](data/tutorials/03-tutorial-seguranca-governanca.html): explica login, JWT, refresh, perfis, auditoria e provisionamento de usuários.
- [Tutorial didático da Fase 4 - Workflow Corporativo](data/tutorials/04-tutorial-workflow-corporativo.html): explica a máquina de estados, transições válidas, revisão humana e auditoria.
- [Tutorial didático da Fase 5 - IA Generativa](data/tutorials/05-tutorial-ia-generativa.html): mostra como instalar e configurar OpenAI ou Ollama, analisar um PDF e interpretar resultados e falhas.
- [Tutorial didático da Fase 6 - Tool Calling](data/tutorials/06-tutorial-tool-calling.html): explica as ferramentas read-only, o endpoint do assistente, permissões, validação e auditoria.
- [Tutorial didático da Fase 7 - RAG com pgvector](data/tutorials/07-tutorial-rag-pgvector.html): apresenta embeddings, configuração dos provedores, indexação dos PDFs, busca semântica e interpretação das fontes.
- [Tutorial didático da Fase 8 - Multiagentes com LangGraph](data/tutorials/08-tutorial-multiagentes-langgraph.html): apresenta os quatro agentes, execução, retomada, checkpoints e revisão humana.
- [Tutorial didático da Fase 9 - Observabilidade](data/tutorials/09-tutorial-observabilidade.html): mostra métricas Prometheus, dashboard Grafana e traces OpenTelemetry no Jaeger.
- [Tutorial didático da Fase 10 - DevOps e CI](data/tutorials/10-tutorial-devops-ci.html): explica lint, testes com PostgreSQL temporário, build Docker e configuração posterior de políticas de branch.
- [Contexto do projeto](CONTEXT.md): responsabilidades dos componentes, invariantes e orientações para futuras mudanças.

## Execução rápida

O modo recomendado sobe a API e o PostgreSQL juntos. Na raiz do projeto:

```bash
cp .env.example .env
# Gere uma chave com `openssl rand -hex 32` e substitua JWT_SECRET_KEY no .env.
# Troque change-me-local por senhas locais próprias no banco e no Grafana.
docker compose up --build -d
docker compose ps
docker compose exec api python -m app.cli create-user --username admin --role admin
```

O Compose aguarda o PostgreSQL ficar saudável, executa `alembic upgrade head` dentro do container da API e inicia o Uvicorn. **Não é necessário iniciar outro `uvicorn` no host** nesse modo. Abra **http://127.0.0.1:8000/docs** para operar pelo Swagger, ou `/redoc` para ler a documentação. `GET /health` verifica se o processo responde. Para acompanhar a inicialização: `docker compose logs -f api`.

O Compose também inicia Prometheus, Grafana e Jaeger para observabilidade local. Acesse **http://127.0.0.1:3000** (usuário `admin`, senha `GRAFANA_ADMIN_PASSWORD` do `.env`) para o dashboard; **http://127.0.0.1:16686** mostra os traces; **http://127.0.0.1:9090** abre Prometheus. A API expõe métricas em `/metrics`.

O PostgreSQL persiste no volume `postgres_data`, uploads em `uploaded_documents`, métricas em `prometheus_data` e o estado do Grafana em `grafana_data`. O limite padrão de upload é **10 MiB (10.485.760 bytes)**. Para parar os serviços sem apagar os dados, use `docker compose down` (não use `-v` se quiser preservar os volumes). `.env.example` é apenas um modelo; `.env` contém a configuração local e é ignorado pelo Git. A análise por IA fica desabilitada por padrão e precisa de configuração explícita. Use senhas URL-safe ou codifique caracteres especiais nas URLs. Nunca use credenciais locais em uma implantação compartilhada.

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
3. Avance para `PROCESSING` em `POST /documents/{document_id}/workflow/transitions`:

```json
{"target_state": "PROCESSING"}
```

4. Se um provedor de IA estiver configurado, solicite a análise em `POST /documents/{document_id}/analysis`. A extração usa PyMuPDF e OCR nas páginas digitalizadas. Uma resposta estruturada válida cria uma versão de análise e move o workflow para `ANALYZED`; o status continua `pending_review`.
5. Consulte `GET /documents/{document_id}/analyses` para ver resultado, versão, origem do PDF, provedor e método de extração. Se a análise estiver desabilitada, falhar ou retornar dados inválidos, a falha fica registrada e a API retorna erro; a decisão humana não é alterada.
6. Em `GET /documents/{document_id}/file`, consulte o arquivo enviado e confira o conteúdo manualmente.
7. Quando estiver pronto para revisão, avance para `PENDING_REVIEW`:

```json
{"target_state": "PENDING_REVIEW"}
```

O documento pode seguir para revisão mesmo sem IA; nesse caso, avance manualmente `PROCESSING` → `ANALYZED` → `PENDING_REVIEW`. O `workflow_state` pode ser consultado em `GET /documents/{document_id}` ou filtrado em `GET /documents?workflow_state=...`.
8. Quando o estado chegar a `PENDING_REVIEW`, um Admin ou Supervisor registra a decisão em `POST /documents/{document_id}/review`:

```json
{
  "approved": true,
  "comments": "Conferência manual concluída."
}
```

9. Consulte `GET /documents/{document_id}` e `GET /documents/{document_id}/reviews`: `status` e `workflow_state` passam para `approved` e `APPROVED`, com identidade autenticada do revisor e comentários.
10. Opcionalmente, Admin ou Supervisor pode enviar `{"target_state":"ARCHIVED"}` para `POST /documents/{document_id}/workflow/transitions`. O workflow fica `ARCHIVED`; o status de revisão permanece `approved`.
11. Pare e inicie o processo novamente: documento, arquivo e histórico permanecem.

Para rejeitar, envie `"approved": false` na etapa 8: status `rejected` e workflow `REJECTED`. `APPROVED` e `REJECTED` não podem ser definidos pelo endpoint genérico de transição; exigem uma decisão humana explícita. `REJECTED` e `ARCHIVED` são estados terminais. Uma revisão repetida retorna **409**, sem sobrescrever o histórico.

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
| GET | `/metrics` | Métricas Prometheus; endpoint local sem autenticação |
| POST | `/login` | OAuth2 Password Flow; retorna access e refresh tokens |
| POST | `/refresh` | Rotaciona o refresh token de uso único |
| GET | `/audit-logs` | Consulta paginada; Admin e Supervisor |
| POST | `/assistant/query` | Consulta autenticada a documentos por ferramentas read-only |
| POST | `/assistant/rag` | Resposta fundamentada em trechos de PDFs indexados |
| POST | `/documents` | Cadastro de metadados; 201 |
| POST | `/documents/upload` | Upload multipart de PDF; 201 |
| GET | `/documents` | Lista, filtros `status`/`workflow_state`, `offset` e `limit` (1–100) |
| GET | `/documents/{id}` | Consulta individual |
| GET | `/documents/{id}/file` | Download do PDF |
| POST | `/documents/{id}/analysis` | Extrai e analisa PDF; cria nova versão de sugestão |
| GET | `/documents/{id}/analyses` | Lista análises versionadas e falhas |
| POST | `/documents/{id}/index` | Extrai, divide e indexa PDF para busca semântica |
| POST | `/documents/{id}/multi-agent-analysis` | Enfileira a execução/retomada multiagente; responde `202 Accepted` |
| GET | `/documents/{id}/multi-agent-analysis` | Consulta status e resultado mais recente do fluxo multiagente |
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

## IA Generativa

A análise é opcional e fica desabilitada por padrão (`LLM_PROVIDER=disabled`). As dependências Python da integração (cliente OpenAI, PyMuPDF e pytesseract) já estão em `requirements.txt` e na imagem Docker; **não instale um pacote de IA separado**. O Tesseract é o executável de OCR: ele já vem na imagem Docker, mas precisa ser instalado no sistema operacional quando a API roda diretamente no host.

### Escolher e configurar um provedor

1. Copie `.env.example` para `.env`, se ainda não o fez, e complete as configurações locais do PostgreSQL e `JWT_SECRET_KEY` conforme a seção [Execução rápida](#execução-rápida). O `.env` é ignorado pelo Git; não coloque chaves reais em `.env.example`, no código ou em mensagens de commit.
2. Escolha um dos provedores abaixo e edite as variáveis correspondentes em `.env`:

| Provedor | Configuração |
|---|---|
| OpenAI | `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-4o-mini`, `OPENAI_API_KEY=sua-chave` e `LLM_BASE_URL=` (vazio) |
| Ollama com Uvicorn no host | `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.2` e `LLM_BASE_URL=http://localhost:11434/v1` |
| Ollama com API no Docker | `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.2` e `LLM_BASE_URL=http://host.docker.internal:11434/v1` |

Para OpenAI, crie uma chave na sua conta OpenAI e informe-a somente em `OPENAI_API_KEY` no `.env`. O uso pode gerar custos na conta do provedor. Para Ollama, instale e inicie o Ollama no host, depois baixe o modelo escolhido; por exemplo:

```bash
ollama pull llama3.2
```

Se o Ollama já estiver em execução como serviço, não é necessário iniciar outro `ollama serve`. O nome configurado em `LLM_MODEL` precisa corresponder a um modelo instalado (`ollama list`). O Ollama não exige uma chave OpenAI real; o projeto usa a API compatível oferecida pelo próprio Ollama.

### Instalar e iniciar

**Com Docker Compose (recomendado):** a imagem instala o cliente Python e Tesseract OCR, incluindo os idiomas português e inglês. Depois de salvar as variáveis em `.env`, crie ou recrie a API para ela carregar a configuração:

```bash
docker compose up -d --build api
docker compose logs -f api
```

Se ainda não subiu a aplicação, use `docker compose up --build -d` para iniciar PostgreSQL e API juntos. A imagem da API aplica as migrações no startup. Se estiver usando OpenAI, confirme que a variável `OPENAI_API_KEY` está preenchida no `.env`; não a passe como argumento de linha de comando.

**Executar Uvicorn no host:** instale as dependências Python do projeto com `python -m pip install -r requirements.txt`, além de seguir as instruções de [Uvicorn no host](#executar-uvicorn-no-host-opcional) para banco e migrações. Para permitir OCR fora do Docker, instale também o binário Tesseract e os idiomas desejados. Em Debian/Ubuntu:

```bash
sudo apt-get install tesseract-ocr tesseract-ocr-eng tesseract-ocr-por
```

Com Ollama no mesmo host, use `LLM_BASE_URL=http://localhost:11434/v1`. A API no Docker usa `host.docker.internal` para alcançar um Ollama no host. O serviço Ollama precisa aceitar conexões nessa interface; limite o acesso com firewall e **não exponha a porta do Ollama à internet**. Se não puder configurar essa conectividade, execute a API pelo Uvicorn no host.

### Usar a análise

1. Inicie a API e autentique-se no Swagger em **http://127.0.0.1:8000/docs**.
2. Envie um PDF em `POST /documents/upload` e anote o `document_id` retornado.
3. Avance o documento de `NEW` para `PROCESSING` usando `POST /documents/{id}/workflow/transitions` com `{"target_state":"PROCESSING"}`.
4. Chame `POST /documents/{id}/analysis`. A chamada extrai o texto e aguarda a resposta do provedor; configure `LLM_TIMEOUT_SECONDS` se precisar alterar o timeout.
5. Consulte `GET /documents/{id}/analyses` para ver o resultado, a versão e as informações de proveniência. Se necessário, avance para `PENDING_REVIEW` e registre a decisão humana em `POST /documents/{id}/review`.

PyMuPDF extrai texto; páginas com texto insuficiente passam por Tesseract. Os limites padrão são 100 páginas, 40.000 caracteres enviados ao modelo e 30 segundos por página de OCR. A saída validada por Pydantic contém `document_type`, `supplier`, `value` e `risks`; fornecedor e valor podem ser `null` quando não identificados.

Para `value`, o prompt orienta o modelo a reconhecer também valores estimados e converter, por exemplo, `R$ 850,00` em `850.00`. Se o modelo ainda retornar `null`, a aplicação preenche o campo somente quando o texto contém um único valor monetário explícito em reais; se houver valores diferentes, não tenta adivinhar qual é o principal.

Cada versão registra o SHA-256 do PDF, provedor/modelo, método de extração e páginas submetidas a OCR. Erros de extração, provedor ou formato também são persistidos e consultáveis no endpoint de análises; a API retorna erro em vez de tratar resposta inválida como sucesso. Uma análise válida move o workflow de `PROCESSING` para `ANALYZED`, mas o status continua `pending_review`. **A IA não aprova nem rejeita documentos:** a decisão é sempre humana.

O conteúdo extraído do PDF é enviado ao provedor configurado. Ao usar OpenAI, considere que os dados são compartilhados com um serviço externo e confira as políticas de privacidade e retenção aplicáveis antes de processar documentos reais. Ollama pode operar localmente, dependendo da configuração de rede. As sugestões não são parecer regulatório e não substituem conferência humana. LangGraph, RAG e tool calling não fazem parte desta fase.

`JWT_SECRET_KEY` deve ser um segredo aleatório com pelo menos 32 caracteres. Gere-o com `openssl rand -hex 32`, coloque o valor no `.env` e nunca o versione. O fluxo de senha local é adequado ao ambiente de desenvolvimento deste projeto; produção deve usar TLS, gestão de segredos e um provedor OIDC como Azure AD ou Keycloak.

O endpoint `GET /audit-logs` é restrito a Admin e Supervisor e aceita `event_type`, `offset` e `limit`. Upload/criação, autenticação, rotação de refresh, transições de workflow, solicitações/resultados/falhas de análise e decisões humanas geram eventos sem incluir senha, token ou conteúdo do documento.

Erros: **401** credencial ausente/inválida ou refresh já utilizado, **403** perfil sem permissão, **404** documento/arquivo inexistente, **409** decisão já registrada ou transição/análise inválida, **413** upload ou extração acima dos limites, **415** extensão/assinatura inadequada, **422** PDF inválido ou dados inválidos, **502** erro do provedor/resposta estruturada inválida, **503** provedor não configurado ou OCR indisponível. Falhas inesperadas de infraestrutura retornam 500 e devem ser diagnosticadas no terminal. Não há retentativa automática.

## Tool Calling (Fase 6)

O endpoint autenticado `POST /assistant/query` permite fazer perguntas sobre os metadados dos documentos. O provedor configurado em `LLM_PROVIDER` pode escolher entre ferramentas pré-definidas; o backend valida os argumentos, verifica o perfil do usuário e executa consultas SQLAlchemy controladas no PostgreSQL. O corpo da requisição é:

```json
{"question": "Quais contratos estão aguardando revisão?"}
```

Exemplo de resposta:

```json
{
  "answer": "Encontrei 2 contratos aguardando revisão.",
  "tools_used": ["search_contracts"]
}
```

Ferramentas disponíveis:

| Ferramenta | O que consulta | Permissão |
|---|---|---|
| `search_documents` | Título (busca parcial), tipo, status e estado do workflow | Todos os perfis autenticados |
| `search_contracts` | Os mesmos filtros, restritos ao tipo `contract` | Todos os perfis autenticados |
| `get_pending_reviews` | Documentos em `PENDING_REVIEW` e `pending_review` | Todos os perfis autenticados |

O parâmetro `limit` é limitado a 20 resultados. A resposta contém somente metadados (ID, título, tipo, status, estado e data de criação); o modelo não recebe o PDF ou seu texto por estas ferramentas. Argumentos desconhecidos ou fora dos limites são rejeitados. Cada requisição pode executar no máximo cinco chamadas de ferramenta.

As ferramentas são somente leitura: não há SQL arbitrário, alteração de workflow, aprovação ou rejeição disponíveis ao modelo. Uma chamada sem autenticação retorna **401**; ferramenta desconhecida ou argumentos inválidos são rejeitados. A leitura de metadados segue o acesso já concedido a todos os perfis autenticados pela listagem de documentos. Os eventos `tool_invoked`, `tool_invocation_denied` e `tool_invocation_failed` são gravados em `audit_logs` sem incluir a pergunta, os argumentos de busca ou o conteúdo documental.

Para experimentar, autentique-se no Swagger e use `POST /assistant/query`. A pergunta e os metadados retornados pelas ferramentas são enviados ao provedor LLM configurado; aplique a mesma cautela de privacidade descrita na Fase 5. Se `LLM_PROVIDER=disabled`, a API retorna **503**. As respostas são informativas e não executam nem substituem uma decisão humana.

## RAG com pgvector (Fase 7)

O RAG recupera trechos relevantes dos PDFs enviados ao projeto e fornece essas evidências ao agente Agno. A resposta inclui referências ao documento, página, trecho e similaridade; o agente deve citar os marcadores `[S1]`, `[S2]` presentes na lista de fontes. Nesta entrega, o corpus contém somente PDFs enviados por `POST /documents/upload`; normas ANEEL e procedimentos internos ainda não são ingestados automaticamente.

Para o passo a passo didático de configuração, indexação, consulta e solução de problemas, consulte o [tutorial da Fase 7](data/tutorials/07-tutorial-rag-pgvector.html).

### Habilitar e escolher embeddings

O RAG fica desabilitado por padrão. Defina `RAG_ENABLED=true` no `.env` e escolha um provedor:

| Provedor | Configuração | Tratamento dos dados |
|---|---|---|
| Sentence Transformers (padrão) | `RAG_EMBEDDING_PROVIDER=sentence_transformers` | Embeddings calculados localmente pelo modelo multilíngue `paraphrase-multilingual-MiniLM-L12-v2`. A primeira inicialização com RAG habilitado baixa o modelo; Docker persiste o cache no volume `embedding_model_cache`. |
| API compatível com OpenAI | `RAG_EMBEDDING_PROVIDER=openai`, opcionalmente `RAG_EMBEDDING_BASE_URL`, e `RAG_EMBEDDING_API_KEY` ou `OPENAI_API_KEY` | Envia textos extraídos ao endpoint configurado. Verifique a política de privacidade do provedor. |

O embedding usa 384 dimensões para ambos os provedores. O modelo OpenAI padrão é `text-embedding-3-small`; `RAG_EMBEDDING_MODEL` pode selecionar um modelo compatível que aceite 384 dimensões. O endpoint deve implementar a API de embeddings compatível com OpenAI. Cada trecho registra provedor/modelo, e a busca só compara embeddings da mesma configuração. Após trocar o modelo, reindexe os PDFs para que voltem a participar da busca.

As dependências do Agno, pgvector e sentence-transformers já estão nas dependências do projeto. O serviço PostgreSQL do Compose usa uma imagem com a extensão pgvector; a migração Alembic ativa a extensão e cria a tabela e o índice vetorial. Para aplicar a nova imagem e configuração:

```bash
docker compose up -d --build postgres api
docker compose logs -f api
```

Com Uvicorn no host, atualize as dependências, aplique as migrações e use a imagem PostgreSQL configurada com pgvector. Habilitar o provedor local pode exigir rede para baixar o modelo do Hugging Face na primeira inicialização; use `HF_HOME` e um cache persistente em ambientes sem acesso à internet.

### Indexar e consultar

1. Com `RAG_ENABLED=true`, suba a API e autentique-se no Swagger. Para gerar respostas, configure também `LLM_PROVIDER=openai` ou `LLM_PROVIDER=ollama`, conforme a seção anterior; a indexação pode ser feita sem LLM.
2. Envie o PDF usando `POST /documents/upload`.
3. Indexe explicitamente com `POST /documents/{id}/index`. A API extrai texto com PyMuPDF/OCR, divide por página em trechos com sobreposição, gera embeddings e substitui os trechos anteriores do documento atomicamente.
4. Pergunte em `POST /assistant/rag`:

```json
{"question": "Quais são as condições e o prazo descritos no contrato?"}
```

A resposta traz `answer` e `sources`. Cada fonte inclui referência, título, ID do documento, página, trecho e similaridade. Se a busca não encontrar evidências acima do limite configurado, o sistema informa que não há base suficiente e não chama o LLM. O RAG não altera status nem workflow e não aprova, rejeita ou arquiva documentos.

Os eventos `rag_indexed`, `rag_index_failed`, `rag_query` e `rag_query_failed` aparecem em `audit_logs`; não incluem pergunta, conteúdo do PDF, trecho recuperado ou embedding. O endpoint exige autenticação, usa a permissão de leitura já aplicada aos documentos e compartilha as mesmas limitações de privacidade dos provedores escolhidos. A resposta é uma sugestão rastreável, não um parecer oficial, regulatório ou jurídico.

## Multiagentes com LangGraph (Fase 8)

O workflow multiagente é opcional e vem desabilitado por padrão (`MULTI_AGENT_ENABLED=false`). Quando habilitado, `POST /documents/{id}/multi-agent-analysis` valida e enfileira a execução, respondendo `202 Accepted` com o estado inicial; o grafo roda em uma tarefa de background com uma sessão de banco independente. Consulte `GET` no mesmo caminho até `status` ser `succeeded` ou `failed`. O fluxo tem quatro etapas sequenciais com saídas Pydantic estruturadas: `Classifier` sugere o tipo documental; `Extractor` identifica entidades e fatos explícitos; `Compliance` aponta lacunas documentais preliminares; e `Reviewer` gera um checklist para conferência humana.

Esse executor em background é local ao processo da API, não uma fila distribuída. Se a API parar durante a execução, o estado e as etapas concluídas permanecem no PostgreSQL; após o período de expiração (`MULTI_AGENT_RUN_STALE_SECONDS`), um novo `POST` pode retomar a execução sem repetir etapas persistidas. Reiniciar a API não cancela nem apaga um resultado concluído.

Para habilitar, configure no `.env` um provedor LLM já funcional conforme a seção [IA Generativa](#ia-generativa), e acrescente:

```dotenv
MULTI_AGENT_ENABLED=true
MULTI_AGENT_MAX_OUTPUT_TOKENS=1200
MULTI_AGENT_RUN_STALE_SECONDS=1200
```

Por exemplo, com Ollama no host e a API no Docker, mantenha `LLM_PROVIDER=ollama`, o modelo instalado em `LLM_MODEL` e `LLM_BASE_URL=http://host.docker.internal:11434/v1`. Com OpenAI, use `LLM_PROVIDER=openai`, configure `LLM_MODEL` e `OPENAI_API_KEY`. O fluxo faz quatro chamadas sequenciais ao provedor; o consumo e o tempo dependem do PDF, modelo e limites configurados. O `POST` não espera o modelo concluir, evitando manter o Swagger conectado durante a inferência. Consulte o tutorial da Fase 8 para iniciar o serviço, submeter a execução e acompanhar o estado pelo `GET`.

Reconstrua a API do Compose para carregar a configuração e as dependências; a migração de domínio é aplicada pelo startup já existente. O LangGraph cria/atualiza suas próprias tabelas de checkpoint no startup quando a fase está habilitada:

```bash
docker compose up -d --build api
docker compose logs -f api
```

Com Uvicorn no host, instale os pacotes de `requirements.txt`, aplique `python -m alembic upgrade head` e reinicie a API. A conexão persistente do LangGraph usa a mesma URL PostgreSQL da aplicação.

Uma execução exige PDF enviado e documento ainda `pending_review` no estado `PROCESSING`, `ANALYZED` ou `PENDING_REVIEW`. Os resultados validados de cada etapa são persistidos em `multi_agent_runs`; se uma etapa posterior falhar, uma nova chamada retoma pelas etapas ainda incompletas, sem repetir chamadas concluídas. Checkpoints de orquestração ficam nas tabelas gerenciadas pelo LangGraph. O texto extraído é passado em contexto de execução, não armazenado no estado/checkpoint do grafo; resultados estruturados podem conter fatos do documento e ficam persistidos para consulta.

O fluxo não altera `status`, `workflow_state` nem cria revisão. A etapa `Compliance` é uma triagem documental preliminar, não uma avaliação jurídica/regulatória; o `Reviewer` fornece itens de conferência, nunca aprova nem rejeita. A decisão permanece exclusivamente no endpoint de revisão humana. As execuções e etapas geram eventos de auditoria sem armazenar o texto do PDF ou prompts.

## Observabilidade (Fase 9)

O Compose adiciona Prometheus, Grafana e Jaeger. A API expõe `/metrics`; Prometheus coleta a cada 15 segundos e o dashboard **EnergIA - Observabilidade** é provisionado no Grafana. As interfaces estão limitadas a `127.0.0.1`: Grafana em `http://127.0.0.1:3000`, Prometheus em `http://127.0.0.1:9090` e Jaeger em `http://127.0.0.1:16686`. No Grafana, entre com `admin` e a senha definida em `GRAFANA_ADMIN_PASSWORD`.

As métricas desta entrega são:

| Métrica | O que mede |
|---|---|
| `documents_processed_total{workflow,outcome}` | Execuções de análise ou multiagentes persistidas como sucesso/falha; conta execuções, não documentos únicos |
| `analysis_duration_seconds` | Duração da solicitação de análise single-agent, incluindo extração e validação |
| `llm_requests_total{provider,operation,outcome}` | Chamadas ao provedor por operação (`analysis`, `tool_call`, `multi_agent`) e resultado da chamada |
| `multi_agent_runs_total{outcome}` | Execuções multiagentes finalizadas com sucesso ou falha |

OpenTelemetry está habilitado no Compose (`OTEL_ENABLED=true`) e envia traces por OTLP para Jaeger. Para análise, o trace inclui `document.analysis`, `pdf.extraction`, `pdf.ocr` quando aplicável, `llm.request` e `analysis.output_validation`. Para multiagentes, inclui `document.multi_agent_run` e spans por nó (`multi_agent.classifier`, `multi_agent.extractor`, `multi_agent.compliance`, `multi_agent.reviewer`), além de spans de extração, OCR, LLM e validação.

Os atributos são limitados a nomes de operação, provedor, etapa e número da página OCR. Prompts, respostas, texto extraído, IDs/títulos de documentos e mensagens de exceção não são enviados como atributos ou eventos dos spans. Labels de métricas também não contêm valores fornecidos por usuários. A instrumentação é intencionalmente focada; não inclui traces de upload, banco de dados, embeddings ou retrieval.

Para executar Uvicorn no host, use `OTEL_ENABLED=true` e `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317` no `.env`, mantendo o serviço Jaeger ativo no Compose. `OTEL_ENABLED=false` desativa exportação de traces; `/metrics` continua disponível. O scraping é local e não autenticado, portanto não exponha a porta da API ou do Prometheus à internet sem controles de rede/autenticação apropriados. Jaeger nesta configuração é para demonstração e não oferece retenção durável de traces.

O passo a passo para iniciar os serviços, abrir o dashboard e verificar traces está no [tutorial da Fase 9](data/tutorials/09-tutorial-observabilidade.html).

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

Os testes cobrem autenticação, rotação de refresh tokens, permissões por perfil, identidade do revisor, auditoria atômica, transições válidas/inválidas e concorrentes, análise versionada, hash de origem, OCR, respostas estruturadas inválidas, falhas do provedor, métricas do endpoint e proteção contra vazamento de dados em spans, tool calling, allowlist, validação/autorização/auditoria das ferramentas, indexação e busca vetorial RAG com fontes por página, ausência de evidências suficientes, fluxo multiagente com respostas mockadas, persistência por etapa, retomada sem repetir chamadas e preservação do HITL, estados terminais, proteção contra sobrescrita, persistência ao reiniciar, upload/download, filtros, uploads inválidos e OpenAPI. `requirements.txt` fixa dependências diretas; `requirements-lock.txt` registra o ambiente completo.

## CI e qualidade de entrega (Fase 10)

O GitHub Actions (`.github/workflows/ci.yml`) e o Azure Pipelines (`azure-pipelines.yml`) verificam lint com Ruff, executam a suíte usando um PostgreSQL/pgvector efêmero e constroem a imagem Docker. O GitHub workflow roda em pushes para `main`, pull requests para `main` e manualmente; o Azure pipeline deve ser conectado ao repositório no projeto Azure DevOps. As dependências de CI são instaladas pelo `requirements-lock.txt`.

Para validar localmente, inicie o PostgreSQL, instale as dependências de desenvolvimento e execute:

```bash
docker compose up -d postgres
python -m pip install -r requirements-dev.txt
ruff check .
python -m pytest
docker build --tag energia-review-hub:local .
```

O banco de CI usa credenciais descartáveis somente no serviço isolado de teste; nenhuma credencial de aplicação ou `.env` é necessária nos pipelines. Esta entrega não publica imagens, não faz deploy Azure e não altera as regras remotas da branch `main`. Configure o ambiente, conexões de serviço, secrets, aprovações e proteção de branch antes de habilitar uma implantação. O tutorial da Fase 10 descreve esses limites e os passos manuais opcionais.

## Estrutura

```text
energia-review-hub/
├── main.py
├── app/
│   ├── api/            # Rotas, autenticação e dependências por requisição
│   ├── core/           # Configuração, conexão, ciclo de vida e segurança
│   ├── domain/         # Modelos SQLAlchemy e schemas Pydantic v2
│   ├── repositories/   # Persistência de documentos, análises, workflows e auditoria
│   └── services/       # Workflow, extração, IA, LangGraph e revisão humana
├── migrations/        # Migrações Alembic
├── observability/     # Configuração do Prometheus e provisionamento Grafana
├── docker/            # Inicialização do banco de teste
├── tests/
├── .github/workflows/ # GitHub Actions para lint, testes e build Docker
├── azure-pipelines.yml
├── Dockerfile
├── docker-compose.yml
├── data/
│   └── tutorials/     # Tutorial; banco e uploads locais não são versionados
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── requirements-lock.txt
├── pyproject.toml    # Configuração do Ruff
├── pytest.ini
├── CRONOGRAMA.md
└── README.md
```

## Segurança e limitações

- OAuth2 Password Flow com JWT HS256; configure `JWT_SECRET_KEY` com pelo menos 32 caracteres aleatórios. Em produção, use gestão de segredos, rotação de chaves, TLS e um provedor OIDC (Azure AD/Keycloak) em vez do fluxo local de senha.
- Senhas são armazenadas com Argon2; refresh tokens têm rotação de uso único persistida no PostgreSQL. As contas são criadas pela CLI, sem cadastro público ou API de administração de usuários.
- `audit_logs` registra criação/upload, autenticação, rotação de token, solicitações/resultados/falhas de análise, workflow e decisões humanas. Admin e Supervisor consultam a trilha.
- A análise por IA, o RAG e o workflow multiagente são opcionais. A análise via OpenAI/Ollama gera sugestões estruturadas; o RAG em `POST /assistant/rag` recupera trechos de PDFs indexados usando pgvector e Agno; LangGraph coordena as quatro etapas do fluxo multiagente. Nenhum deles aprova nem rejeita documentos. Agno foi introduzido no RAG; as Fases 5 e 6 permanecem como entregues, sem refatoração retroativa.
- A assinatura `%PDF-` é uma verificação básica, não valida a estrutura inteira do PDF nem detecta malware. A leitura segura, antivírus e proteção de arquivos virão depois.
- PostgreSQL e uploads persistidos em volumes locais; backups devem incluir **banco e volume de arquivos juntos**. Transações protegem decisão e histórico, mas banco e sistema de arquivos não compartilham uma transação distribuída: encerramento abrupto durante upload pode deixar um arquivo órfão.
- As migrações são executadas automaticamente no startup do container da API. Para executar a aplicação fora do Compose, configure `DATABASE_URL`, aplique `alembic upgrade head` e então inicie o Uvicorn.
- OpenTelemetry, Prometheus, Grafana e Jaeger estão configurados para demonstração local. O endpoint `/metrics` não exige autenticação e os traces não têm retenção durável nesta configuração. Antes de implantação compartilhada, aplique controles de acesso, retenção, alertas e monitoramento da própria infraestrutura. CI verifica lint, testes e build; deploy e proteção remota de branch não foram habilitados nesta entrega.
