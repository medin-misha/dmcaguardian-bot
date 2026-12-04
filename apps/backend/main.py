import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import router
from app.core.body_limits import BodyLimit
from app.core import settings
from app.lifecycle import lifespan


if settings.process_role != "api":
    raise RuntimeError("API requires API credentials")

app = FastAPI(title=settings.project_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(BodyLimit)
app.include_router(router)


if __name__ == "__main__":
    uvicorn.run("main:app")
