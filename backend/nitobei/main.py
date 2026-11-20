import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import OperationalError as PsycopgOperationalError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError, TimeoutError as PoolTimeoutError

from nitobei.database import create_database_engine
from nitobei.documents import router as documents_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.database_engine = create_database_engine()
    try:
        yield
    finally:
        app.state.database_engine.dispose()


app = FastAPI(title="Nitobei API", lifespan=lifespan)
app.include_router(documents_router)


@app.exception_handler(PoolTimeoutError)
@app.exception_handler(DBAPIError)
async def database_error_response(request: Request, error: Exception) -> JSONResponse:
    unavailable = isinstance(error, PoolTimeoutError)
    if isinstance(error, DBAPIError):
        sqlstate = getattr(error.orig, "sqlstate", None)
        unavailable = (
            error.connection_invalidated
            or (sqlstate is not None and sqlstate.startswith("08"))
            or sqlstate in {"57P01", "57P02", "57P03", "53300", "28P01", "28000", "3D000"}
            or (sqlstate is None and isinstance(error.orig, PsycopgOperationalError))
        )
    if unavailable:
        logger.warning("Database connection unavailable")
        return JSONResponse(status_code=503, content={"detail": "Database unavailable"})
    logger.error("Database operation failed")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "nitobei",
    }


@app.get("/ready", responses={503: {"description": "Database unavailable"}})
def ready(request: Request) -> JSONResponse:
    try:
        with request.app.state.database_engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError:
        # Never include connection settings or exception details in logs/responses.
        logger.warning("Database readiness check failed")
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "database": "unavailable"},
        )
    return JSONResponse(content={"status": "ok", "database": "ok"})
