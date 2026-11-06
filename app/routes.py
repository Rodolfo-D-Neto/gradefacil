import secrets
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from engine.gerador import Atrib as EAtrib, como_aulas, gerar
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

# Hash de uma senha aleatória: o login confere contra ele quando o e-mail não existe,
# para gastar o mesmo tempo do scrypt e não revelar pelo tempo quais e-mails têm conta.
_HASH_FALSO = hash_senha(secrets.token_urlsafe(16))

@auth.post("/login")
def login(d: LoginIn, db: Session = Depends(get_db)):
    u = db.query(m.Usuario).filter_by(email=d.email.lower()).first()
    # mesma resposta e mesmo custo para e-mail inexistente, conta inativa e senha errada
    senha_ok = verificar_senha(d.senha, u.senha_hash if u else _HASH_FALSO)
    if not u or not u.ativo or not senha_ok:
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
            raise HTTPException(409, "Há aulas ou atribuições ligadas a este item. Remova-as antes.")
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

def _checar_ids(db: Session, esc_id: int, d) -> None:
    """Garante que turma, professor, disciplina e sala citados são desta escola."""
    for Model, pk, nome in ((m.Turma, d.turma_id, "Turma"), (m.Professor, d.professor_id, "Professor"),
                            (m.Disciplina, d.disciplina_id, "Disciplina"), (m.Sala, d.sala_id, "Sala")):
        if pk is not None and not db.query(Model).filter_by(id=pk, escola_id=esc_id).first():
            raise HTTPException(422, f"{nome} não encontrado(a) nesta escola.")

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
    _checar_ids(db, u.escola_id, d)
    db.query(m.Aula).filter_by(escola_id=u.escola_id, turma_id=d.turma_id, dia=d.dia, periodo=d.periodo).delete()
    a = m.Aula(escola_id=u.escola_id, **d.model_dump())
    db.add(a); db.commit()
    return {"aula": _dict(a), "conflitos": [c for c in _conflitos(db, u.escola_id) if c["aula_id"] == a.id]}

@aulas.delete("/{id}", status_code=204)
def remover(id: int, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
    if not db.query(m.Aula).filter_by(id=id, escola_id=u.escola_id).delete():
        raise HTTPException(404, "Não encontrada.")
    db.commit()

# ---------- atribuições (entrada do gerador) ----------
atribuicoes = APIRouter(prefix="/atribuicoes", tags=["atribuicoes"])

class AtribIn(BaseModel):
    turma_id: int
    disciplina_id: int
    professor_id: int
    aulas_semana: int | None = Field(None, ge=1, le=40)   # vazio = carga da disciplina
    sala_id: int | None = None

def _salvar_atrib(x: m.Atribuicao, d: AtribIn, db: Session, esc_id: int):
    _checar_ids(db, esc_id, d)
    dados = d.model_dump()
    if dados["aulas_semana"] is None:
        dados["aulas_semana"] = db.get(m.Disciplina, d.disciplina_id).carga
    for k, v in dados.items():
        setattr(x, k, v)
    try:
        db.add(x); db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Esta turma já tem atribuição para esta disciplina.")
    return _dict(x)

@atribuicoes.get("")
def listar_atribuicoes(u: m.Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    return [_dict(a) for a in db.query(m.Atribuicao).filter_by(escola_id=u.escola_id).order_by(m.Atribuicao.id)]

@atribuicoes.post("", status_code=201)
def criar_atribuicao(d: AtribIn, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
    return _salvar_atrib(m.Atribuicao(escola_id=u.escola_id), d, db, u.escola_id)

@atribuicoes.put("/{id}")
def alterar_atribuicao(id: int, d: AtribIn, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
    x = db.query(m.Atribuicao).filter_by(id=id, escola_id=u.escola_id).first()
    if not x:
        raise HTTPException(404, "Não encontrada.")
    return _salvar_atrib(x, d, db, u.escola_id)

@atribuicoes.delete("/{id}", status_code=204)
def apagar_atribuicao(id: int, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
    if not db.query(m.Atribuicao).filter_by(id=id, escola_id=u.escola_id).delete():
        raise HTTPException(404, "Não encontrada.")
    db.commit()

# ---------- geração automática ----------
grade = APIRouter(prefix="/grade", tags=["grade"])

class GerarIn(BaseModel):
    dias: int = Field(5, ge=1, le=7)
    periodos: int = Field(5, ge=1, le=16)
    manter_aulas: bool = False   # aulas já lançadas ficam fixas e contam para as atribuições
    aplicar: bool = False        # False = só prévia; True = grava (substitui as aulas não mantidas)

@grade.post("/gerar")
def gerar_grade(d: GerarIn, u: m.Usuario = Depends(pode_editar), db: Session = Depends(get_db)):
    esc = db.get(m.Escola, u.escola_id)
    regras = Regras(**{k: v for k, v in (esc.regras or {}).items() if k in Regras.__dataclass_fields__})
    profs = {p.id: p for p in db.query(m.Professor).filter_by(escola_id=u.escola_id)}
    eprofs = [EProf(p.id, p.nome, p.jornada, p.max_dia, frozenset(map(tuple, p.indisp or []))) for p in profs.values()]
    atrs = db.query(m.Atribuicao).filter_by(escola_id=u.escola_id).all()
    if not atrs:
        raise HTTPException(422, "Cadastre as atribuições antes de gerar a grade.")
    eatrs = [EAtrib(a.id, a.turma_id, a.professor_id, a.disciplina_id, a.aulas_semana, a.sala_id) for a in atrs]
    fixas = []
    if d.manter_aulas:
        fixas = [EAula(a.id, a.turma_id, a.professor_id, a.disciplina_id, a.sala_id, a.dia, a.periodo)
                 for a in db.query(m.Aula).filter_by(escola_id=u.escola_id)]

    turmas = {t.id: t.nome for t in db.query(m.Turma).filter_by(escola_id=u.escola_id)}
    res = gerar(eatrs, eprofs, d.dias, d.periodos, fixas, regras, nomes_turma=turmas)

    A = {a.id: a for a in atrs}
    novas = [dict(turma_id=A[aid].turma_id, professor_id=A[aid].professor_id, disciplina_id=A[aid].disciplina_id,
                  sala_id=A[aid].sala_id, dia=dia, periodo=per) for aid, dia, per in res.colocadas]
    if d.aplicar:
        if not d.manter_aulas:
            db.query(m.Aula).filter_by(escola_id=u.escola_id).delete()
        db.add_all(m.Aula(escola_id=u.escola_id, **n) for n in novas)
        db.commit()

    discs = {x.id: x.nome for x in db.query(m.Disciplina).filter_by(escola_id=u.escola_id)}
    return {
        "completo": res.completo,
        "aplicado": d.aplicar,
        "total": len(novas),
        "faltando": [{"atribuicao_id": aid, "turma": turmas.get(A[aid].turma_id), "disciplina": discs.get(A[aid].disciplina_id),
                      "professor": profs[A[aid].professor_id].nome, "faltam": n} for aid, n in res.faltando.items()],
        "avisos": res.avisos,
        "aulas": novas,
        "conflitos": [c.__dict__ for c in validar(como_aulas(res, eatrs) + fixas, eprofs, regras)],
    }
