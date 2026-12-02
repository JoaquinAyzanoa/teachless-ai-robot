from fastapi import FastAPI, Response

from backend.app.api.catalog import router as catalog_router
from backend.app.api.commands import router as commands_router
from backend.app.api.evidence import router as evidence_router
from backend.app.api.downloads import router as downloads_router
from backend.app.api.events import router as events_router
from backend.app.api.uploads import router as uploads_router
from backend.app.infra.settings import ServiceSettings

app = FastAPI()
for router in (catalog_router, commands_router, events_router, uploads_router, evidence_router, downloads_router):
    app.include_router(router)


@app.get("/api/v1/health")
def health(response: Response) -> dict[str, str]:
    response.headers["X-Teachless-Instance"] = ServiceSettings().instance_id
    return {"status": "ok"}
