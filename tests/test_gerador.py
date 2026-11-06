import time
import unittest
from collections import Counter

from engine.gerador import Atrib, como_aulas, gerar
from engine.regras import Aula, Prof, validar


def checar(tc, res, atribs, profs, fixas=()):
    """Nenhuma regra rígida violada e contagem por atribuição correta."""
    aulas = como_aulas(res, atribs) + list(fixas)
    tc.assertEqual([c for c in validar(aulas, profs) if c.tipo != "REGENCIA"], [])
    feitas = Counter(aid for aid, _, _ in res.colocadas)
    for a in atribs:
        tc.assertLessEqual(feitas[a.id], a.aulas)


def escola_realista(n_turmas=6):
    """Ensino fundamental: 25 aulas semanais por turma, 5 dias x 5 períodos."""
    grade = [("Port", 5), ("Mat", 5), ("Cie", 3), ("Hist", 2), ("Geo", 2),
             ("Ing", 2), ("EdF", 2), ("Arte", 2), ("ER", 2)]
    profs, atribs = [], []
    pid = aid = 0
    for di, (disc, n) in enumerate(grade):
        por_prof = 2 if n >= 5 else 3          # cada professor pega 2 ou 3 turmas
        for t in range(n_turmas):
            if t % por_prof == 0:
                pid += 1
                profs.append(Prof(pid, f"{disc}{pid}", max_dia=4))
            aid += 1
            atribs.append(Atrib(aid, t + 1, pid, di + 1, n))
    return atribs, profs


class TestGerador(unittest.TestCase):
    def test_vazio(self):
        r = gerar([], [])
        self.assertTrue(r.completo)
        self.assertEqual(r.colocadas, [])

    def test_espalha_pelos_dias(self):
        a = [Atrib(1, 1, 1, 1, 5)]
        r = gerar(a, [Prof(1, "A")])
        self.assertTrue(r.completo)
        self.assertEqual(sorted(d for _, d, _ in r.colocadas), [0, 1, 2, 3, 4])

    def test_professor_compartilhado_sem_choque(self):
        a = [Atrib(1, 1, 1, 1, 10), Atrib(2, 2, 1, 1, 10)]
        r = gerar(a, [Prof(1, "A")])
        self.assertTrue(r.completo)
        checar(self, r, a, [Prof(1, "A")])

    def test_respeita_indisponibilidade_e_max_dia(self):
        p = Prof(1, "A", max_dia=2, indisp=frozenset({(d, 0) for d in range(5)}))
        a = [Atrib(1, 1, 1, 1, 10)]
        r = gerar(a, [p])
        self.assertTrue(r.completo)
        self.assertTrue(all(per != 0 for _, _, per in r.colocadas))
        self.assertEqual(max(Counter(d for _, d, _ in r.colocadas).values()), 2)
        checar(self, r, a, [p])

    def test_sala_compartilhada(self):
        a = [Atrib(1, 1, 1, 1, 13, sala=7), Atrib(2, 2, 2, 1, 12, sala=7)]
        ps = [Prof(1, "A"), Prof(2, "B")]
        r = gerar(a, ps)
        self.assertTrue(r.completo)
        checar(self, r, a, ps)

    def test_impossivel_devolve_parcial_e_aviso(self):
        # 30 aulas para um professor numa semana de 25 horários
        a = [Atrib(1, 1, 1, 1, 15), Atrib(2, 2, 1, 1, 15), Atrib(3, 3, 2, 2, 4)]
        ps = [Prof(1, "A"), Prof(2, "B")]
        r = gerar(a, ps, limite_s=0.5)
        self.assertFalse(r.completo)
        self.assertEqual(sum(r.faltando.values()), 5)
        self.assertNotIn(3, r.faltando)              # as outras atribuições não são prejudicadas
        self.assertTrue(any("só cabem 25" in s for s in r.avisos))
        checar(self, r, a, ps)

    def test_horario_sem_professor_disponivel_avisa_rapido(self):
        # turma precisa dos 25 horários, mas ninguém dela pode na sexta, 5º período
        ind = frozenset({(4, 4)})
        a = [Atrib(1, 1, 1, 1, 13), Atrib(2, 1, 2, 2, 12)]
        ps = [Prof(1, "A", indisp=ind), Prof(2, "B", indisp=ind)]
        t0 = time.monotonic()
        r = gerar(a, ps, nomes_turma={1: "6º ano"}, limite_s=5)
        self.assertLess(time.monotonic() - t0, 1)        # não gasta o prazo da busca
        self.assertEqual(sum(r.faltando.values()), 1)
        self.assertTrue(any(s.startswith("6º ano:") and "dia 5 período 5" in s for s in r.avisos), r.avisos)
        checar(self, r, a, ps)

    def test_aviso_regencia(self):
        r = gerar([Atrib(1, 1, 1, 1, 10)], [Prof(1, "A", jornada=12)])
        self.assertTrue(any("teto de regência" in s for s in r.avisos))

    def test_aulas_fixas_ocupam_e_contam(self):
        fixa = Aula(99, 1, 1, 1, None, 0, 0)
        a = [Atrib(1, 1, 1, 1, 3), Atrib(2, 2, 1, 2, 2)]
        ps = [Prof(1, "A")]
        r = gerar(a, ps, fixas=[fixa])
        self.assertTrue(r.completo)
        self.assertEqual(len(r.colocadas), 4)        # 1 das 3 aulas já estava fixa
        self.assertNotIn((0, 0), {(d, p) for _, d, p in r.colocadas})
        checar(self, r, a, ps, [fixa])

    def test_escola_realista_completa(self):
        atribs, profs = escola_realista()
        r = gerar(atribs, profs, limite_s=10)
        self.assertTrue(r.completo, r.faltando)
        self.assertEqual(len(r.colocadas), 6 * 25)
        checar(self, r, atribs, profs)

    def test_varia_o_periodo_da_disciplina(self):
        # disciplina de 5 aulas não cai sempre no mesmo horário (era 4x no 5º período na demo)
        atribs, profs = escola_realista()
        r = gerar(atribs, profs, limite_s=10)
        self.assertTrue(r.completo)
        rep = Counter((aid, p) for aid, _, p in r.colocadas)
        self.assertLessEqual(max(rep.values()), 2, sorted(rep.items(), key=lambda x: -x[1])[:5])

    def test_deterministico(self):
        atribs, profs = escola_realista(3)
        self.assertEqual(gerar(atribs, profs).colocadas, gerar(atribs, profs).colocadas)


if __name__ == "__main__":
    unittest.main()
