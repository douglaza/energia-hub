from contextlib import asynccontextmanager
from fastapi import FastAPI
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
        app.state.settings = config
        app.state.session_factory = session_factory
        try:
            provider = build_llm_provider(config)
            if config.rag_enabled:
                embedding_provider = build_embedding_provider(config)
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
            if provider is not None:
                provider.close()
            engine.dispose()

    app = FastAPI(
        title="EnergIA Document Review Hub", version="0.1.0",
        description=(
            "Hub local de documentos com análise generativa estruturada como sugestão "
            "e revisão humana explícita."
        ),
        lifespan=lifespan,
    )
    app.include_router(router)
    app.include_router(assistant_router)
    app.include_router(auth_router)

    @app.get("/health", tags=["Saúde"])
    def health():
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
