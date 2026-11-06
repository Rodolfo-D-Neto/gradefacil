# GradeSC API

Back-end do GradeSC: contas de gestores, várias escolas, grade de horários e validação de regras.

## Como rodar
```
cp .env.example .env     # preencha DB_PASSWORD e SECRET_KEY
docker compose up --build
```
Documentação interativa em http://localhost:8000/docs

## Testes
Motor de regras e gerador (sem dependências externas):
```
python3 -m unittest tests.test_regras tests.test_gerador
```
Tudo, incluindo as rotas da API (`tests/test_api.py`, SQLite em memória):
```
pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -t .
```
Sem as dependências, os testes de API são pulados. `test_api.py` cobre autenticação, cadastros,
atribuições, aulas, geração, perfis (`consulta` só lê) e o **isolamento entre escolas**: uma escola
não lista, altera, apaga nem referencia dados de outra, e a geração só mexe nas próprias aulas.

Contra o Postgres do compose, use um banco descartável (as tabelas dele são recriadas a cada teste):
```
docker compose exec db createdb -U gradesc gradesc_test
docker compose run --rm --no-deps -v "$PWD:/code" -w /code \
  -e TEST_DATABASE_URL=postgresql+psycopg://gradesc:<DB_PASSWORD>@db:5432/gradesc_test \
  api sh -c "pip install -q --user httpx && python -m unittest discover -s tests -t ."
```

## Estrutura
- `engine/regras.py`: regras puras (conflitos, teto de regência, janelas). Independe de banco.
- `engine/gerador.py`: gerador automático de grade a partir das atribuições. Independe de banco.
- `app/security.py`: senha com scrypt e token JWT (8 h).
- `app/models.py`: escolas, usuários, professores, turmas, disciplinas, salas, atribuições, aulas.
- `app/routes.py`: autenticação, cadastros e aulas. Toda consulta filtra por `escola_id`.

## Geração automática da grade
1. Cadastre professores, turmas, disciplinas (e salas, se quiser).
2. Cadastre as atribuições em `POST /atribuicoes`: turma + disciplina + professor
   (`aulas_semana` vazio usa a carga da disciplina).
3. `POST /grade/gerar` com `{"dias": 5, "periodos": 5}` devolve uma prévia, sem gravar.
   Com `"aplicar": true` substitui as aulas da escola; com `"manter_aulas": true` as aulas já
   lançadas ficam fixas e o gerador só completa o resto.

Regras respeitadas sempre: professor, turma e sala sem choque de horário, indisponibilidade,
`max_dia` do professor e no máximo 2 aulas da mesma disciplina por dia na turma (mais, só se a
carga semanal exigir). Quando a grade não fecha, a resposta traz o que faltou (`faltando`) e o
motivo provável (`avisos`); com `aplicar` grava a melhor grade parcial encontrada.

Limitação: `periodo` é o índice do horário no dia e não depende do turno da turma. Um professor
em turmas de turnos diferentes conta como choque se os períodos coincidirem.

## Perfis
`admin` e `gestor` alteram dados; `consulta` só lê.

## Regras por escola
`escolas.regras` (JSON) aceita `{"regencia_max": 0.6667}`. O padrão é 2/3 da jornada (lei do piso),
mas a rede ou a regional pode definir de outra forma. Valide com a SED ou a regional antes do piloto.

## Pendências antes de produção (nesta ordem)
1. Limite de tentativas de login e bloqueio temporário.
2. Recuperação de senha e confirmação de e-mail.
3. Migrações com Alembic (hoje usa `create_all`).
4. HTTPS, backup do banco e logs de auditoria (quem alterou o quê).
5. LGPD: base legal, aviso de privacidade, retenção e exclusão de dados, contrato com a rede.
6. Convite de novos gestores para a mesma escola e gestão de perfis.
