from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.routing import Route

from .api import router as api_router
from .config import get_settings
from .database import Base, SessionLocal, engine
from .mcp_server import mcp, mcp_app
from .rules import RuleError
from .seed import seed_if_empty

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seeded = seed_if_empty(db)
        if seeded:
            print(f"Auto-seeded {seeded['restaurants']} restaurants and {seeded['dishes']} dishes.")
    # The MCP session manager must run for the lifetime of the app.
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce API", version="1.0.0", lifespan=lifespan)

origins = settings.cors_origin_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RuleError)
async def rule_error_handler(request: Request, exc: RuleError):
    return JSONResponse(status_code=exc.status, content={"detail": {"code": exc.code, "message": exc.message}})


app.include_router(api_router)
# Serve the MCP ASGI app at the exact path /mcp (no trailing-slash redirect).
app.router.routes.append(Route("/mcp", endpoint=mcp_app, methods=["GET", "POST", "DELETE"]))
app.router.routes.append(Route("/.well-known/oauth-protected-resource", endpoint=mcp_app, methods=["GET"]))


@app.get("/api/health")
def health():
    return {"status": "ok"}
