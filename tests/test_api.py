"""Testes das rotas da API, com foco no isolamento entre escolas.

Precisam de fastapi, sqlalchemy e httpx (`pip install -r requirements-dev.txt`);
sem eles são pulados, e os testes do motor continuam rodando sem dependências.

Banco: SQLite em memória (com chaves estrangeiras ligadas). Para rodar contra o
Postgres, aponte TEST_DATABASE_URL para um banco DESCARTÁVEL: as tabelas dele
são apagadas e recriadas a cada teste.
"""
import os
import time
import unittest
from unittest import mock

os.environ["SECRET_KEY"] = "x" * 40              # mesma chave dos testes de security
_TEST_DB = os.getenv("TEST_DATABASE_URL", "sqlite://")
os.environ["DATABASE_URL"] = _TEST_DB            # nunca o banco real (create_all roda no import do app)

try:
    import jwt
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app import models as m
    from app.db import Base, get_db
    from app.main import app
    from app.security import criar_token, hash_senha, verificar_senha
    TEM_DEPS = True
except ImportError as e:                           # pragma: no cover
    TEM_DEPS, MOTIVO = False, str(e)

SENHA = "senha-forte-123"


@unittest.skipUnless(TEM_DEPS, "dependências da API ausentes (pip install -r requirements-dev.txt)")
class BaseAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if _TEST_DB.startswith("sqlite"):
            cls.engine = create_engine(_TEST_DB, connect_args={"check_same_thread": False}, poolclass=StaticPool)

            @event.listens_for(cls.engine, "connect")
            def _fk(conn, _):
                conn.execute("PRAGMA foreign_keys=ON")
        else:
            cls.engine = create_engine(_TEST_DB)
        cls.Session = sessionmaker(cls.engine, autoflush=False)

        def _db():
            db = cls.Session()
            try:
                yield db
            finally:
                db.close()
        app.dependency_overrides[get_db] = _db
        cls.c = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.clear()
        cls.engine.dispose()

    def setUp(self):
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)

    # ---------- ajudantes ----------
    def registrar(self, email, escola="EEB Teste"):
        r = self.c.post("/auth/registro", json={"nome": "Gestor", "escola": escola, "rede": "estadual",
                                                "email": email, "senha": SENHA})
        self.assertEqual(r.status_code, 201, r.text)
        return {"Authorization": "Bearer " + r.json()["token"]}

    def usuario_extra(self, escola_de: dict, email: str, papel="consulta", ativo=True):
        """Cria outro usuário na mesma escola do token dado (não há rota de convite ainda)."""
        with self.Session() as db:
            dono = db.query(m.Usuario).filter_by(email=self.c.get("/auth/eu", headers=escola_de).json()["email"]).one()
            u = m.Usuario(escola_id=dono.escola_id, nome="Extra", email=email,
                          senha_hash=hash_senha(SENHA), papel=papel, ativo=ativo)
            db.add(u); db.commit()
            return u.id, {"Authorization": "Bearer " + criar_token(u.id)}

    def ok(self, r, status=200):
        self.assertEqual(r.status_code, status, r.text)
        return r.json() if r.content else None

    def cadastros(self, h, sufixo=""):
        """Um item de cada cadastro, uma atribuição e uma aula. Devolve os ids."""
        ids = {
            "professores": self.ok(self.c.post("/professores", headers=h, json={"nome": "Prof" + sufixo}), 201)["id"],
            "turmas": self.ok(self.c.post("/turmas", headers=h, json={"nome": "T" + sufixo}), 201)["id"],
            "disciplinas": self.ok(self.c.post("/disciplinas", headers=h, json={"nome": "Disc" + sufixo, "carga": 2}), 201)["id"],
            "salas": self.ok(self.c.post("/salas", headers=h, json={"nome": "Sala" + sufixo}), 201)["id"],
        }
        ref = {"turma_id": ids["turmas"], "professor_id": ids["professores"],
               "disciplina_id": ids["disciplinas"], "sala_id": ids["salas"]}
        ids["atribuicoes"] = self.ok(self.c.post("/atribuicoes", headers=h, json=ref), 201)["id"]
        ids["aulas"] = self.ok(self.c.post("/aulas", headers=h, json={**ref, "dia": 0, "periodo": 0}), 201)["aula"]["id"]
        ids["ref"] = ref
        return ids


# =====================================================================
class TestAuth(BaseAPI):
    def test_registro_login_eu(self):
        h = self.registrar("Ana@Ex.com", escola="EEB Ana")
        eu = self.ok(self.c.get("/auth/eu", headers=h))
        self.assertEqual((eu["email"], eu["papel"], eu["escola"]), ("ana@ex.com", "admin", "EEB Ana"))
        tok = self.ok(self.c.post("/auth/login", json={"email": "ANA@ex.com", "senha": SENHA}))["token"]
        self.ok(self.c.get("/auth/eu", headers={"Authorization": "Bearer " + tok}))

    def test_registro_duplicado_e_validacoes(self):
        self.registrar("ana@ex.com")
        base = {"nome": "Ana", "escola": "E", "rede": "estadual", "email": "ANA@ex.com", "senha": SENHA}
        self.ok(self.c.post("/auth/registro", json={**base, "escola": "Outra"}), 409)
        self.ok(self.c.post("/auth/registro", json={**base, "email": "b@ex.com", "senha": "curta"}), 422)
        self.ok(self.c.post("/auth/registro", json={**base, "email": "sem-arroba"}), 422)
        self.ok(self.c.post("/auth/registro", json={**base, "email": "c@ex.com", "rede": "federal"}), 422)

    def test_registro_cria_sempre_escola_nova_como_admin(self):
        # não dá para se registrar "dentro" de uma escola existente nem escolher o papel
        self.registrar("a@ex.com", escola="Mesma")
        r = self.c.post("/auth/registro", json={"nome": "Bia", "escola": "Mesma", "rede": "estadual", "email": "b@ex.com",
                                                "senha": SENHA, "papel": "admin", "escola_id": 1})
        hb = {"Authorization": "Bearer " + self.ok(r, 201)["token"]}
        self.ok(self.c.post("/professores", headers=hb, json={"nome": "Só da B"}), 201)
        ha = self.ok(self.c.post("/auth/login", json={"email": "a@ex.com", "senha": SENHA}))["token"]
        self.assertEqual(self.ok(self.c.get("/professores", headers={"Authorization": "Bearer " + ha})), [])

    def test_login_falho_tem_mesma_resposta(self):
        self.registrar("ana@ex.com")
        r1 = self.c.post("/auth/login", json={"email": "ana@ex.com", "senha": "senha-errada"})
        r2 = self.c.post("/auth/login", json={"email": "nao@ex.com", "senha": "senha-errada"})
        self.assertEqual((r1.status_code, r1.json()), (r2.status_code, r2.json()))
        self.assertEqual(r1.status_code, 401)

    def test_login_sempre_gasta_o_scrypt(self):
        # o tempo não pode revelar se o e-mail existe: a senha é conferida (scrypt) em todos os casos
        h = self.registrar("ana@ex.com")
        self.usuario_extra(h, "inativo@ex.com", papel="admin", ativo=False)
        casos = {"e-mail inexistente": "nao@ex.com", "conta inativa": "inativo@ex.com", "senha errada": "ana@ex.com"}
        for nome, email in casos.items():
            with self.subTest(nome), mock.patch("app.routes.verificar_senha", wraps=verificar_senha) as v:
                self.ok(self.c.post("/auth/login", json={"email": email, "senha": "senha-errada"}), 401)
                self.assertEqual(v.call_count, 1)

    def test_tokens_invalidos(self):
        h = self.registrar("ana@ex.com")
        uid = int(jwt.decode(h["Authorization"][7:], options={"verify_signature": False})["sub"])
        ruins = {
            "sem token": {},
            "lixo": {"Authorization": "Bearer abc"},
            "outra chave": {"Authorization": "Bearer " + jwt.encode({"sub": str(uid), "exp": int(time.time()) + 99}, "y" * 40, algorithm="HS256")},
            "expirado": {"Authorization": "Bearer " + criar_token(uid, horas=-1)},
            "usuário inexistente": {"Authorization": "Bearer " + criar_token(9999)},
            "alg none": {"Authorization": "Bearer " + jwt.encode({"sub": str(uid)}, None, algorithm="none")},
        }
        for nome, hh in ruins.items():
            with self.subTest(nome):
                self.ok(self.c.get("/auth/eu", headers=hh), 401)
                self.ok(self.c.get("/professores", headers=hh), 401)

    def test_usuario_inativo(self):
        h = self.registrar("ana@ex.com")
        _, hi = self.usuario_extra(h, "inativo@ex.com", papel="admin", ativo=False)
        self.ok(self.c.get("/auth/eu", headers=hi), 401)
        self.ok(self.c.post("/auth/login", json={"email": "inativo@ex.com", "senha": SENHA}), 401)


# =====================================================================
class TestCadastrosEAulas(BaseAPI):
    def setUp(self):
        super().setUp()
        self.h = self.registrar("ana@ex.com")

    def test_crud_dos_cadastros(self):
        casos = {
            "/professores": ({"nome": "Bruno", "jornada": 20, "max_dia": 4, "indisp": [[0, 1]]}, {"nome": "Bruno S.", "jornada": 30}),
            "/turmas": ({"nome": "6A"}, {"nome": "6B", "turno": "vespertino"}),
            "/disciplinas": ({"nome": "Matemática"}, {"nome": "Matemática", "carga": 6}),
            "/salas": ({"nome": "Lab"}, {"nome": "Lab 2", "sede": "Centro"}),
        }
        for rota, (novo, alterado) in casos.items():
            with self.subTest(rota):
                x = self.ok(self.c.post(rota, headers=self.h, json=novo), 201)
                self.assertNotIn("escola_id", x)
                y = self.ok(self.c.put(f"{rota}/{x['id']}", headers=self.h, json=alterado))
                for k, v in alterado.items():
                    self.assertEqual(y[k], v)
                self.assertEqual([i["id"] for i in self.ok(self.c.get(rota, headers=self.h))], [x["id"]])
                self.ok(self.c.delete(f"{rota}/{x['id']}", headers=self.h), 204)
                self.ok(self.c.delete(f"{rota}/{x['id']}", headers=self.h), 404)
                self.ok(self.c.put(f"{rota}/{x['id']}", headers=self.h, json=alterado), 404)
                self.assertEqual(self.ok(self.c.get(rota, headers=self.h)), [])

    def test_validacoes_de_cadastro(self):
        self.ok(self.c.post("/turmas", headers=self.h, json={"nome": "6A", "turno": "madrugada"}), 422)
        self.ok(self.c.post("/professores", headers=self.h, json={"nome": "B", "jornada": 100}), 422)
        self.ok(self.c.post("/disciplinas", headers=self.h, json={"nome": "Mat", "carga": 0}), 422)

    def test_aulas_conflitos_e_exclusao_bloqueada(self):
        ids = self.cadastros(self.h)
        ref = ids["ref"]
        t2 = self.ok(self.c.post("/turmas", headers=self.h, json={"nome": "T2"}), 201)["id"]
        r = self.ok(self.c.post("/aulas", headers=self.h, json={**ref, "turma_id": t2, "dia": 0, "periodo": 0}), 201)
        self.assertEqual(sorted(c["tipo"] for c in r["conflitos"]), ["PROF_DUPLO", "SALA_OCUPADA"])
        tipos = sorted(c["tipo"] for c in self.ok(self.c.get("/aulas/conflitos", headers=self.h)))
        self.assertEqual(tipos, ["PROF_DUPLO", "PROF_DUPLO", "SALA_OCUPADA", "SALA_OCUPADA"])
        # mesmo horário da mesma turma substitui a aula anterior
        self.ok(self.c.post("/aulas", headers=self.h, json={**ref, "sala_id": None, "dia": 0, "periodo": 0}), 201)
        self.assertEqual(len(self.ok(self.c.get("/aulas", headers=self.h))), 2)
        # exclusões bloqueadas por aulas/atribuições ligadas
        for rota in ("professores", "turmas", "disciplinas"):
            self.ok(self.c.delete(f"/{rota}/{ids[rota]}", headers=self.h), 409)
        self.ok(self.c.delete(f"/aulas/{r['aula']['id']}", headers=self.h), 204)
        self.ok(self.c.delete(f"/aulas/{r['aula']['id']}", headers=self.h), 404)

    def test_aula_valida_horario(self):
        ref = self.cadastros(self.h)["ref"]
        self.ok(self.c.post("/aulas", headers=self.h, json={**ref, "dia": 7, "periodo": 0}), 422)
        self.ok(self.c.post("/aulas", headers=self.h, json={**ref, "dia": 0, "periodo": -1}), 422)

    def test_atribuicoes(self):
        ids = self.cadastros(self.h)
        a = self.ok(self.c.get("/atribuicoes", headers=self.h))[0]
        self.assertEqual(a["aulas_semana"], 2)                                   # herdou a carga
        sem_sala = {k: v for k, v in ids["ref"].items() if k != "sala_id"}
        self.ok(self.c.post("/atribuicoes", headers=self.h, json=sem_sala), 409)   # turma+disciplina repetida
        x = self.ok(self.c.put(f"/atribuicoes/{a['id']}", headers=self.h, json={**sem_sala, "aulas_semana": 4}))
        self.assertEqual((x["aulas_semana"], x["sala_id"]), (4, None))
        self.ok(self.c.put("/atribuicoes/9999", headers=self.h, json=sem_sala), 404)
        self.ok(self.c.delete(f"/atribuicoes/{a['id']}", headers=self.h), 204)
        self.ok(self.c.delete(f"/atribuicoes/{a['id']}", headers=self.h), 404)

    def test_geracao_previa_e_aplicar(self):
        self.ok(self.c.post("/grade/gerar", headers=self.h, json={}), 422)        # sem atribuições
        p = [self.ok(self.c.post("/professores", headers=self.h, json={"nome": f"P{i}", "max_dia": 3}), 201)["id"] for i in range(3)]
        t = [self.ok(self.c.post("/turmas", headers=self.h, json={"nome": f"T{i}"}), 201)["id"] for i in range(2)]
        d = [self.ok(self.c.post("/disciplinas", headers=self.h, json={"nome": n, "carga": c}), 201)["id"]
             for n, c in (("Port", 5), ("Mat", 5), ("Hist", 2))]
        for tid in t:
            for i, did in enumerate(d):
                self.ok(self.c.post("/atribuicoes", headers=self.h, json={"turma_id": tid, "disciplina_id": did, "professor_id": p[i]}), 201)

        prev = self.ok(self.c.post("/grade/gerar", headers=self.h, json={"dias": 5, "periodos": 4}))
        self.assertEqual((prev["completo"], prev["aplicado"], prev["total"]), (True, False, 24))
        self.assertEqual((prev["faltando"], prev["conflitos"]), ([], []))
        self.assertEqual(self.ok(self.c.get("/aulas", headers=self.h)), [])     # prévia não grava

        self.ok(self.c.post("/grade/gerar", headers=self.h, json={"dias": 5, "periodos": 4, "aplicar": True}))
        aulas = self.ok(self.c.get("/aulas", headers=self.h))
        self.assertEqual(len(aulas), 24)
        self.assertEqual(self.ok(self.c.get("/aulas/conflitos", headers=self.h)), [])
        self.assertTrue(all(0 <= a["dia"] < 5 and 0 <= a["periodo"] < 4 for a in aulas))

        # mantendo as aulas: nada novo a gerar e nada apagado
        r = self.ok(self.c.post("/grade/gerar", headers=self.h, json={"dias": 5, "periodos": 4, "aplicar": True, "manter_aulas": True}))
        self.assertEqual((r["total"], r["completo"]), (0, True))
        self.assertEqual(len(self.ok(self.c.get("/aulas", headers=self.h))), 24)

    def test_geracao_impossivel_informa(self):
        p = self.ok(self.c.post("/professores", headers=self.h, json={"nome": "Sobrecarregado"}), 201)["id"]
        d = self.ok(self.c.post("/disciplinas", headers=self.h, json={"nome": "Reforço", "carga": 15}), 201)["id"]
        for n in ("A", "B"):
            t = self.ok(self.c.post("/turmas", headers=self.h, json={"nome": n}), 201)["id"]
            self.ok(self.c.post("/atribuicoes", headers=self.h, json={"turma_id": t, "disciplina_id": d, "professor_id": p}), 201)
        r = self.ok(self.c.post("/grade/gerar", headers=self.h, json={}))
        self.assertFalse(r["completo"])
        self.assertEqual(sum(f["faltam"] for f in r["faltando"]), 5)
        self.assertTrue(any("Sobrecarregado" in a for a in r["avisos"]))


# =====================================================================
class TestPerfis(BaseAPI):
    def test_consulta_so_le(self):
        h = self.registrar("ana@ex.com")
        ids = self.cadastros(h)
        _, hc = self.usuario_extra(h, "consulta@ex.com", papel="consulta")
        for rota in ("/professores", "/turmas", "/disciplinas", "/salas", "/atribuicoes", "/aulas", "/aulas/conflitos"):
            with self.subTest(ler=rota):
                self.ok(self.c.get(rota, headers=hc))
        escritas = [("post", "/professores", {"nome": "X"}), ("post", "/turmas", {"nome": "X"}),
                    ("post", "/disciplinas", {"nome": "XX"}), ("post", "/salas", {"nome": "XX"}),
                    ("put", f"/professores/{ids['professores']}", {"nome": "XX"}),
                    ("put", f"/salas/{ids['salas']}", {"nome": "XX"}),
                    ("delete", f"/turmas/{ids['turmas']}", None),
                    ("post", "/atribuicoes", {k: v for k, v in ids["ref"].items()}),
                    ("put", f"/atribuicoes/{ids['atribuicoes']}", ids["ref"]),
                    ("delete", f"/atribuicoes/{ids['atribuicoes']}", None),
                    ("post", "/aulas", {**ids["ref"], "dia": 1, "periodo": 1}),
                    ("delete", f"/aulas/{ids['aulas']}", None),
                    ("post", "/grade/gerar", {"aplicar": True})]
        for met, rota, body in escritas:
            with self.subTest(escrever=f"{met} {rota}"):
                kw = {"json": body} if body is not None else {}
                self.ok(self.c.request(met.upper(), rota, headers=hc, **kw), 403)
        self.assertEqual(len(self.ok(self.c.get("/aulas", headers=h))), 1)        # nada mudou

    def test_gestor_edita(self):
        h = self.registrar("ana@ex.com")
        _, hg = self.usuario_extra(h, "gestor@ex.com", papel="gestor")
        self.ok(self.c.post("/professores", headers=hg, json={"nome": "Do gestor"}), 201)


# =====================================================================
class TestIsolamento(BaseAPI):
    """Um usuário de uma escola nunca lê nem altera dados de outra."""
    ROTAS = ("professores", "turmas", "disciplinas", "salas", "atribuicoes", "aulas")

    def setUp(self):
        super().setUp()
        self.ha = self.registrar("a@ex.com", escola="Escola A")
        self.hb = self.registrar("b@ex.com", escola="Escola B")
        self.a = self.cadastros(self.ha, " A")
        self.b = self.cadastros(self.hb, " B")
        self.snapshot_b = self.estado(self.hb)

    def estado(self, h):
        return {r: self.ok(self.c.get(f"/{r}", headers=h)) for r in self.ROTAS}

    def assertBIntacta(self):
        self.assertEqual(self.estado(self.hb), self.snapshot_b)

    def test_listagens_so_mostram_a_propria_escola(self):
        for r in self.ROTAS:
            with self.subTest(r):
                self.assertEqual([x["id"] for x in self.ok(self.c.get(f"/{r}", headers=self.ha))], [self.a[r]])
                self.assertEqual([x["id"] for x in self.ok(self.c.get(f"/{r}", headers=self.hb))], [self.b[r]])
        self.assertEqual(self.ok(self.c.get("/auth/eu", headers=self.ha))["escola"], "Escola A")

    def test_nao_altera_nem_apaga_por_id_de_outra_escola(self):
        corpos = {"professores": {"nome": "Invadido"}, "turmas": {"nome": "Invadido"},
                  "disciplinas": {"nome": "Invadido"}, "salas": {"nome": "Invadido"},
                  "atribuicoes": self.a["ref"]}
        for r, body in corpos.items():
            with self.subTest(put=r):
                self.ok(self.c.put(f"/{r}/{self.b[r]}", headers=self.ha, json=body), 404)
        for r in self.ROTAS:
            with self.subTest(delete=r):
                self.ok(self.c.delete(f"/{r}/{self.b[r]}", headers=self.ha), 404)
        self.assertBIntacta()

    def test_nao_referencia_cadastros_de_outra_escola(self):
        campos = {"turma_id": "turmas", "professor_id": "professores", "disciplina_id": "disciplinas", "sala_id": "salas"}
        for campo, r in campos.items():
            misturado = {**self.a["ref"], campo: self.b[r]}
            with self.subTest(aula=campo):
                self.ok(self.c.post("/aulas", headers=self.ha, json={**misturado, "dia": 2, "periodo": 2}), 422)
            with self.subTest(nova_atribuicao=campo):
                # turma nova para não bater na unicidade turma+disciplina
                t = self.ok(self.c.post("/turmas", headers=self.ha, json={"nome": "Nova " + campo}), 201)["id"]
                body = {**misturado} if campo == "turma_id" else {**misturado, "turma_id": t}
                self.ok(self.c.post("/atribuicoes", headers=self.ha, json=body), 422)
            with self.subTest(alterar_atribuicao=campo):
                self.ok(self.c.put(f"/atribuicoes/{self.a['atribuicoes']}", headers=self.ha, json=misturado), 422)
        self.assertBIntacta()

    def test_campos_extras_nao_trocam_escola_nem_id(self):
        x = self.ok(self.c.post("/professores", headers=self.ha,
                                json={"nome": "Esperto", "escola_id": 2, "id": self.b["professores"]}), 201)
        self.assertNotEqual(x["id"], self.b["professores"])
        self.ok(self.c.put(f"/professores/{self.a['professores']}", headers=self.ha,
                           json={"nome": "Esperto", "escola_id": 2, "id": self.b["professores"]}))
        nomes_a = [p["nome"] for p in self.ok(self.c.get("/professores", headers=self.ha))]
        self.assertEqual(sorted(nomes_a), ["Esperto", "Esperto"])
        self.assertBIntacta()

    def test_lancar_aula_nao_substitui_aula_de_outra_escola(self):
        # mesmo dia/período da aula de B, mas na turma de A
        self.ok(self.c.post("/aulas", headers=self.ha, json={**self.a["ref"], "dia": 0, "periodo": 0}), 201)
        self.assertBIntacta()

    def test_conflitos_nao_misturam_escolas(self):
        # A e B têm aula no mesmo horário; não pode virar conflito entre escolas
        self.assertEqual(self.ok(self.c.get("/aulas/conflitos", headers=self.ha)), [])
        self.assertEqual(self.ok(self.c.get("/aulas/conflitos", headers=self.hb)), [])

    def test_geracao_so_usa_e_so_substitui_dados_da_propria_escola(self):
        r = self.ok(self.c.post("/grade/gerar", headers=self.ha, json={"aplicar": True}))
        self.assertTrue(r["completo"])
        ids_b = {self.b[k] for k in ("turmas", "professores", "disciplinas", "salas")}
        for aula in r["aulas"]:
            self.assertEqual((aula["turma_id"], aula["professor_id"], aula["disciplina_id"]),
                             (self.a["turmas"], self.a["professores"], self.a["disciplinas"]))
        aulas_a = self.ok(self.c.get("/aulas", headers=self.ha))
        self.assertEqual(len(aulas_a), 2)
        self.assertFalse({a["turma_id"] for a in aulas_a} & ids_b)
        self.assertBIntacta()


if __name__ == "__main__":
    unittest.main()
