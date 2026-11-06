import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .db import Base, engine
from .routes import atribuicoes, auth, aulas, cadastros, grade

app = FastAPI(title="GradeSC API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=[o for o in os.getenv("CORS_ORIGINS", "").split(",") if o],
                   allow_methods=["*"], allow_headers=["*"])
Base.metadata.create_all(engine)   # troque por Alembic antes de produção

app.include_router(auth)
for r in cadastros:
    app.include_router(r)
app.include_router(aulas)
app.include_router(atribuicoes)
app.include_router(grade)

@app.get("/saude")
def saude():
    return {"ok": True}
