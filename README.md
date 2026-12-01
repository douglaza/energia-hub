# EnergIA Document Review Hub — MVP Python

Plataforma local para cadastrar contratos, laudos técnicos, ordens de serviço, pareceres regulatórios e solicitações de clientes do setor elétrico. **A pessoa decide: nenhum documento é aprovado automaticamente.**

Este pacote é independente do aplicativo Lovable. Execute-o no seu computador. Python 3.11+; verificado com Python 3.13. SQLite e arquivos locais dão persistência ao MVP. Não existe integração com a Energisa, Cemig ou ANEEL; os nomes nos exemplos são ilustrativos.

## Documentação complementar

- [Tutorial didático da Fase 1 - MVP local](data/tutorials/01-tutorial-mvp-local.html): visão geral da arquitetura e das tecnologias, com exemplos para iniciantes.
- [Contexto do projeto](CONTEXT.md): responsabilidades dos componentes, invariantes e orientações para futuras mudanças.

## Execução rápida

Extraia o ZIP, abra um terminal na pasta `energia-review-hub` e execute:

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell, use em vez da linha acima:
# .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Abra **http://127.0.0.1:8000/docs** para operar a API pelo Swagger, ou `/redoc` para ler a documentação. `GET /health` verifica se o processo responde.

Opcional: copie `.env.example` para `.env` para configurar banco, diretório e tamanho máximo de upload. Caminhos relativos partem da pasta em que você inicia o comando. O padrão permite PDFs de até **10 MiB (10.485.760 bytes)**. Os diretórios e as tabelas são criados na inicialização, sem dados fictícios. Execute a partir da raiz do pacote.

## Fluxo de ponta a ponta pelo Swagger

1. Em `POST /documents/upload`, clique em **Try it out**, informe título, selecione tipo e um PDF; clique em **Execute**. Anote o `id` retornado. O status será `pending_review`.
2. Em `GET /documents/{document_id}/file`, consulte o arquivo enviado e confira o conteúdo manualmente.
3. Em `POST /documents/{document_id}/review`, envie o `id` e esta decisão:

```json
{
  "approved": true,
  "reviewer": "Analista local",
  "comments": "Conferência manual concluída."
}
```

4. Consulte `GET /documents/{document_id}` e `GET /documents/{document_id}/reviews`: o documento fica `approved` e a decisão está registrada com data UTC, responsável declarado e comentários.
5. Pare e inicie o processo novamente: documento, arquivo e histórico permanecem.

Para rejeitar, envie `"approved": false`: status `rejected`. A decisão é definitiva neste MVP; uma segunda tentativa retorna **409**, sem sobrescrever o histórico. Reabertura/versionamento serão uma evolução posterior.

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
| POST | `/documents` | Cadastro de metadados; 201 |
| POST | `/documents/upload` | Upload multipart de PDF; 201 |
| GET | `/documents` | Lista, filtro `status`, `offset` e `limit` (1–100) |
| GET | `/documents/{id}` | Consulta individual |
| GET | `/documents/{id}/file` | Download do PDF |
| POST | `/documents/{id}/review` | Aprovação/rejeição explícita |
| GET | `/documents/{id}/reviews` | Histórico da decisão |

Erros: **404** documento/arquivo inexistente, **409** decisão já registrada, **413** upload acima do limite, **415** extensão/assinatura inadequada, **422** dados inválidos ou arquivo vazio. Falhas inesperadas de infraestrutura retornam 500 e devem ser diagnosticadas no terminal. Não há retentativa automática.

## Testes

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

Os testes usam banco e arquivos temporários isolados. Cobrem HITL, validação estrita do booleano, rejeição, proteção contra sobrescrita e decisões concorrentes, persistência ao reiniciar, upload/download, filtros, ausência de arquivos órfãos em uploads inválidos e documentação OpenAPI.

`requirements.txt` fixa dependências diretas; `requirements-lock.txt` registra o ambiente completo efetivamente testado. Para reproduzir esse ambiente: `python -m pip install -r requirements-lock.txt`.

## Estrutura

```text
energia-review-hub/
├── main.py
├── app/
│   ├── api/            # Rotas e dependências por requisição
│   ├── core/           # Configuração, conexão e ciclo de vida
│   ├── domain/         # Modelos SQLAlchemy e schemas Pydantic v2
│   ├── repositories/   # Consultas e transação da revisão
│   └── services/       # Cadastro, consulta e decisão humana
├── tests/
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

## Limitações deliberadas

- **Uso local apenas, sem autenticação.** `reviewer` é um nome declarado, não uma identidade verificada. Não publique, não exponha na rede e não use documentos sensíveis até implementar autenticação, autorização e política de acesso.
- Sem IA, OCR, extração, RAG, embeddings, tool calling ou agentes. O MVP **não faz análise automática nem avaliação regulatória**; só organiza o documento e registra a decisão humana.
- A assinatura `%PDF-` é uma verificação básica, não valida a estrutura inteira do PDF nem detecta malware. A leitura segura, antivírus e proteção de arquivos virão depois.
- SQLite e armazenamento local; backups devem incluir **banco e diretório de arquivos juntos**. Transações protegem decisão e histórico, mas banco e sistema de arquivos não compartilham uma transação distribuída: encerramento abrupto durante upload pode deixar um arquivo órfão.
- Sem Alembic: `create_all` cria tabelas, não migra esquemas existentes. Evolução de esquema exige migrações na fase 2.
- Sem RBAC/OAuth2/OIDC, Prometheus, OpenTelemetry, Docker, CI/CD ou Azure Pipeline nesta entrega. Consulte o cronograma para a ordem de implementação.

## O que demonstrar na entrevista

Pydantic valida entradas, restringe tipos e gera JSON Schema/OpenAPI; FastAPI expõe contratos HTTP e Swagger; SQLAlchemy persiste entidades; a decisão humana atualiza status e histórico na mesma transação. O sistema não confunde organização documental com análise por IA, e não apresenta identidade declarada como autenticação.
