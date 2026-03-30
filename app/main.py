from fastapi import FastAPI

from app.core.config import get_settings
from app.core.deps import lifespan_dependency
from app.routers import health_router, strategy_router, trading_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, lifespan=lifespan_dependency)
    app.include_router(health_router.get_router(), prefix=settings.api_prefix)
    app.include_router(strategy_router.get_router(), prefix=settings.api_prefix)
    app.include_router(trading_router.get_router(), prefix=settings.api_prefix)
    return app


app = create_app()
