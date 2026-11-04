from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from engine.regras import Aula as EAula, Prof as EProf, Regras, validar
from . import models as m
from .db import get_db
from .security import criar_token, hash_senha, ler_token, verificar_senha

bearer = HTTPBearer(auto_error=False)
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

# ---------- dependências de acesso ----------
def usuario_atual(cred: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> m.Usuario:
    uid = ler_token(cred.credentials) if cred else None
    u = db.get(m.Usuario, uid) if uid else None
    if not u or not u.ativo:
        raise HTTPException(401, "Sessão inválida ou expirada.")
    return u

def pode_editar(u: m.Usuario = Depends(usuario_atual)) -> m.Usuario:
    if u.papel not in ("admin", "gestor"):
        raise HTTPException(403, "Seu perfil não permite alterar dados.")
    return u

# ---------- autenticação ----------
auth = APIRouter(prefix="/auth", tags=["auth"])

class RegistroIn(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    escola: str = Field(min_length=2, max_length=160)
    rede: Literal["estadual", "municipal", "privada"]
    regional: str = Field("", max_length=80)
    email: str = Field(pattern=EMAIL, max_length=200)
    senha: str = Field(min_length=10, max_length=128)

class LoginIn(BaseModel):
    email: str = Field(pattern=EMAIL)
    senha: str = Field(max_length=128)

@auth.post("/registro", status_code=201)
def registro(d: RegistroIn, db: Session = Depends(get_db)):
    email = d.email.lower()
    if db.query(m.Usuario).filter_by(email=email).first():
        raise HTTPException(409, "Já existe uma conta com este e-mail.")
    esc = m.Escola(nome=d.escola, rede=d.rede, regional=d.regional, regras={})
    db.add(esc); db.flush()
    u = m.Usuario(escola_id=esc.id, nome=d.nome, email=email, senha_hash=hash_senha(d.senha), papel="admin")
    db.add(u); db.commit()
    return {"token": criar_token(u.id)}

@auth.post("/login")
def login(d: LoginIn, db: Session = Depends(get_db)):
    u = db.query(m.Usuario).filter_by(email=d.email.lower()).first()
    # mesma resposta para e-mail inexistente e senha errada
    if not u or not u.ativo or not verificar_senha(d.senha, u.senha_hash):
        raise HTTPException(401, "E-mail ou senha incorretos.")
    return {"token": criar_token(u.id)}

@auth.get("/eu")
def eu(u: m.Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    e = db.get(m.Escola, u.escola_id)
    return {"nome": u.nome, "email": u.email, "papel": u.papel, "escola": e.nome, "rede": e.rede, "regras": e.regras}

# ---------- cadastros (isolados por escola) ----------
class ProfIn(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    jornada: int = Field(0, ge=0, le=60)
    max_dia: int = Field(0, ge=0, le=12)
    indisp: list[tuple[int, int]] = []

class TurmaIn(BaseModel):
    nome: str = Field(min_length=1, max_length=60)
    turno: Literal["matutino", "vespertino", "noturno", "integral"] = "matutino"

class DiscIn(BaseModel):
    nome: str = Field(min_length=2, max_length=80)
    carga: int = Field(4, ge=1, le=20)

class SalaIn(BaseModel):
    nome: str = Field(min_length=2, max_length=80)
    sede: str = Field("", max_length=80)

def _dict(x):
    return {c.name: getattr(x, c.name) for c in x.__table__.columns if c.name != "escola_id"}

def crud(prefix: str, Model, Schema):
    r = APIRouter(prefix=prefix, tags=[prefix.strip("/")])

    @r.get("")
    def listar(u: m.Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
        return [_dict(x) for x in db.query(Model).filter_by(escola_id=u.escola_id).order_by(Model.nome)]

    @r.post("", status_code=201)
    def criar(d: Schema, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
        x = Model(escola_id=u.escola_id, **d.model_dump())
        db.add(x); db.commit()
        return _dict(x)

    @r.put("/{id}")
    def alterar(id: int, d: Schema, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
        x = db.query(Model).filter_by(id=id, escola_id=u.escola_id).first()
        if not x:
            raise HTTPException(404, "Não encontrado.")
        for k, v in d.model_dump().items():
            setattr(x, k, v)
        db.commit()
        return _dict(x)

    @r.delete("/{id}", status_code=204)
    def apagar(id: int, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
        x = db.query(Model).filter_by(id=id, escola_id=u.escola_id).first()
        if not x:
            raise HTTPException(404, "Não encontrado.")
        try:
            db.delete(x); db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "Há aulas ligadas a este item. Remova-as antes.")
    return r

cadastros = [crud("/professores", m.Professor, ProfIn), crud("/turmas", m.Turma, TurmaIn),
             crud("/disciplinas", m.Disciplina, DiscIn), crud("/salas", m.Sala, SalaIn)]

# ---------- aulas e conflitos ----------
aulas = APIRouter(prefix="/aulas", tags=["aulas"])

class AulaIn(BaseModel):
    turma_id: int
    professor_id: int
    disciplina_id: int
    sala_id: int | None = None
    dia: int = Field(ge=0, le=6)
    periodo: int = Field(ge=0, le=15)

def _conflitos(db: Session, esc_id: int):
    esc = db.get(m.Escola, esc_id)
    profs = [EProf(p.id, p.nome, p.jornada, p.max_dia, frozenset(map(tuple, p.indisp or []))) for p in db.query(m.Professor).filter_by(escola_id=esc_id)]
    todas = [EAula(a.id, a.turma_id, a.professor_id, a.disciplina_id, a.sala_id, a.dia, a.periodo) for a in db.query(m.Aula).filter_by(escola_id=esc_id)]
    regras = Regras(**{k: v for k, v in (esc.regras or {}).items() if k in Regras.__dataclass_fields__})
    return [c.__dict__ for c in validar(todas, profs, regras)]

@aulas.get("")
def listar_aulas(u: m.Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    return [_dict(a) for a in db.query(m.Aula).filter_by(escola_id=u.escola_id)]

@aulas.get("/conflitos")
def conflitos(u: m.Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    return _conflitos(db, u.escola_id)

@aulas.post("", status_code=201)
def lancar(d: AulaIn, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
    for Model, pk, nome in ((m.Turma, d.turma_id, "Turma"), (m.Professor, d.professor_id, "Professor"),
                            (m.Disciplina, d.disciplina_id, "Disciplina"), (m.Sala, d.sala_id, "Sala")):
        if pk is not None and not db.query(Model).filter_by(id=pk, escola_id=u.escola_id).first():
            raise HTTPException(422, f"{nome} não encontrada nesta escola.")
    db.query(m.Aula).filter_by(escola_id=u.escola_id, turma_id=d.turma_id, dia=d.dia, periodo=d.periodo).delete()
    a = m.Aula(escola_id=u.escola_id, **d.model_dump())
    db.add(a); db.commit()
    return {"aula": _dict(a), "conflitos": [c for c in _conflitos(db, u.escola_id) if c["aula_id"] == a.id]}

@aulas.delete("/{id}", status_code=204)
def remover(id: int, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
    if not db.query(m.Aula).filter_by(id=id, escola_id=u.escola_id).delete():
        raise HTTPException(404, "Não encontrada.")
    db.commit()
