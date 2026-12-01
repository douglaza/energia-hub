from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.api.routes import router
from app.core.config import Settings
from app.core.database import Base, build_database
from app.domain import models  # Register tables before create_all.


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config.upload_dir.mkdir(parents=True, exist_ok=True)
        engine, session_factory = build_database(config.database_url)
        Base.metadata.create_all(engine)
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

    @app.get("/health", tags=["Saúde"])
    def health():
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
