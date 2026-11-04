import unittest
from engine.regras import Aula, Prof, Regras, validar, janelas

def tipos(c): return sorted(x.tipo for x in c)

class TestRegras(unittest.TestCase):
    def test_sem_conflito(self):
        a = [Aula(1, 1, 1, 1, 1, 0, 0), Aula(2, 2, 2, 1, 1, 0, 1)]
        self.assertEqual(validar(a, [Prof(1, "A"), Prof(2, "B")]), [])

    def test_professor_duplo(self):
        a = [Aula(1, 1, 1, 1, None, 0, 0), Aula(2, 2, 1, 2, None, 0, 0)]
        self.assertEqual(tipos(validar(a, [Prof(1, "A")])), ["PROF_DUPLO"] * 2)

    def test_sala_ocupada_ignora_sem_sala(self):
        a = [Aula(1, 1, 1, 1, 9, 0, 0), Aula(2, 2, 2, 1, 9, 0, 0)]
        self.assertEqual(tipos(validar(a, [Prof(1, "A"), Prof(2, "B")])), ["SALA_OCUPADA"] * 2)
        b = [Aula(1, 1, 1, 1, None, 0, 0), Aula(2, 2, 2, 1, None, 0, 0)]
        self.assertEqual(validar(b, [Prof(1, "A"), Prof(2, "B")]), [])

    def test_turma_dupla(self):
        a = [Aula(1, 1, 1, 1, None, 0, 0), Aula(2, 1, 2, 2, None, 0, 0)]
        self.assertEqual(tipos(validar(a, [Prof(1, "A"), Prof(2, "B")])), ["TURMA_DUPLA"] * 2)

    def test_indisponivel(self):
        p = Prof(1, "A", indisp=frozenset({(0, 0)}))
        self.assertEqual(tipos(validar([Aula(1, 1, 1, 1, None, 0, 0)], [p])), ["PROF_INDISPONIVEL"])

    def test_max_dia(self):
        a = [Aula(i, i, 1, 1, None, 0, i) for i in range(3)]
        self.assertEqual(tipos(validar(a, [Prof(1, "A", max_dia=2)])), ["MAX_DIA"] * 3)

    def test_regencia_teto_dois_tercos(self):
        def aulas(n): return [Aula(i, i, 1, 1, None, i % 5, i // 5) for i in range(n)]
        p = Prof(1, "A", jornada=30)   # teto: 20 aulas
        self.assertEqual(validar(aulas(20), [p]), [])
        self.assertEqual(tipos(validar(aulas(21), [p])), ["REGENCIA"])

    def test_regencia_configuravel(self):
        a = [Aula(i, i, 1, 1, None, i % 5, i // 5) for i in range(21)]
        self.assertEqual(validar(a, [Prof(1, "A", jornada=30)], Regras(regencia_max=0.75)), [])

    def test_janelas(self):
        a = [Aula(1, 1, 1, 1, None, 0, 0), Aula(2, 2, 1, 1, None, 0, 3), Aula(3, 3, 1, 1, None, 1, 2)]
        self.assertEqual(janelas(a, 1), 2)

if __name__ == "__main__":
    unittest.main()
