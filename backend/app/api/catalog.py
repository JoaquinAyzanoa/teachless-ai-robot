from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from backend.app.infra.settings import ServiceSettings
from backend.app.storage.db import Database
from backend.app.storage.jobs import Jobs
from backend.app.tools.cell import catalog

router = APIRouter(prefix="/api/v1")


class ProgramSelection(BaseModel):
    robot_id: str
    program_id: str

    def resolve(self):
        return catalog().resolve(self.robot_id, self.program_id)


class OpenSession(ProgramSelection):
    locale: str = "en"


def service_jobs():
    return Jobs(Database(ServiceSettings().data_dir / "session.sqlite"))


@router.get("/catalog")
def list_catalog():
    return catalog()


@router.post("/sessions", status_code=201)
def create_session(value: OpenSession):
    try:
        context = value.resolve()
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if value.locale not in ("en", "de"):
        raise HTTPException(422, "Supported languages are en and de")
    context["locale"] = value.locale
    return {"session_id": service_jobs().create_session(context), "context": context}
