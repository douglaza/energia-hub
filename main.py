from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.api.auth_routes import router as auth_router
from app.api.routes import router
from app.core.config import Settings
from app.core.database import build_database
from app.core.security import validate_jwt_secret


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        validate_jwt_secret(
            config.jwt_secret_key.get_secret_value() if config.jwt_secret_key else None
        )
        config.upload_dir.mkdir(parents=True, exist_ok=True)
        engine, session_factory = build_database(config.database_url)
        app.state.settings = config
        app.state.session_factory = session_factory
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        title="EnergIA Document Review Hub", version="0.1.0",
        description="MVP local de cadastro documental e revisão humana explícita. Sem análise por IA nesta fase.",
        lifespan=lifespan,
    )
    app.include_router(router)
    app.include_router(auth_router)

    @app.get("/health", tags=["Saúde"])
    def health():
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
