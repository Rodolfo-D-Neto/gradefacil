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
- `app/security.py`: senha com scrypt e token JWT (8 h).
- `app/models.py`: escolas, usuários, professores, turmas, disciplinas, salas, aulas.
- `app/routes.py`: autenticação, cadastros e aulas. Toda consulta filtra por `escola_id`.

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
