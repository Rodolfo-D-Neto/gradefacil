from sqlalchemy import JSON, Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base

class Escola(Base):
    __tablename__ = "escolas"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(160))
    rede: Mapped[str] = mapped_column(String(20))            # estadual | municipal | privada
    regional: Mapped[str] = mapped_column(String(80), default="")
    regras: Mapped[dict] = mapped_column(JSON, default=dict)  # ex.: {"regencia_max": 0.6667}

class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    escola_id: Mapped[int] = mapped_column(ForeignKey("escolas.id"), index=True)
    nome: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    senha_hash: Mapped[str] = mapped_column(String(200))
    papel: Mapped[str] = mapped_column(String(10), default="admin")  # admin | gestor | consulta
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)

class _Base(Base):
    __abstract__ = True
    id: Mapped[int] = mapped_column(primary_key=True)
    escola_id: Mapped[int] = mapped_column(ForeignKey("escolas.id"), index=True)

class Professor(_Base):
    __tablename__ = "professores"
    nome: Mapped[str] = mapped_column(String(120))
    jornada: Mapped[int] = mapped_column(default=0)
    max_dia: Mapped[int] = mapped_column(default=0)
    indisp: Mapped[list] = mapped_column(JSON, default=list)   # [[dia, periodo], ...]

class Turma(_Base):
    __tablename__ = "turmas"
    nome: Mapped[str] = mapped_column(String(60))
    turno: Mapped[str] = mapped_column(String(20), default="matutino")

class Disciplina(_Base):
    __tablename__ = "disciplinas"
    nome: Mapped[str] = mapped_column(String(80))
    carga: Mapped[int] = mapped_column(default=4)

class Sala(_Base):
    __tablename__ = "salas"
    nome: Mapped[str] = mapped_column(String(80))
    sede: Mapped[str] = mapped_column(String(80), default="")

class Atribuicao(_Base):
    """Quem dá qual disciplina em qual turma, e quantas aulas por semana. Entrada do gerador."""
    __tablename__ = "atribuicoes"
    __table_args__ = (UniqueConstraint("turma_id", "disciplina_id"),)
    turma_id: Mapped[int] = mapped_column(ForeignKey("turmas.id"))
    disciplina_id: Mapped[int] = mapped_column(ForeignKey("disciplinas.id"))
    professor_id: Mapped[int] = mapped_column(ForeignKey("professores.id"))
    aulas_semana: Mapped[int]
    sala_id: Mapped[int | None] = mapped_column(ForeignKey("salas.id"), nullable=True)

class Aula(_Base):
    __tablename__ = "aulas"
    __table_args__ = (UniqueConstraint("turma_id", "dia", "periodo"),)
    turma_id: Mapped[int] = mapped_column(ForeignKey("turmas.id"))
    professor_id: Mapped[int] = mapped_column(ForeignKey("professores.id"))
    disciplina_id: Mapped[int] = mapped_column(ForeignKey("disciplinas.id"))
    sala_id: Mapped[int | None] = mapped_column(ForeignKey("salas.id"), nullable=True)
    dia: Mapped[int]
    periodo: Mapped[int]
