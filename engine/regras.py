"""Motor de regras do GradeSC: Python puro, sem banco nem framework.

Recebe aulas e professores e devolve os conflitos. As regras que variam por
rede ou regional (como o teto de regência) entram em `Regras`, nunca fixas.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class Prof:
    id: int
    nome: str
    jornada: int = 0          # aulas semanais contratadas (0 = não verificar)
    max_dia: int = 0          # máximo de aulas por dia (0 = sem limite)
    indisp: frozenset = frozenset()   # {(dia, periodo)}


@dataclass(frozen=True)
class Aula:
    id: int
    turma: int
    prof: int
    disc: int
    sala: int | None
    dia: int
    periodo: int


@dataclass(frozen=True)
class Regras:
    # Lei do piso (11.738/2008): regência de até 2/3 da jornada.
    # Configurável porque redes e regionais podem definir de outra forma.
    regencia_max: float = 2 / 3


@dataclass(frozen=True)
class Conflito:
    tipo: str
    msg: str
    aula_id: int | None = None
    prof_id: int | None = None


def validar(aulas, profs, regras: Regras = Regras()) -> list[Conflito]:
    P = {p.id: p for p in profs}
    out: list[Conflito] = []
    s_prof, s_sala, s_turma = defaultdict(list), defaultdict(list), defaultdict(list)
    por_dia, total = defaultdict(list), defaultdict(int)

    for a in aulas:
        s_prof[(a.prof, a.dia, a.periodo)].append(a)
        s_turma[(a.turma, a.dia, a.periodo)].append(a)
        if a.sala is not None:
            s_sala[(a.sala, a.dia, a.periodo)].append(a)
        por_dia[(a.prof, a.dia)].append(a)
        total[a.prof] += 1

    for tabela, tipo, msg in (
        (s_prof, "PROF_DUPLO", "Professor em duas turmas no mesmo horário"),
        (s_sala, "SALA_OCUPADA", "Sala usada por duas turmas no mesmo horário"),
        (s_turma, "TURMA_DUPLA", "Turma com duas aulas no mesmo horário"),
    ):
        for lista in tabela.values():
            if len(lista) > 1:
                out += [Conflito(tipo, msg, a.id, a.prof) for a in lista]

    for a in aulas:
        p = P.get(a.prof)
        if p and (a.dia, a.periodo) in p.indisp:
            out.append(Conflito("PROF_INDISPONIVEL", f"{p.nome} está indisponível", a.id, p.id))

    for (pid, _dia), lista in por_dia.items():
        p = P.get(pid)
        if p and p.max_dia and len(lista) > p.max_dia:
            out += [Conflito("MAX_DIA", f"{p.nome} passa de {p.max_dia} aulas neste dia", a.id, pid) for a in lista]

    for pid, n in total.items():
        p = P.get(pid)
        if p and p.jornada and n > p.jornada * regras.regencia_max + 1e-9:
            teto = int(p.jornada * regras.regencia_max)
            out.append(Conflito("REGENCIA", f"{p.nome}: {n} aulas de regência, acima do teto de {teto} para a jornada de {p.jornada}", None, pid))
    return out


def janelas(aulas, prof_id: int) -> int:
    """Total de horários vagos entre a primeira e a última aula de cada dia."""
    dias = defaultdict(list)
    for a in aulas:
        if a.prof == prof_id:
            dias[a.dia].append(a.periodo)
    return sum(max(ps) - min(ps) + 1 - len(set(ps)) for ps in dias.values())
