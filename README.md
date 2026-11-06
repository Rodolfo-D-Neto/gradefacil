# GradeSC API

Back-end do GradeSC: contas de gestores, várias escolas, grade de horários e validação de regras.

## Como rodar
```
cp .env.example .env     # preencha DB_PASSWORD e SECRET_KEY
docker compose up --build
```
Documentação interativa em http://localhost:8000/docs

## Testes (sem dependências externas)
```
python3 -m unittest discover -s tests -t .
```
O motor de regras (`engine/`) e as senhas/tokens (`app/security.py`) têm testes. As rotas da API
ainda NÃO foram executadas nem testadas: o primeiro passo no seu ambiente é subir o Docker
e testar o fluxo registro, login e cadastros pelo /docs.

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
1. Testar as rotas em ambiente real e criar testes de API, principalmente o isolamento entre escolas.
2. Limite de tentativas de login e bloqueio temporário.
3. Recuperação de senha e confirmação de e-mail.
4. Migrações com Alembic (hoje usa `create_all`).
5. HTTPS, backup do banco e logs de auditoria (quem alterou o quê).
6. LGPD: base legal, aviso de privacidade, retenção e exclusão de dados, contrato com a rede.
7. Convite de novos gestores para a mesma escola e gestão de perfis.
