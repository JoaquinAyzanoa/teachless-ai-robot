from fastapi import FastAPI, Response

from backend.app.api.catalog import router as catalog_router
from backend.app.infra.settings import ServiceSettings

app = FastAPI()
app.include_router(catalog_router)


@app.get("/api/v1/health")
def health(response: Response) -> dict[str, str]:
    response.headers["X-Teachless-Instance"] = ServiceSettings().instance_id
    return {"status": "ok"}
