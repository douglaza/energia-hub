# Cronograma — EnergIA Document Review Hub

Estimativa para uma pessoa, com dedicação diária de aproximadamente 4–6 horas. São **dias úteis de desenvolvimento**, não datas ou promessas. Total indicativo: **21–32 dias** (cerca de 4–7 semanas). Integrações, aprendizado e provisionamento podem ampliar os prazos.

## Fase 1 — MVP local: 2–3 dias

**Entregue neste pacote:** FastAPI, Pydantic v2, separação em camadas, SQLite, cadastro/lista/consulta, upload e download de PDF, aprovação/rejeição humana, histórico e testes.

Aceite: enviar PDF → conferir manualmente → decidir → consultar histórico → reiniciar e confirmar persistência. Todo novo documento começa pendente. Não existe endpoint de análise automática.

## Fase 2 — Persistência e segurança: 3–4 dias

Migrar para PostgreSQL com Alembic; criar backups e estratégia de armazenamento; integrar OAuth2/OIDC com um provedor de identidade e implementar RBAC para Admin, Analista e Supervisor. Identidade do revisor passa a vir da sessão, nunca do corpo da requisição. Definir permissões e política de reabertura/versionamento antes de codificar.

Aceite: migrações reproduzíveis, restauração de backup verificada, acessos negados testados, auditoria com identidade verificada. **Nenhuma fase de IA começa antes desse aceite.**

## Fase 3 — Preparação documental: 2–3 dias

Leitura de PDF com biblioteca consolidada, OCR quando necessário, extração de texto e divisão em trechos. Definir limites, validação mais completa de PDFs, proteção contra arquivos maliciosos, consentimento e retenção.

Aceite: PDFs textuais e digitalizados com origem e página preservadas; falhas legíveis e processamento repetido sem duplicação. Trabalhar com dados públicos ou sintéticos primeiro.

## Fase 4 — Extração por IA e HITL ampliado: 3–4 dias

Integrar um provedor de LLM configurável, saídas estruturadas validadas por Pydantic e análise versionada. Extrair campos e riscos como sugestões, sem alterar a decisão humana. Registrar falhas e preservar entradas; não apresentar confiança inventada.

Aceite: análise validada e vinculada ao documento; status continua pendente até decisão humana; respostas inválidas, recusas e falhas do provedor são testadas.

## Fase 5 — RAG clássico: 3–4 dias

Criar base de normas/procedimentos autorizados, chunking, embeddings e pgvector. Guardar provedor/modelo/dimensão/versionamento dos vetores; recuperar evidências por similaridade e citar fonte/página. Definir política de atualização da base.

Aceite: perguntas avaliadas em um conjunto fixo; evidências rastreáveis; o sistema declara quando não encontra base suficiente. Nenhuma consulta regulatória é tratada como parecer oficial.

## Fase 6 — Tool calling: 2–3 dias

Adicionar consultas restritas, como contratos por vencimento; validar argumentos, aplicar permissões do usuário e registrar chamadas. Não permitir SQL arbitrário ou aprovações por ferramenta.

Aceite: consulta estruturada recupera resultados reais; ferramentas não acessam documentos sem permissão e não tomam decisões humanas.

## Fase 7 — Workflow multiagentes: 2–3 dias

Usar um orquestrador consolidado para classificação, extração, compliance e checklist de revisão. Definir contratos entre etapas, idempotência, estado durável e retomada de falhas. Introduzir agentes somente se melhorarem um fluxo já testado.

Aceite: cada etapa é rastreável, falhas podem ser retomadas sem duplicar análises e o checklist final exige aprovação humana.

## Fase 8 — Observabilidade e entrega: 4–5 dias

OpenTelemetry, métricas Prometheus e painéis; Docker e pipeline Azure DevOps para lint, testes e imagem, com implantação condicionada a segredos e ambiente disponíveis. Não registrar conteúdo sensível em traces/logs.

Métricas candidatas: documentos processados, latência de análise, tempo de revisão humana, chamadas LLM e falhas por etapa. Definir unidades, rótulos de baixa cardinalidade e metas depois de obter uma linha de base.

Aceite: trace de ponta a ponta, teste de falha de provedor, dashboards com dados reais, pipeline executado e restauração testada. A entrega não deve ser chamada de produção antes de uma revisão de segurança.

## Dependências e decisões pendentes para as fases futuras

- Credenciais e custos do provedor de IA e do provedor OIDC.
- Ambiente PostgreSQL, armazenamento e acesso ao Azure DevOps.
- Base documental com autorização de uso e política de retenção.
- Matriz de permissões e critérios de aprovação definidos pelo responsável do negócio.

Essas dependências não impedem o MVP local. Não foram implementadas nem simuladas neste pacote.
