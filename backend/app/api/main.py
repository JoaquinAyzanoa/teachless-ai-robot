from fastapi import FastAPI, Response

from backend.app.infra.settings import ServiceSettings

app = FastAPI()


@app.get("/api/v1/health")
def health(response: Response) -> dict[str, str]:
    response.headers["X-Teachless-Instance"] = ServiceSettings().instance_id
    return {"status": "ok"}
