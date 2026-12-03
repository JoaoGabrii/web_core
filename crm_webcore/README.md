# WebCore CRM — primeira versão

CRM próprio e isolado do sistema da Unifatecie, criado na pasta crm_webcore do repositório WebCore, com processo e banco próprios.

## Funcionalidades programadas
- Login privado, administrador inicial por variáveis de ambiente, novos perfis admin/operador.
- Dashboard com leads, respostas, reuniões, negócios fechados, templates e retorno.
- Cadastro de leads com deduplicação de telefone, origem e funil simples.
- Ficha do lead: anotações, situação, consentimento, chat e histórico de ações.
- Preparação para WhatsApp Cloud API: webhook assinado, envio de mensagens e templates individuais.
- Templates com somente uma variável de primeiro nome, aprovação local informada pelo administrador.
- Reunião com data/hora e URL do Google Meet inserida manualmente.
- Interface responsiva com identidade azul-marinho e azul.

## Funil
Novo > Em contato > Reunião marcada > Proposta enviada > Fechado ou Perdido.

## Segurança
- É obrigatório um PostgreSQL próprio; nunca referencie o banco da Unifatecie.
- Configure SESSION_SECRET, ADMIN_BOOTSTRAP_EMAIL e ADMIN_BOOTSTRAP_PASSWORD para criar o login inicial.
- Em domínio HTTPS use COOKIE_SECURE=true.
- Não grave segredos Meta, do banco ou senhas no código/GitHub.
- Sem chaves META_* o CRM não envia mensagens reais.
- WhatsApp: URL /webhook/whatsapp, GET para confirmação Meta e POST para mensagens assinadas por META_APP_SECRET.
- Mensagens de texto livre só dentro da janela de 24 horas após a última resposta do cliente.
- Template exige consentimento comprovado e aprovação real pelo WhatsApp Manager, além de disponibilidade da API.
- Telefones de diretórios públicos não equivalem a opt-in de mensagens promocionais.
- Nesta versão não há envio em massa automático.
- Link Meet manual, sem criação de evento Google Calendar.
- Preparar antes de produção plena: política LGPD e retenção, backups, rate limit persistente de login, testes de carga, monitoramento.

## Instalação no Railway
1. Projeto Railway: webcore. Não utilize CRM - COMERCIAL UNIFATECIE.
2. Novo serviço do repositório JoaoGabrii/web_core, branch main, Root Directory: /crm_webcore.
3. Adicionar Postgres separado no mesmo projeto WebCore.
4. Variável DATABASE_URL referenciando o DATABASE_URL do Postgres novo.
5. Definir SESSION_SECRET aleatório, ADMIN_BOOTSTRAP_EMAIL, ADMIN_BOOTSTRAP_PASSWORD forte (mínimo 12 caracteres), COOKIE_SECURE=true.
6. Dockerfile inicia uvicorn na porta PORT. Healthcheck /healthz.
7. Configurar domínio HTTPS e abrir /login.
8. Primeira conta gravada com hash no banco. Remova a variável da senha de bootstrap quando o login funcionar.

## Instalação local
python -m venv .venv
pip install -r requirements.txt
SESSION_SECRET=teste ADMIN_BOOTSTRAP_EMAIL=admin@local.test ADMIN_BOOTSTRAP_PASSWORD=senhalocalforte123 uvicorn app:app --reload

## Observações
O site Cloudflare Pages continua compilado para HTML estático pela raiz do repositório; o CRM é um backend independente no Railway. Não disponibilize o CRM no Cloudflare Pages.
