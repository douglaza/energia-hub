# Roadmap — EnergIA Document Review Hub

Este roadmap prioriza fundamentos de engenharia antes de IA: persistência, segurança, governança e workflow. As estimativas mantidas são referências anteriores em dias úteis de desenvolvimento para uma pessoa, não datas ou compromissos. Fases sem estimativa equivalente não recebem prazo inventado; o total deve ser recalculado quando o escopo for detalhado.

**Estratégia de agentes:** as Fases 5 e 6 foram concluídas sem Agno e permanecem como entregues. A adoção do Agno começa na Fase 7 para embeddings e respostas RAG; não há refatoração retroativa dessas fases. A Fase 8 usa LangGraph para explicitar estado, decisões e retomada dos fluxos multiagentes.

## Fase 1 — MVP local [concluída]

**Objetivo:** disponibilizar o fluxo básico de cadastro e revisão humana de documentos.

**Entregue:** API FastAPI com validação Pydantic, cadastro/listagem/consulta, upload e download de PDF, aprovação ou rejeição explícita e histórico de revisão.

**Aceite:** enviar PDF, conferir manualmente, registrar uma decisão humana, consultar o histórico e confirmar persistência após reiniciar. Todo documento nasce pendente; não há aprovação automática.

## Fase 2 — Persistência Corporativa + Docker [concluída]

**Objetivo:** substituir a persistência SQLite do MVP por PostgreSQL e estabelecer uma base reproduzível para evoluir o schema.

**Implementado:**

- PostgreSQL com psycopg como banco exclusivo.
- Alembic com migração inicial e evolução versionada do schema.
- Docker Compose com os serviços `api` e `postgres`, healthcheck e volumes persistentes.
- API executando `alembic upgrade head` antes de iniciar.
- Repository Pattern validado com PostgreSQL; testes de integração também usam um banco PostgreSQL dedicado.

**Demonstra:** PostgreSQL, Alembic, Docker, persistência corporativa e evolução de schema.

**Aceite:** migração reproduzível em banco vazio; API e banco sobem pelo Compose; consultas, uploads e decisões concorrentes funcionam em PostgreSQL.

## Fase 3 — Segurança e Governança [concluída]

**Objetivo:** proteger os endpoints e tornar a identidade, autorização e trilha de auditoria verificáveis antes de adicionar IA.

**Entregue:**

- OAuth2 Password Flow e JWT HS256 nos endpoints `/login` e `/refresh`; access token de 15 minutos e refresh token de 7 dias com rotação de uso único persistida.
- Hash de senhas com Argon2 e criação de contas por CLI, sem cadastro público.
- RBAC: Admin tem acesso completo; Supervisor consulta documentos, decide revisões e consulta auditoria; Analista cadastra/consulta documentos sem poder decidir.
- Tabela `audit_logs` com eventos de criação/upload, autenticação, rotação de refresh token e decisões de revisão.
- Reviewer derivado da identidade autenticada; decisão humana e evento de auditoria gravados na mesma transação.
- Consulta paginada de auditoria restrita a Admin e Supervisor.

**Demonstra:** OAuth2, JWT, RBAC, segurança, governança e auditoria.

**Aceite:** identidade do revisor derivada da sessão autenticada; permissões por perfil testadas; eventos de auditoria consultáveis e sem conteúdo sensível desnecessário. Eventos de análise serão adicionados na fase que implementar análise.

## Fase 4 — Workflow Corporativo (State Machine) [concluída]

**Objetivo:** explicitar estados e transições válidas do processamento e da revisão.

**Entregue:**

- Campo `workflow_state` independente de `status`, API de transição e filtro na listagem.
- Estados `NEW → PROCESSING → ANALYZED → PENDING_REVIEW → APPROVED → ARCHIVED`; `REJECTED` é resultado alternativo da revisão.
- Transições sequenciais e condicionais: sem saltos ou regressões; `REJECTED` e `ARCHIVED` são terminais.
- Somente a revisão humana explícita muda `PENDING_REVIEW` para `APPROVED` ou `REJECTED`; somente Admin/Supervisor arquivam.
- Evento de auditoria `workflow_transitioned` grava estado anterior e destino na mesma transação da mudança.
- Migração Alembic preenche documentos existentes a partir do status atual; documentos novos começam com status `pending_review` e workflow `NEW`.
- Testes para fluxo válido, estados inválidos/terminais, permissões e transições concorrentes.

**Nota de modelagem:** manter o estado do workflow separado da decisão humana do documento. O documento continua nascendo com status `pending_review`; `NEW` representa o estado inicial do processo, não uma aprovação nem substituição desse status. Somente uma decisão humana explícita pode aprovar ou rejeitar.

**Demonstra:** Domain-Driven Design, workflow corporativo, State Machine e regras de negócio.

**Aceite:** transições inválidas recusadas; histórico preservado; nenhuma etapa automatizada aprova documentos.

## Fase 5 — IA Generativa (Single Agent) [concluída]

**Objetivo:** produzir sugestões estruturadas a partir de documentos, mantendo a decisão com a pessoa revisora.

**Implementado:**

- Extração de texto com PyMuPDF e OCR Tesseract para páginas sem texto suficiente.
- Provedor configurável: OpenAI ou endpoint compatível com a API OpenAI, como Ollama. LangGraph não foi incluído.
- Agno não foi usado nesta entrega; sua adoção fica planejada para RAG na Fase 7, sem reescrever a análise já entregue.
- `POST /documents/{id}/analysis` orquestra extração, geração e validação; após resultado válido, avança `PROCESSING` para `ANALYZED`.
- `GET /documents/{id}/analyses` consulta versões, falhas e proveniência.
- O schema Pydantic valida os campos abaixo; `supplier` e `value` podem ser `null` quando não encontrados:

```python
class AnalysisResult(BaseModel):
    document_type: str
    supplier: str | None
    value: float | None
    risks: list[str]
```

- Persistência versionada registra SHA-256 do PDF, provedor/modelo, extração, páginas OCR e erros sanitizados.
- Sugestões não atualizam `status`: o documento continua `pending_review`; aprovação/rejeição exige revisão humana.

**Estimativas anteriores preservadas:** 2–3 dias para preparação documental e 3–4 dias para extração por IA e saída estruturada.

**Demonstra:** OpenAI, Ollama, Structured Output, Pydantic aplicado à IA e processamento documental.

**Aceite atendido:** saída validada e ligada ao hash/versão do documento; PDFs textuais e digitalizados tratados; falhas e respostas inválidas cobertas por testes; documento permanece pendente até decisão humana.

## Fase 6 — Tool Calling [concluída]

**Objetivo:** permitir que o modelo solicite operações reais e limitadas do backend.

**Entregue:**

- `POST /assistant/query` recebe uma pergunta autenticada e executa o ciclo LLM → ferramenta → PostgreSQL → resposta.
- Ferramentas read-only `search_documents`, `search_contracts` e `get_pending_reviews`, com argumentos validados por Pydantic e limite de 20 resultados.
- Agno não foi usado nesta entrega; Tool Calling permanece implementado pelo cliente OpenAI-compatible existente. Sua introdução ocorre na Fase 7, sem refatoração retroativa.
- As três ferramentas respeitam o acesso de leitura já concedido a todos os perfis autenticados; decisões de revisão continuam restritas a Admin/Supervisor.
- Allowlist de funções, limite de cinco invocações por pergunta e consultas SQLAlchemy parametrizadas no repositório; nenhum SQL arbitrário.
- Auditoria de chamadas bem-sucedidas, negadas e falhas em `audit_logs`, sem registrar pergunta, argumentos nem conteúdo documental.
- Não existe ferramenta para alterar workflow ou aprovar/rejeitar; a decisão continua humana.

**Fluxo:** pergunta → LLM → ferramenta autorizada → PostgreSQL → resposta.

**Demonstra:** Tool Calling e integração entre LLM e backend.

**Aceite atendido:** consultas estruturadas retornam metadados autorizados; argumentos inválidos e tentativas sem permissão são negados e auditados; ferramentas não alteram dados nem tomam decisões humanas. Testes cobrem o fluxo, autorização, auditoria, argumentos inválidos e ausência de ferramentas de escrita.

## Fase 7 — RAG com pgvector [concluída]:

**Objetivo:** fundamentar respostas em evidências recuperáveis e rastreáveis.

**Implementar:** indexação explícita dos PDFs enviados; extração com PyMuPDF/OCR; chunking por página; embeddings configuráveis entre sentence-transformers local e API compatível com OpenAI; armazenamento e busca vetorial pgvector no Repository Pattern; Agno para gerar respostas baseadas no contexto recuperado. Normas ANEEL e procedimentos internos entram somente quando forem fornecidos e incorporados ao fluxo de ingestão.

**Fluxo:** PDF enviado → chunks com página/hash → embeddings Agno → pgvector → busca semântica no repositório → evidências → agente Agno → resposta citada.

**Demonstra:** Agno, RAG, embeddings, pgvector, busca semântica e grounding.

**Aceite:** documentos são indexados de forma idempotente; resultados apontam documento, página e trecho; testes verificam recuperação em conjunto fixo e resposta sem evidência; embeddings/configuração são consistentes; nenhuma resposta é apresentada como parecer oficial ou decisão de revisão.

## Fase 8 — Multiagentes (LangGraph) [concluída]:

**Objetivo:** orquestrar etapas especializadas somente depois que os fluxos single-agent, tool calling e RAG estiverem testados.

**Entregue:**

- `POST /documents/{id}/multi-agent-analysis` enfileira e responde `202 Accepted`; a tarefa de background executa ou retoma quatro etapas sequenciais LangGraph com sessão própria. O `GET` no mesmo caminho acompanha status e resultado terminal.
- `Classifier`, `Extractor`, `Compliance` e `Reviewer` usam contratos Pydantic/JSON estruturados. A triagem de Compliance é documental e preliminar; o checklist do Reviewer serve à conferência humana.
- `MULTI_AGENT_ENABLED=false` por padrão. Quando habilitado, o startup configura LangGraph com `PostgresSaver`; o provedor OpenAI-compatible existente é reutilizado para as quatro chamadas.
- Alembic cria `multi_agent_runs` para estado de domínio, resultados por etapa, hash da origem, etapa atual e falhas. Os checkpoints do LangGraph ficam em tabelas próprias gerenciadas pelo `PostgresSaver`.
- A retomada reutiliza resultados persistidos e não repete etapas concluídas. Texto extraído é passado em contexto de runtime, não persistido no estado/checkpoint.
- A execução é local ao processo da API, sem broker/fila distribuída. Se interrompida por reinício, persiste no PostgreSQL e pode ser retomada após expirar o bloqueio.
- Execuções e etapas são auditadas sem gravar texto do PDF ou prompts. Nenhuma etapa muda status/workflow ou registra aprovação/rejeição.

**Demonstra:** agentes e orquestração de fluxos complexos.

**Aceite atendido:** etapas e falhas são consultáveis/auditáveis; os testes de integração verificam saídas estruturadas, idempotência, retomada sem repetir chamadas concluídas e preservação do workflow/revisão humana. O checklist final exige conferência humana; aprovação/rejeição continuam exclusivas da revisão explícita.

## Fase 9 — Observabilidade (MVP) [concluída]

**Objetivo:** tornar visíveis métricas de processamento e traces dos fluxos de IA sem expor conteúdo documental sensível.

**Escopo entregue para a demonstração:**

- Prometheus coleta `/metrics`, exposto pela API, com `documents_processed_total{workflow,outcome}`, `analysis_duration_seconds`, `llm_requests_total{provider,operation,outcome}` e `multi_agent_runs_total{outcome}`.
- OpenTelemetry exporta traces OTLP para Jaeger nos fluxos de análise e multiagentes; spans cobrem extração, OCR quando aplicável, chamadas LLM, validação de saída e os quatro nós do LangGraph.
- Docker Compose inicia Prometheus, Grafana e Jaeger com portas publicadas somente em loopback; datasource e dashboard Grafana são provisionados.
- Labels de métricas têm valores operacionais limitados; traces não incluem conteúdo do PDF, prompts, respostas, identificadores/títulos documentais ou mensagens completas de exceção.
- Instrumentação não cobre upload, consultas PostgreSQL, embeddings, retrieval, revisão humana nem observabilidade de infraestrutura; não é uma configuração pronta para produção.

**Demonstra:** métricas Prometheus, dashboard Grafana, tracing distribuído OpenTelemetry/OTLP e visualização de execução multiagente no Jaeger.

**Aceite atendido no escopo MVP:** painel apresenta as quatro métricas; traces permitem acompanhar os caminhos de análise e multiagentes e visualizar erros sem exportar entrada/resposta documental. `/metrics` permanece limitado à configuração local, sem autenticação; antes de uso compartilhado, precisa de controles de acesso, retenção e alertas.

## Fase 10 — DevOps e CI/CD [CI implementado; fase parcial]

**Objetivo:** automatizar verificações e entrega com controles de qualidade.

**Entregue nesta etapa:**

- GitHub Actions (`.github/workflows/ci.yml`): Ruff → testes PostgreSQL/pgvector → build Docker, em PRs para `main`, pushes em `main` e execução manual.
- `azure-pipelines.yml`: Ruff → testes PostgreSQL/pgvector → build Docker.
- Dependência Ruff fixada e regras de lint em `pyproject.toml`; dependência incluída no lockfile.
- Tutorial didático de CI e orientações para habilitar políticas/deploy depois que houver infraestrutura.

**Fora do escopo atual, conforme configuração escolhida:**

- Deploy Azure não foi adicionado nem executado: o destino escolhido foi somente CI/build. Não há service connection, registro de container, ambiente ou secrets de deploy configurados.
- A proteção remota da branch `main` não foi alterada. O tutorial descreve como exigir PR e o check `CI / quality`; a branch permanece sem proteção até habilitação explícita nas configurações do GitHub.
- O pipeline Azure está versionado, mas precisa ser conectado ao projeto Azure DevOps e executado nele.

**Demonstra:** Azure DevOps, CI/CD e qualidade de entrega.

**Estimativa:** a estimativa anterior de 4–5 dias era conjunta para observabilidade e entrega. A Fase 9 foi reduzida a um MVP demonstrável; não há estimativa independente revisada para esta fase.

**Aceite parcial validado localmente:** Ruff, os 76 testes e Docker build passaram. A execução real dos workflows hospedados depende de subir as alterações. A Fase 10 só estará completa após executar os pipelines remotos com sucesso e decidir/habilitar deploy e políticas de branch; antes de produção, também é necessária revisão de segurança.

## Ordem final recomendada

1. ✅ Fase 1 — MVP
2. ✅ Fase 2 — PostgreSQL + Alembic + Docker
3. ✅ Fase 3 — OAuth2 + JWT + RBAC + Auditoria
4. ✅ Fase 4 — Workflow Corporativo (State Machine)
5. ✅ Fase 5 — IA Generativa (Structured Output)
6. ✅ Fase 6 — Tool Calling
7. ✅ Fase 7 — RAG com pgvector
8. ✅ Fase 8 — Multiagentes (LangGraph)
9. ✅ Fase 9 — Observabilidade (MVP)
10. 🟡 Fase 10 — CI implementado; deploy e proteção de branch pendentes

## Dependências e decisões pendentes

- Integrar provedor OIDC (Azure AD ou Keycloak) e gestão corporativa de chaves antes de produção.
- Definir retenção e exportação dos eventos de auditoria com responsáveis do negócio.
- Selecionar provedor LLM, limites de custo e política de tratamento de dados.
- Obter documentos autorizados para avaliação e definir retenção.
- Configurar ambiente de deploy, secrets e acesso ao Azure DevOps.

Segurança, governança e workflow precedem qualquer fase de IA. Nenhuma automação substitui a decisão humana de revisão.
