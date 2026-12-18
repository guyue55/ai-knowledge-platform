"""AI知识库主业务 FastAPI 入口（统一前缀 /api/v1/*）。"""

from fastapi import FastAPI

from api.domains.feedback.router import router as feedback_router
from api.domains.ingest.router import router as ingest_router
from api.domains.qa.router import router as qa_router

app = FastAPI(title="AI知识库 API", version="0.1.0")
app.include_router(ingest_router)
app.include_router(feedback_router)
app.include_router(qa_router)


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
