"""Gerador automático de grade: Python puro, sem banco nem framework.

Entrada: atribuições (professor X dá disciplina Y na turma Z, N aulas por semana),
professores e, opcionalmente, aulas fixas que devem ser mantidas.
Saída: a posição (dia, período) de cada aula, sem violar as regras rígidas:
  - professor, turma e sala nunca em dois lugares no mesmo horário;
  - indisponibilidade do professor;
  - máximo de aulas por dia do professor (`max_dia`);
  - no máximo `teto_dia` aulas da mesma atribuição no mesmo dia.
Preferências (não obrigatórias): espalhar a disciplina pelos dias e pelos
períodos (não cair sempre no mesmo horário), turma sem buracos (ocupa os
primeiros períodos) e poucas janelas para o professor.

Quando não há solução completa, devolve a melhor solução parcial encontrada e
lista o que faltou, em vez de falhar.
"""
from __future__ import annotations
import math
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .regras import Aula, Prof, Regras


@dataclass(frozen=True)
class Atrib:
    id: int
    turma: int
    prof: int
    disc: int
    aulas: int                 # aulas por semana
    sala: int | None = None


@dataclass
class Resultado:
    colocadas: list[tuple[int, int, int]] = field(default_factory=list)   # (atrib_id, dia, periodo)
    faltando: dict[int, int] = field(default_factory=dict)                # atrib_id -> aulas sem lugar
    avisos: list[str] = field(default_factory=list)
    completo: bool = False


def teto_dia(a: Atrib, dias: int) -> int:
    return max(2, math.ceil(a.aulas / dias))


class _Estado:
    def __init__(self, atribs, profs, dias, periodos):
        self.A = {a.id: a for a in atribs}
        self.P = {p.id: p for p in profs}
        self.dias, self.periodos = dias, periodos
        self.slots = [(d, p) for d in range(dias) for p in range(periodos)]
        self.turma, self.prof, self.sala = set(), set(), set()
        self.prof_dia = Counter()                 # (prof, dia) -> n
        self.atr_dia = Counter()                  # (atrib, dia) -> n
        self.atr_per = Counter()                  # (atrib, periodo) -> n
        self.prof_per = defaultdict(set)          # (prof, dia) -> {periodos}
        self.turma_per = defaultdict(set)         # (turma, dia) -> {periodos}
        self.restante = {a.id: a.aulas for a in atribs}
        self.ultimo = {}                          # atrib -> último slot colocado (quebra simetria)
        self.colocadas: list[tuple[int, int, int]] = []

    def ocupar(self, turma, prof, sala, d, p, atrib=None):
        self.turma.add((turma, d, p)); self.prof.add((prof, d, p))
        if sala is not None:
            self.sala.add((sala, d, p))
        self.prof_dia[(prof, d)] += 1
        self.prof_per[(prof, d)].add(p); self.turma_per[(turma, d)].add(p)
        if atrib is not None:
            self.atr_dia[(atrib, d)] += 1
            self.atr_per[(atrib, p)] += 1

    def colocar(self, aid, d, p):
        a = self.A[aid]
        self.ocupar(a.turma, a.prof, a.sala, d, p, aid)
        self.restante[aid] -= 1
        self.colocadas.append((aid, d, p))
        anterior = self.ultimo.get(aid)
        self.ultimo[aid] = (d, p)
        return anterior

    def retirar(self, aid, d, p, anterior):
        a = self.A[aid]
        self.turma.discard((a.turma, d, p)); self.prof.discard((a.prof, d, p))
        if a.sala is not None:
            self.sala.discard((a.sala, d, p))
        self.prof_dia[(a.prof, d)] -= 1; self.atr_dia[(aid, d)] -= 1; self.atr_per[(aid, p)] -= 1
        self.prof_per[(a.prof, d)].discard(p); self.turma_per[(a.turma, d)].discard(p)
        self.restante[aid] += 1
        self.colocadas.pop()
        if anterior is None:
            del self.ultimo[aid]
        else:
            self.ultimo[aid] = anterior

    def livre(self, a: Atrib, d, p) -> bool:
        if (a.turma, d, p) in self.turma or (a.prof, d, p) in self.prof:
            return False
        if a.sala is not None and (a.sala, d, p) in self.sala:
            return False
        pr = self.P.get(a.prof)
        if pr:
            if (d, p) in pr.indisp:
                return False
            if pr.max_dia and self.prof_dia[(a.prof, d)] >= pr.max_dia:
                return False
        return self.atr_dia[(a.id, d)] < teto_dia(a, self.dias)

    def candidatos(self, aid, simetria=True):
        a = self.A[aid]
        ult = self.ultimo.get(aid) if simetria else None
        return [s for s in self.slots if (ult is None or s > ult) and self.livre(a, *s)]

    def custo(self, aid, d, p) -> tuple:
        a = self.A[aid]
        mesmo_dia = self.atr_dia[(aid, d)]
        mesmo_periodo = self.atr_per[(aid, p)]       # já tem aula desta disciplina neste período em outro dia
        pp = self.prof_per[(a.prof, d)]
        janela_prof = 1 if pp and (p - 1) not in pp and (p + 1) not in pp else 0
        tp = self.turma_per[(a.turma, d)]
        buraco_turma = sum(1 for q in range(p) if q not in tp)    # períodos vazios antes deste
        return (mesmo_dia * 10 + mesmo_periodo * 6 + buraco_turma * 3 + janela_prof * 2, d, p)

    def escolher(self, ativos, simetria=True, poda=True):
        """Atribuição mais restrita (menor folga) e seus candidatos ordenados.
        Devolve (None, None) se tudo foi colocado e (aid, []) num beco sem saída.
        Com poda, falta de lugar para todas as aulas restantes já é beco sem saída."""
        melhor = None
        for aid in ativos:
            r = self.restante[aid]
            if r <= 0:
                continue
            c = self.candidatos(aid, simetria)
            folga = len(c) - r
            if not c or (poda and folga < 0):
                return aid, []
            if melhor is None or (folga, aid) < (melhor[0], melhor[1]):
                melhor = (folga, aid, c)
        if melhor is None:
            return None, None
        _, aid, c = melhor
        return aid, sorted(c, key=lambda s: self.custo(aid, *s))


def _preparar(atribs, profs, dias, periodos, fixas, regras, nomes_turma=None):
    """Monta o estado inicial e devolve (estado, avisos, inviavel).
    `inviavel` indica que a grade completa é comprovadamente impossível."""
    e = _Estado(atribs, profs, dias, periodos)
    avisos, inviavel = [], False
    nome_t = lambda t: (nomes_turma or {}).get(t, f"Turma {t}")
    chave = {(a.turma, a.prof, a.disc): a.id for a in atribs}
    for f in fixas:
        aid = chave.get((f.turma, f.prof, f.disc))
        if aid is not None and e.restante[aid] > 0:
            e.restante[aid] -= 1
        e.ocupar(f.turma, f.prof, f.sala, f.dia, f.periodo, aid)

    total_slots = dias * periodos
    por_prof, por_turma = Counter(), Counter()
    for a in atribs:
        por_prof[a.prof] += a.aulas; por_turma[a.turma] += a.aulas
    for pid, n in por_prof.items():
        p = e.P.get(pid)
        nome = p.nome if p else f"professor {pid}"
        cap = total_slots - (len([s for s in p.indisp if s in set(e.slots)]) if p else 0)
        if p and p.max_dia:
            cap = min(cap, p.max_dia * dias)
        if n > cap:
            inviavel = True
            avisos.append(f"{nome}: {n} aulas atribuídas, mas só cabem {cap} na semana.")
        if p and p.jornada and n > p.jornada * regras.regencia_max + 1e-9:
            avisos.append(f"{nome}: {n} aulas atribuídas passam do teto de regência "
                          f"({int(p.jornada * regras.regencia_max)} para jornada de {p.jornada}).")
    profs_da_turma = defaultdict(set)
    for a in atribs:
        profs_da_turma[a.turma].add(a.prof)
    for tid, n in por_turma.items():
        if n > total_slots:
            inviavel = True
            avisos.append(f"{nome_t(tid)}: {n} aulas atribuídas, mas a semana só tem {total_slots} horários.")
            continue
        # horários em que nenhum professor da turma pode dar aula
        vazios = [s for s in e.slots if all(e.P.get(pid) and s in e.P[pid].indisp for pid in profs_da_turma[tid])]
        if n > total_slots - len(vazios):
            inviavel = True
            hs = ", ".join(f"dia {d + 1} período {p + 1}" for d, p in vazios[:5])
            avisos.append(f"{nome_t(tid)}: {n} aulas atribuídas, mas nenhum professor da turma está disponível em "
                          f"{len(vazios)} horário(s) ({hs}); só cabem {total_slots - len(vazios)}.")
    return e, avisos, inviavel


def _guloso(e: _Estado) -> None:
    ativos = {aid for aid, r in e.restante.items() if r > 0}
    while ativos:
        aid, cand = e.escolher(ativos, simetria=False, poda=False)
        if aid is None:
            return
        if not cand:
            ativos.discard(aid)       # sem lugar: fica faltando, segue com as outras
            continue
        e.colocar(aid, *cand[0])


def _busca(e: _Estado, prazo: float) -> list | None:
    """Backtracking com MRV. Devolve a lista completa ou None (sem solução / tempo esgotado)."""
    ativos = [aid for aid, r in e.restante.items() if r > 0]
    pilha = []                                    # [aid, candidatos, índice, anterior]
    while True:
        if time.monotonic() > prazo:
            return None
        aid, cand = e.escolher(ativos)
        if aid is None:
            return list(e.colocadas)
        if cand:
            ant = e.colocar(aid, *cand[0])
            pilha.append([aid, cand, 0, ant])
            continue
        # beco sem saída: volta até achar um próximo candidato
        while pilha:
            topo = pilha[-1]
            a, c, i, ant = topo
            e.retirar(a, *c[i], ant)
            if i + 1 < len(c):
                topo[2] = i + 1
                topo[3] = e.colocar(a, *c[i + 1])
                break
            pilha.pop()
        else:
            return None


def gerar(atribs, profs, dias: int = 5, periodos: int = 5, fixas=(),
          regras: Regras = Regras(), limite_s: float = 5.0, nomes_turma=None) -> Resultado:
    atribs = [a for a in atribs if a.aulas > 0]
    prep = lambda: _preparar(atribs, profs, dias, periodos, fixas, regras, nomes_turma)

    e, avisos, inviavel = prep()
    _guloso(e)
    melhor = list(e.colocadas)

    # só vale procurar a solução completa se ela não for comprovadamente impossível
    if sum(e.restante.values()) and not inviavel:
        sol = _busca(prep()[0], time.monotonic() + limite_s)
        if sol is not None:
            melhor = sol

    feitas = Counter(aid for aid, _, _ in melhor)
    e3 = prep()[0]
    faltando = {aid: e3.restante[aid] - feitas[aid] for aid in e3.restante if e3.restante[aid] - feitas[aid] > 0}
    return Resultado(colocadas=melhor, faltando=faltando, avisos=avisos, completo=not faltando)


def como_aulas(res: Resultado, atribs) -> list[Aula]:
    """Converte o resultado em aulas do motor de regras (ids negativos provisórios)."""
    A = {a.id: a for a in atribs}
    return [Aula(-(i + 1), A[aid].turma, A[aid].prof, A[aid].disc, A[aid].sala, d, p)
            for i, (aid, d, p) in enumerate(res.colocadas)]
