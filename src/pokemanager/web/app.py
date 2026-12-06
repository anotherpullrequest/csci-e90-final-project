"""FastAPI app factory. `asgi` is built lazily so importing this module needs no env vars."""
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from pokemanager.config import Settings
from pokemanager.web.history_cache import HistoryCache

TEMPLATES_DIR = Path(__file__).parent / "templates"


def money(cents: int | None) -> str:
    if cents is None:
        return "—"
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


def create_app(settings: Settings, deps) -> FastAPI:
    from pokemanager.web import (
        auth,
        routes_about,
        routes_actions,
        routes_admin,
        routes_admin_actions,
        routes_architecture,
        routes_charts,
        routes_chat,
        routes_collection,
        routes_home,
        routes_live,
        routes_market,
        routes_upload,
    )

    app = FastAPI(title="PokeManager", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings, app.state.deps = settings, deps
    app.state.history = HistoryCache(deps.repos.price_history)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.filters["money"] = money
    templates.env.filters["datetime"] = lambda ts: datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")
    from pokemanager.web.routes_home import ago
    templates.env.filters["ago"] = ago
    templates.env.globals["pending_count"] = lambda: routes_admin.pending_count(deps)
    app.state.templates = templates
    # Starlette's session cookie only carries the OIDC state/PKCE verifier during login.
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret, session_cookie="pm_oidc",
                       same_site="lax", https_only=settings.base_url.startswith("https://"), max_age=600)
    app.state.oauth = auth.build_oauth(settings)
    app.include_router(auth.router)
    app.include_router(routes_collection.router)
    app.include_router(routes_upload.router)
    app.include_router(routes_charts.router)
    app.include_router(routes_chat.router)
    app.include_router(routes_actions.router)
    app.include_router(routes_admin.router)
    app.include_router(routes_admin_actions.router)
    app.include_router(routes_home.router)
    app.include_router(routes_architecture.router)
    app.include_router(routes_live.router)
    app.include_router(routes_about.router)
    app.include_router(routes_market.router)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    return app


def warm_history(app: FastAPI) -> threading.Thread:
    """Read every owned card's price history once, off the request path, so the first chart isn't the slow one."""
    def run():
        try:
            n = app.state.history.warm(app.state.deps.repos.inventory.all_card_ids())
            print(json.dumps({"history_warm": n}))
        except Exception as exc:  # noqa: BLE001 - warming is best effort; requests load what they need
            print(json.dumps({"history_warm_failed": type(exc).__name__}))
    t = threading.Thread(target=run, name="history-warm", daemon=True)
    t.start()
    return t


def __getattr__(name: str):
    if name == "asgi":
        from pokemanager.pipeline.steps import Deps

        global asgi
        asgi = create_app(Settings.from_env(), Deps.from_env())
        warm_history(asgi)
        return asgi
    raise AttributeError(name)
