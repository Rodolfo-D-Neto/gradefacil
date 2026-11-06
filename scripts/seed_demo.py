"""Cria uma escola de demonstração na API e gera a grade.

Uso (com a API rodando):  python scripts/seed_demo.py [http://localhost:8000]

Só usa a biblioteca padrão. Se a conta demo já existir, não recria nada:
apenas mostra a grade atual. Dados fictícios, apenas para ambiente local.
"""
import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"

# Conta de demonstração (somente ambiente local de desenvolvimento)
DEMO_EMAIL = "demo@gradesc.local"
DEMO_SENHA = "demo-gradesc-local"

DIAS = ["Seg", "Ter", "Qua", "Qui", "Sex"]
PERIODOS = 5

TURMAS = ["6º ano A", "7º ano A", "8º ano A", "9º ano A"]
SALAS = ["Laboratório de Ciências", "Quadra"]
# nome, aulas/semana, sigla, sala
DISCIPLINAS = [
    ("Língua Portuguesa", 5, "PORT", None),
    ("Matemática", 5, "MAT", None),
    ("Ciências", 3, "CIE", "Laboratório de Ciências"),
    ("História", 2, "HIST", None),
    ("Geografia", 2, "GEO", None),
    ("Língua Inglesa", 2, "ING", None),
    ("Educação Física", 2, "EDF", "Quadra"),
    ("Arte", 2, "ARTE", None),
    ("Ensino Religioso", 2, "ER", None),
]
# professor, jornada (aulas/semana), máx. por dia, indisponível [(dia, período)], disciplina, turmas
PROFESSORES = [
    ("Ana Souza", 20, 4, [], "Língua Portuguesa", ["6º ano A", "7º ano A"]),
    ("Bruno Lima", 20, 4, [(4, 3), (4, 4)], "Língua Portuguesa", ["8º ano A", "9º ano A"]),
    ("Carla Mendes", 20, 4, [], "Matemática", ["6º ano A", "7º ano A"]),
    ("Diego Rocha", 20, 4, [(0, 0), (0, 1)], "Matemática", ["8º ano A", "9º ano A"]),
    ("Elisa Martins", 20, 4, [], "Ciências", TURMAS),
    ("Fábio Costa", 20, 3, [], "História", TURMAS),
    ("Gisele Ramos", 20, 3, [(2, p) for p in range(5)], "Geografia", TURMAS),
    ("Heitor Alves", 20, 3, [], "Língua Inglesa", TURMAS),
    ("Ivone Teixeira", 20, 3, [(0, p) for p in range(5)], "Educação Física", TURMAS),
    ("João Pereira", 20, 3, [], "Arte", TURMAS),
    ("Karina Duarte", 20, 3, [], "Ensino Religioso", TURMAS),
]


def req(met, path, body=None, tok=None):
    h = {"Content-Type": "application/json"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    r = urllib.request.Request(BASE + path, method=met, headers=h,
                               data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(r) as resp:
            t = resp.read().decode()
            return resp.status, (json.loads(t) if t else None)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def criar(path, body, tok):
    st, r = req("POST", path, body, tok)
    if st != 201:
        sys.exit(f"Falhou {path} {body}: {st} {r}")
    return r["id"]


def montar(tok):
    t = {n: criar("/turmas", {"nome": n}, tok) for n in TURMAS}
    s = {n: criar("/salas", {"nome": n}, tok) for n in SALAS}
    d = {n: criar("/disciplinas", {"nome": n, "carga": c}, tok) for n, c, _, _ in DISCIPLINAS}
    sala_da = {n: sala for n, _, _, sala in DISCIPLINAS}
    for nome, jornada, max_dia, indisp, disc, turmas in PROFESSORES:
        pid = criar("/professores", {"nome": nome, "jornada": jornada, "max_dia": max_dia,
                                     "indisp": [list(x) for x in indisp]}, tok)
        for tn in turmas:
            criar("/atribuicoes", {"turma_id": t[tn], "disciplina_id": d[disc], "professor_id": pid,
                                   "sala_id": s[sala_da[disc]] if sala_da[disc] else None}, tok)
    st, r = req("POST", "/grade/gerar", {"dias": len(DIAS), "periodos": PERIODOS, "aplicar": True}, tok)
    if st != 200:
        sys.exit(f"Falhou ao gerar: {st} {r}")
    print(f"Grade gerada: {r['total']} aulas, completa={r['completo']}")
    for a in r["avisos"]:
        print("  aviso:", a)
    for f in r["faltando"]:
        print(f"  faltou: {f['turma']} {f['disciplina']} ({f['faltam']})")


def mostrar(tok):
    turmas = {x["id"]: x["nome"] for x in req("GET", "/turmas", tok=tok)[1]}
    sigla = {n: s for n, _, s, _ in DISCIPLINAS}
    discs = {x["id"]: sigla.get(x["nome"], x["nome"][:4]) for x in req("GET", "/disciplinas", tok=tok)[1]}
    profs = {x["id"]: x["nome"].split()[0] for x in req("GET", "/professores", tok=tok)[1]}
    grade = {}
    for a in req("GET", "/aulas", tok=tok)[1]:
        grade[(a["turma_id"], a["dia"], a["periodo"])] = f"{discs[a['disciplina_id']]}/{profs[a['professor_id']]}"
    for tid, tn in sorted(turmas.items(), key=lambda x: x[1]):
        print(f"\n{tn}")
        print("     " + "".join(f"{d:<16}" for d in DIAS))
        for p in range(PERIODOS):
            print(f"{p + 1}ª   " + "".join(f"{grade.get((tid, d, p), '—'):<16}" for d in range(len(DIAS))))
    conf = req("GET", "/aulas/conflitos", tok=tok)[1]
    print(f"\nConflitos: {len(conf)}")


def main():
    st, r = req("POST", "/auth/login", {"email": DEMO_EMAIL, "senha": DEMO_SENHA})
    if st == 200:
        print("Conta demo já existe; mostrando a grade atual.")
        tok = r["token"]
    else:
        st, r = req("POST", "/auth/registro", {"nome": "Gestora Demo", "escola": "EEB Demonstração",
                                               "rede": "estadual", "regional": "Florianópolis",
                                               "email": DEMO_EMAIL, "senha": DEMO_SENHA})
        if st != 201:
            sys.exit(f"Não foi possível criar a conta demo: {st} {r}")
        tok = r["token"]
        montar(tok)
    mostrar(tok)
    print(f"\nEntre em {BASE}/docs com a conta definida em scripts/seed_demo.py (DEMO_EMAIL / DEMO_SENHA).")


if __name__ == "__main__":
    main()
