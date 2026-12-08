from contextlib import asynccontextmanager
from fastapi import FastAPI
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg_pool import ConnectionPool
from sqlalchemy.engine import make_url
from app.api.assistant_routes import router as assistant_router
from app.api.auth_routes import router as auth_router
from app.api.routes import router
from app.core.config import Settings
from app.core.database import build_database
from app.core.security import validate_jwt_secret
from app.services.llm_provider import build_llm_provider
from app.services.rag_provider import (
    AgnoEmbeddingProvider,
    AgnoRagAnswerProvider,
    build_embedding_provider,
    build_rag_answer_provider,
)
from app.services.multi_agent_graph import build_multi_agent_graph
from app.services.observability import configure_tracing, metrics_asgi_app


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        validate_jwt_secret(
            config.jwt_secret_key.get_secret_value() if config.jwt_secret_key else None
        )
        config.upload_dir.mkdir(parents=True, exist_ok=True)
        engine, session_factory = build_database(config.database_url)
        provider = None
        embedding_provider: AgnoEmbeddingProvider | None = None
        checkpoint_pool: ConnectionPool | None = None
        tracing_provider = None
        app.state.settings = config
        app.state.session_factory = session_factory
        app.state.multi_agent_graph = None
        app.state.tracing_provider = None
        try:
            if config.otel_enabled:
                tracing_provider = configure_tracing(
                    config.otel_exporter_otlp_endpoint,
                    config.otel_service_name,
                )
                app.state.tracing_provider = tracing_provider
            provider = build_llm_provider(config)
            if config.rag_enabled:
                embedding_provider = build_embedding_provider(config)
            if config.multi_agent_enabled:
                if provider is None:
                    raise ValueError(
                        "LLM_PROVIDER must be configured for the multi-agent workflow."
                    )
                checkpoint_url = make_url(config.database_url).set(
                    drivername="postgresql"
                )
                checkpoint_pool = ConnectionPool(
                    conninfo=checkpoint_url.render_as_string(hide_password=False),
                    min_size=1,
                    max_size=4,
                    kwargs={"autocommit": True, "prepare_threshold": 0},
                    open=False,
                )
                checkpoint_pool.open(wait=True)
                checkpointer = PostgresSaver(checkpoint_pool)
                checkpointer.setup()
                app.state.multi_agent_graph = build_multi_agent_graph(
                    provider,
                    checkpointer,
                    config.multi_agent_max_output_tokens,
                )
            answer_provider: AgnoRagAnswerProvider | None = (
                build_rag_answer_provider(provider) if config.rag_enabled else None
            )
            app.state.llm_provider = provider
            app.state.rag_embedding_provider = embedding_provider
            app.state.rag_answer_provider = answer_provider
            yield
        finally:
            if embedding_provider is not None:
                embedding_provider.close()
            if checkpoint_pool is not None:
                checkpoint_pool.close()
            if provider is not None:
                provider.close()
            if tracing_provider is not None:
                tracing_provider.shutdown()
            engine.dispose()

    app = FastAPI(
        title="EnergIA Document Review Hub", version="0.1.0",
        description=(
            "Hub local de documentos com análise generativa estruturada como sugestão "
            "e revisão humana explícita."
        ),
        lifespan=lifespan,
    )
    app.mount("/metrics", metrics_asgi_app(), name="metrics")
    app.include_router(router)
    app.include_router(assistant_router)
    app.include_router(auth_router)

    @app.get("/health", tags=["Saúde"])
    def health():
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
