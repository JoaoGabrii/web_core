# Rodar WebCore CRM no PC (Windows 10/11)

## Primeira execução: basta o PC com Python e internet
1. Baixe o ZIP do repo pelo GitHub: https://github.com/JoaoGabrii/web_core/archive/refs/heads/main.zip
2. Extraia. Entre em web_core-main/crm_webcore.
3. Duplo clique em INICIAR_WEBCORE_CRM.bat.
4. Na primeira vez, ele prepara um ambiente Python e instala as dependências.
5. Digite e-mail e uma senha FORTE quando solicitar. A senha não é gravada no script.
6. Abra http://127.0.0.1:8787/login e entre com os dados escolhidos.
7. Mantenha a janela do terminal aberta para usar o CRM. Fechar = parar o CRM.

Requer Windows 10/11 e Python 3.11+ (inclua no PATH). A cada nova execução, abra o mesmo BAT. Dados persistem em crm_webcore/webcore_crm.sqlite3 e backups ficam em crm_webcore/.local/backups (14 últimos backups na inicialização). Não apague a pasta do CRM nem o SQLite. Faça cópia externa periódica da pasta .local e do arquivo .sqlite3 (sempre com o CRM fechado).

O servidor escuta APENAS 127.0.0.1 (seu próprio PC), e não expõe a porta à internet. Não é necessário abrir o roteador.

## WhatsApp Cloud API quando o PC estiver desligado

IMPORTANTE: sem um endpoint ONLINE, o CRM não garante receber as mensagens quando o PC estiver desligado. A Meta pode tentar entregar novamente webhooks por período limitado, mas não conte com isso como armazenamento.

O código do receptor Cloudflare está em crm_webcore/cloud_relay.
O receptor armazena os eventos no banco D1. O PC baixa eventos novos e só confirma recebimento à nuvem APÓS gravá-los localmente.
O receptor pode responder automaticamente uma única mensagem por contato a cada 24h, caso AUTO_REPLY_TEXT e credenciais Meta estejam configuradas. Mensagens normais não são enviadas automaticamente pelo PC.

### Preparar Cloudflare Worker + D1
É possível fazer tudo pelo terminal no diretório crm_webcore/cloud_relay:
1. Instale Node.js LTS e autentique Wrangler: npx wrangler login
2. Crie o banco: npx wrangler d1 create webcore-wa-inbox
3. Copie o database_id retornado para d1_databases[0].database_id no wrangler.jsonc.
4. Crie tabelas no banco remoto: npx wrangler d1 execute webcore-wa-inbox --remote --file=schema.sql
5. Adicione as chaves abaixo usando npx wrangler secret put NOME_DA_CHAVE (NUNCA escrever chaves no GitHub):
   - META_APP_SECRET (app secret na Meta)
   - META_VERIFY_TOKEN (token de verificação que você inventar e usar na Meta)
   - WEBHOOK_SYNC_TOKEN (token aleatório longo criado por você, de uso só na sincronização PC↔Worker)
6. Publique: npx wrangler deploy
7. No Meta Developers > WhatsApp > Configuration, configure Callback URL:
   https://SEU-WORKER.workers.dev/webhook/whatsapp
   e Verify token = META_VERIFY_TOKEN; assine o campo messages.
8. Na pasta crm_webcore do Windows, execute CONFIGURAR_RELAY.ps1 (PowerShell):
   informe a URL do Worker SEM /webhook/whatsapp e informe o mesmo WEBHOOK_SYNC_TOKEN. O token é salvo localmente protegido via DPAPI do seu usuário Windows.
9. Reinicie INICIAR_WEBCORE_CRM.bat; ele passa a sincronizar a cada ~15 segundos, enquanto ligado.

### Resposta automática opcional
Se quiser responder logo a primeira mensagem do cliente, configure esses três segredos no Worker:
   npx wrangler secret put META_ACCESS_TOKEN
   npx wrangler secret put META_PHONE_NUMBER_ID
   npx wrangler secret put AUTO_REPLY_TEXT

Sugestão de texto operacional:
"Olá! Obrigado pelo contato com a WebCore. Recebemos sua mensagem e vamos te responder assim que estivermos disponíveis. Se preferir, pode contar qual solução você procura: site, sistema ou marketing digital."

O Worker tentará mandar essa mensagem no máximo 1 vez por contato a cada 24 horas. A automação precisa ser testada com número real e não substitui atendimento humano. Falha de envio fica no log do Worker, sem garantia de tentativa automática posterior.

### Segurança e limites
- Não use número, chaves, banco ou credenciais da Unifatecie.
- A conta de WhatsApp deve estar conectada à Cloud API própria da WebCore.
- Não use números coletados de sites públicos para iniciar campanhas via API sem a permissão exigida pela Meta.
- Ao enviar templates, confira a aprovação na Meta e respeite recusas e limites.
- O Worker armazena mensagens até o PC sincronizá-las. Controle a privacidade, acesso à conta Cloudflare e retenção dos dados; o D1 Free tem limites de consultas/escritas por dia. Se acabar a cota, o webhook pode falhar e a entrega dependerá das tentativas da Meta.
- Faça backup do SQLite. Não desligue o PC durante uma transação de gravação. 
- Para mensagens livres via API, a janela de 24 horas é calculada a partir do momento ORIGINAL da mensagem do cliente. Se ele escreveu há 3 dias enquanto o PC estava desligado, não poderá responder texto livre; use um template aprovado se houver permissão.
- Este projeto é MVP para 5 empresas; antes de ampliar, adicione controles de rate limiting, rotina de backups externos e auditoria de consentimento.

## Migrar depois para Railway
1. Feche o CRM local e faça backup do SQLite.
2. Crie um Postgres dedicado na Railway e conecte o app crm_webcore.
3. Migre as linhas do banco local para Postgres com um processo de importação validado (não basta copiar o arquivo .sqlite3 para Postgres).
4. Migre o webhook da Cloudflare para a Railway SOMENTE após confirmar que o novo sistema recebe e processa todos os eventos sem duplicidade. Você pode continuar usando o receptor Cloudflare e alterar o cliente sincronizador em fases.
5. Teste login, conversa, matrícula? CRM WebCore não possui matrícula; teste oportunidades, mensagens, reuniões, templates e comissões se implementar no futuro.

## Minha operação inicial com 5 empresas
- Pesquisar a presença digital e identificar uma melhoria real antes de abordar.
- Cadastrar no CRM com origem Prospecção e nota sobre diagnóstico.
- Preparar uma proposta personalizada, SEM criar sistema/site completo antes de validar interesse.
- Abordar por canais apropriados. WhatsApp API exige autorização de contato comercial.
- Após resposta positiva, agendar Meet ou conversar, apresentar protótipo curto e enviar orçamento.
- Atualizar o funil: Novo → Em contato → Reunião marcada → Proposta enviada → Fechado/Perdido.
