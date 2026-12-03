"""WebCore commercial workspace: visual kanban, inbox, offers, services, meetings and metrics.

Independent additive SQLAlchemy tables. No destructive changes to original leads/messages.
"""
import html
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode, quote

from fastapi import Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, func, or_


def install(app, dbmaker, base, Lead, Message, Appointment, Template, Event, User,
            stages, sources, esc, csrf_field, check_csrf, user_of, shell, flash, event):
    class Service(base):
        __tablename__ = "wc_services"
        id = Column(Integer, primary_key=True)
        name = Column(String(130), nullable=False, unique=True)
        category = Column(String(70), nullable=False, default="Desenvolvimento")
        description = Column(Text, nullable=False, default="")
        price_cents = Column(Integer, nullable=False, default=0)
        monthly_cents = Column(Integer, nullable=False, default=0)
        active = Column(Boolean, default=True)
        created_at = Column(DateTime, default=datetime.utcnow)

    class Deal(base):
        __tablename__ = "wc_deals"
        id = Column(Integer, primary_key=True)
        lead_id = Column(Integer, ForeignKey("wc_leads.id"), nullable=False, index=True)
        service_id = Column(Integer, ForeignKey("wc_services.id"), nullable=True)
        service_name = Column(String(140), nullable=False)
        setup_cents = Column(Integer, nullable=False, default=0)
        monthly_cents = Column(Integer, nullable=False, default=0)
        status = Column(String(30), nullable=False, default="Em negociação")
        notes = Column(Text, default="")
        created_at = Column(DateTime, default=datetime.utcnow)

    class MeetingInfo(base):
        __tablename__ = "wc_meeting_info"
        id = Column(Integer, primary_key=True)
        meeting_id = Column(Integer, ForeignKey("wc_appointments.id"), unique=True, nullable=False)
        service_name = Column(String(140), nullable=False, default="A definir")
        expected_cents = Column(Integer, nullable=False, default=0)
        monthly_cents = Column(Integer, nullable=False, default=0)
        notes = Column(Text, default="")

    class LeadRead(base):
        __tablename__ = "wc_lead_reads"
        id = Column(Integer, primary_key=True)
        lead_id = Column(Integer, ForeignKey("wc_leads.id"), unique=True, nullable=False)
        last_read_at = Column(DateTime, default=datetime.utcnow)

    # Export mapped classes for inspection, tests and future extensions.
    globals().update(Service=Service, Deal=Deal, MeetingInfo=MeetingInfo, LeadRead=LeadRead)

    def money(cents):
        amount = Decimal(int(cents or 0)) / 100
        return "R$ " + f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def read_cents(text):
        raw = str(text or "0").strip()
        if not raw:
            return 0
        raw = raw.replace("R$", "").replace(" ", "")
        if not re.fullmatch(r"\d[\d.,]*", raw):
            raise HTTPException(400, "Valor monetário inválido")
        if "," in raw:
            raw = raw.replace(".", "").replace(",", ".")
        elif raw.count(".") > 1:
            raw = raw.replace(".", "")
        try:
            amount = Decimal(raw)
        except InvalidOperation:
            raise HTTPException(400, "Valor monetário inválido")
        if amount < 0 or amount > Decimal("99999999.99"):
            raise HTTPException(400, "Valor fora do limite")
        return int((amount * 100).quantize(Decimal("1")))

    def cents_input(cents):
        return f"{Decimal(int(cents or 0))/100:.2f}".replace(".", ",")

    def date_display(date, withtime=True):
        if not date:
            return "—"
        return date.strftime("%d/%m/%Y %H:%M" if withtime else "%d/%m/%Y")

    def select(options, selected="", include_empty=None):
        output = '<option value="">' + esc(include_empty) + '</option>' if include_empty is not None else ""
        for value, title in options:
            output += '<option value="' + esc(value) + '"' + (" selected" if str(value)==str(selected) else "") + '>' + esc(title) + '</option>'
        return output

    def getlead(db, lid):
        lead = db.get(Lead, lid)
        if not lead:
            raise HTTPException(404, "Lead não encontrado")
        return lead

    def page(req, title, content, current="dashboard"):
        response = shell(req, title, content, current)
        body = response.body.decode("utf-8")
        body = body.replace("</head>", '<link rel="stylesheet" href="/assets/commercial.css?v=4"></head>')
        return HTMLResponse(body, status_code=response.status_code)

    def heading(name, desc="", action=""):
        return ('<div class="wc-heading"><div><p class="wc-kicker">WEBCORE / COMERCIAL</p><h1>'
                + esc(name) + '</h1><p>' + esc(desc) + '</p></div>' + action + '</div>')

    def chip(value, tone=""):
        return '<span class="wc-chip '+tone+'">'+esc(value)+'</span>'

    def profile(db, req):
        return user_of(req, db)

    def lead_values(db):
        return {lid: (setup or 0, monthly or 0) for lid,setup,monthly in
                db.query(Deal.lead_id, func.sum(Deal.setup_cents), func.sum(Deal.monthly_cents))
                  .filter(Deal.status != "Perdida").group_by(Deal.lead_id).all()}

    def valid_website_link(url):
        return not url or bool(re.fullmatch(r"https://meet\.google\.com/[a-z0-9-]+(?:\?.*)?", url))

    # ------------------------------------------------------------------
    # KANBAN
    # ------------------------------------------------------------------
    @app.get("/funil")
    def kanban(req: Request, q: str = "", source: str = ""):
        with dbmaker() as db:
            profile(db, req)
            query = db.query(Lead)
            if q.strip():
                t = "%" + q[:80].strip() + "%"
                query = query.filter(or_(Lead.name.ilike(t), Lead.company.ilike(t), Lead.phone.ilike(t)))
            if source in sources:
                query = query.filter(Lead.source == source)
            leads = query.order_by(Lead.created_at.desc()).limit(500).all()
            counts = Counter(l.stage for l in leads)
            values = lead_values(db)
            last = {lead_id: at for lead_id,at in
                    db.query(Message.lead_id, func.max(Message.created_at)).group_by(Message.lead_id).all()}
            columns = ""
            for stage in stages:
                cards = ""
                for lead in leads:
                    if lead.stage != stage:
                        continue
                    setup, recurring = values.get(lead.id, (0,0))
                    tag = ("<span class='wc-value'>" + money(setup) + "</span>") if setup else ""
                    date = date_display(last.get(lead.id) or lead.created_at, withtime=False)
                    cards += ('<article class="wc-kanban-card" draggable="true" data-lead="' + str(lead.id) + '">'
                              + '<div class="wc-card-top"><span class="wc-source">' + esc(lead.source) + '</span><small>' + date + '</small></div>'
                              + '<a class="wc-card-title" href="/inbox?lead=' + str(lead.id) + '">' + esc(lead.company or lead.name) + '</a>'
                              + '<p>' + esc(lead.name) + ' · ' + esc(lead.phone) + '</p>'
                              + '<div class="wc-card-foot">' + tag
                              + '<a href="/negocios?lead=' + str(lead.id) + '">Serviços / valores ↗</a></div>'
                              + '<form method="post" action="/funil/mover" class="wc-card-move">'
                              + csrf_field(req)
                              + '<input type="hidden" name="lead_id" value="' + str(lead.id) + '">'
                              + '<select name="stage" aria-label="Mover lead para outra etapa">'
                              + select([(s,s) for s in stages], stage)
                              + '</select><button title="Mover para a etapa escolhida">Mover</button></form>'
                              + '</article>')
                if not cards:
                    cards = '<div class="wc-col-empty">Arraste um lead para cá</div>'
                columns += ('<section class="wc-kanban-col" data-stage="' + esc(stage) + '">'
                            + '<div class="wc-col-title"><strong>' + esc(stage) + '</strong><span>' + str(counts[stage]) + '</span></div>'
                            + '<div class="wc-dropzone">' + cards + '</div></section>')
            filters = ('<form class="wc-filters" method="get"><input name="q" placeholder="Pesquisar lead ou empresa" value="'
                       + esc(q) + '"><select name="source">'
                       + select([(s,s) for s in sources],source,"Todas as origens")
                       + '</select><button class="wc-btn">Filtrar</button></form>')
            content = heading("Funil comercial", "Arraste os cards ou use o seletor para mudar a etapa.",
                              '<a class="wc-btn primary" href="/leads">+ Novo lead</a>')
            content += filters + '<div class="wc-kanban" id="wc-kanban" data-csrf="' + esc(req.session.get("csrf","")) + '">' + columns + '</div>'
            content += '<script src="/assets/commercial.js?v=3" defer></script>'
            return page(req,"Funil",content,"kanban")

    @app.post("/funil/mover")
    def move(req: Request, lead_id: int=Form(...), stage: str=Form(...), csrf_token: str=Form("",alias="csrf")):
        check_csrf(req,csrf_token)
        with dbmaker() as db:
            user = profile(db,req)
            lead = getlead(db,lead_id)
            if stage not in stages:
                raise HTTPException(400, "Etapa inválida")
            old = lead.stage
            lead.stage = stage
            event(db,lead,user,"lead.etapa",old+" → "+stage)
            db.commit()
            return RedirectResponse("/funil",status_code=303)

    # ------------------------------------------------------------------
    # INBOX: lead list, conversation, outgoing / incoming, template sending
    # ------------------------------------------------------------------
    @app.get("/inbox")
    def inbox(req: Request, lead: int=0, q: str="", only: str="all"):
        with dbmaker() as db:
            profile(db,req)
            sub = db.query(Message.lead_id, func.max(Message.created_at).label("latest")).group_by(Message.lead_id).subquery()
            query = db.query(Lead).outerjoin(sub, sub.c.lead_id == Lead.id)
            if q.strip():
                pattern = "%" + q.strip()[:80] + "%"
                query = query.filter(or_(Lead.name.ilike(pattern),Lead.company.ilike(pattern),Lead.phone.ilike(pattern)))
            if only=="unread":
                reads = {r.lead_id:r.last_read_at for r in db.query(LeadRead).all()}
                all_leads = query.order_by(sub.c.latest.desc(),Lead.created_at.desc()).limit(400).all()
                latest_in = {lid:at for lid,at in db.query(Message.lead_id,func.max(Message.created_at)).filter(Message.direction=="in").group_by(Message.lead_id).all()}
                leads = [l for l in all_leads if latest_in.get(l.id) and (not reads.get(l.id) or latest_in[l.id]>reads[l.id])]
            else:
                leads = query.order_by(sub.c.latest.desc(),Lead.created_at.desc()).limit(400).all()
            active = db.get(Lead,lead) if lead else leads[0] if leads else None
            sidebar = ""
            unread_map = {r.lead_id:r.last_read_at for r in db.query(LeadRead).all()}
            inbound_at = {lid:at for lid,at in db.query(Message.lead_id,func.max(Message.created_at)).filter(Message.direction=="in").group_by(Message.lead_id).all()}
            for item in leads:
                latest = db.query(Message).filter_by(lead_id=item.id).order_by(Message.created_at.desc()).first()
                badge = '<b class="wc-unread">●</b>' if inbound_at.get(item.id) and (not unread_map.get(item.id) or inbound_at[item.id]>unread_map[item.id]) else ""
                sidebar += ('<a class="wc-contact ' + ('selected' if active and active.id==item.id else '') + '" href="/inbox?lead='+str(item.id)+'">'
                            + '<span class="wc-avatar">' + esc((item.company or item.name)[:1].upper()) + '</span>'
                            + '<span class="wc-contact-text"><strong>' + esc(item.company or item.name) + badge
                            + '</strong><small>' + esc((latest.body[:63] if latest else item.phone)) + '</small></span>'
                            + '<span class="wc-contact-time">' + (latest.created_at.strftime("%d/%m %H:%M") if latest else "") + '</span></a>')
            inboxhead = ('<form class="wc-inbox-search" method="get"><input name="q" placeholder="Buscar conversa, telefone, empresa..." value="'+esc(q)+'">'
                         + '<select name="only">'+select([("all","Todas"),("unread","Não lidas")],only)+'</select><button>Buscar</button></form>')
            if not active:
                panel = '<section class="wc-conversation"><div class="wc-empty-chat">Cadastre um lead para iniciar o acompanhamento.</div></section>'
                details = '<aside class="wc-lead-info"><h3>Detalhes do lead</h3><p>Nenhuma conversa selecionada</p></aside>'
            else:
                now=datetime.utcnow()
                in_window=bool(active.last_inbound_at and now-active.last_inbound_at<timedelta(hours=24))
                messages = db.query(Message).filter_by(lead_id=active.id).order_by(Message.created_at).limit(500).all()
                bubbles="".join(bubble(m) for m in messages) or '<div class="wc-empty-chat">Ainda não existem mensagens nesta conversa.</div>'
                existing = db.query(LeadRead).filter_by(lead_id=active.id).first()
                if existing:
                    existing.last_read_at=now
                else:
                    db.add(LeadRead(lead_id=active.id,last_read_at=now))
                db.commit()
                status = chip("Janela de 24h aberta","ok") if in_window else chip("Janela fechada · use template","warn")
                sendform = ('<form class="wc-composer" method="post" action="/leads/'+str(active.id)+'/message">'
                            + csrf_field(req)
                            + '<textarea name="text" maxlength="4000" placeholder="Escreva sua mensagem..." '+("" if in_window else "disabled")+' required></textarea>'
                            + '<button class="wc-btn primary" '+("" if in_window else "disabled")+'>Enviar mensagem ↗</button></form>')
                approved=db.query(Template).filter(Template.meta_approved==True).order_by(Template.name).all()
                template_options=select([(str(t.id),t.name+" · "+t.category) for t in approved])
                template_form=('<form class="wc-template-send" method="post" action="/leads/'+str(active.id)+'/template">'
                               +csrf_field(req)+'<select name="template_id" required>'+template_options+'</select>'
                               +'<button class="wc-btn" '+("" if active.consent and approved else "disabled")+'>Enviar template</button></form>')
                panel=('<section class="wc-conversation"><div class="wc-chat-header"><span class="wc-avatar">'
                        +esc((active.company or active.name)[:1].upper())+'</span><div><strong>'
                        +esc(active.name)+'</strong><small>'+esc(active.phone)+'</small></div><div class="wc-chat-status">'+status+'</div></div>'
                        +'<div class="wc-messages" id="wc-messages" data-lead="'+str(active.id)+'">'+bubbles+'</div>'
                        +'<div class="wc-send-area">'+sendform+'<details><summary>Enviar template aprovado</summary>'
                        +template_form+'<p class="wc-hint">É necessário opt-in registrado, template realmente aprovado e credenciais da Meta. Apenas nome em {{1}}.</p>'
                        +'</details></div></section>')
                deals=db.query(Deal).filter_by(lead_id=active.id).order_by(Deal.id.desc()).all()
                details=('<aside class="wc-lead-info"><h3>Dados do lead</h3>'
                         +'<div class="wc-info-row">Empresa<strong>'+esc(active.company or "—")+'</strong></div>'
                         +'<div class="wc-info-row">Origem<strong>'+esc(active.source)+'</strong></div>'
                         +'<div class="wc-info-row">Etapa<strong>'+esc(active.stage)+'</strong></div>'
                         +'<div class="wc-info-row">Permissão de contato<strong>'+("Sim" if active.consent else "Não")+'</strong></div>'
                         +'<div class="wc-info-row">Entrada<strong>'+date_display(active.created_at)+'</strong></div>'
                         +'<h3>Serviços / oportunidades</h3>'
                         +''.join('<div class="wc-mini-deal"><b>'+esc(d.service_name)+'</b><small>'+money(d.setup_cents)+' · '+money(d.monthly_cents)+'/mês</small></div>' for d in deals)
                         +'<div class="wc-quicklinks"><a class="wc-btn" href="/negocios?lead='+str(active.id)+'">+ Serviço / preço</a>'
                         +'<a class="wc-btn" href="/agenda?lead='+str(active.id)+'">Agendar reunião</a>'
                         +'<a class="wc-btn" href="/leads/'+str(active.id)+'">Ficha completa / notas</a></div></aside>')
            content=heading("Inbox","Mensagens de entrada e saída com histórico por contato.")
            content+='<div class="wc-inbox"><div class="wc-contact-list"><h3>Conversas <span>'+str(len(leads))+'</span></h3>'+inboxhead+sidebar+'</div>'+panel+details+'</div>'
            content+='<script src="/assets/commercial.js?v=3" defer></script>'
            return page(req,"Inbox",content,"inbox")

    def bubble(msg):
        text=esc(msg.body).replace("\n","<br>")
        return ('<div class="wc-msg '+("out" if msg.direction=="out" else "in")+'"><div>'
                +text+'</div><small>'+("Enviada" if msg.direction=="out" else "Recebida")
                +' · '+esc(msg.kind)+' · '+esc(msg.status)+' · '+date_display(msg.created_at)+'</small></div>')

    @app.get("/api/inbox/conversation/{lead_id}")
    def inbox_poll(req: Request, lead_id: int):
        with dbmaker() as db:
            profile(db,req)
            getlead(db,lead_id)
            msgs=db.query(Message).filter_by(lead_id=lead_id).order_by(Message.created_at).limit(500).all()
            return JSONResponse({"html":"".join(bubble(m) for m in msgs),"count":len(msgs)})

    # ------------------------------------------------------------------
    # SERVICE CATALOG
    # ------------------------------------------------------------------
    @app.get("/servicos")
    def services(req: Request):
        with dbmaker() as db:
            u=profile(db,req)
            services=db.query(Service).order_by(Service.active.desc(),Service.name).all()
            rows="".join('<tr><td><b>'+esc(s.name)+'</b><small class="wc-mutedline">'+esc(s.description[:95])+'</small></td>'
                        +'<td>'+esc(s.category)+'</td><td>'+money(s.price_cents)+'</td><td>'+money(s.monthly_cents)+'</td>'
                        +'<td>'+chip("Ativo" if s.active else "Inativo","ok" if s.active else "")+'</td>'
                        +'<td><form method="post" action="/servicos/'+str(s.id)+'/toggle">'+csrf_field(req)
                        +'<button class="wc-btn small" '+("" if u.role=="admin" else "disabled")+'>'
                        +("Inativar" if s.active else "Reativar")+'</button></form></td></tr>' for s in services)
            form=('<form method="post" action="/servicos" class="wc-form-grid">'+csrf_field(req)
                  +'<label>Serviço<input name="name" maxlength="130" placeholder="Landing page profissional" required></label>'
                  +'<label>Categoria<select name="category">'+select([(s,s) for s in ("Landing page","Site institucional","Sistema","CRM","Marketing digital","Manutenção","Outro")])+'</select></label>'
                  +'<label>Valor de implantação (R$)<input name="price" inputmode="decimal" value="0,00" required></label>'
                  +'<label>Mensalidade / recorrência (R$)<input name="monthly" inputmode="decimal" value="0,00" required></label>'
                  +'<label class="full">Descrição<textarea name="description" maxlength="2000" placeholder="O que está incluso no serviço?"></textarea></label>'
                  +'<button class="wc-btn primary" '+("" if u.role=="admin" else "disabled")+'>Cadastrar serviço</button></form>')
            content=heading("Serviços e valores","Catálogo que você vincula às propostas de cada lead e reunião.")
            content+='<div class="wc-section-grid"><section class="wc-box"><h2>Cadastrar serviço</h2>'+form+'</section><section class="wc-box"><h2>Catálogo</h2><div class="wc-table-scroll"><table class="wc-table"><thead><tr><th>Serviço</th><th>Categoria</th><th>Implantação</th><th>Mensal</th><th>Situação</th><th></th></tr></thead><tbody>'+rows+'</tbody></table></div></section></div>'
            return page(req,"Serviços",content,"services")

    @app.post("/servicos")
    def services_create(req: Request, name: str=Form(...),category: str=Form(...),price: str=Form("0"),monthly: str=Form("0"),description: str=Form(""),csrf_token: str=Form("",alias="csrf")):
        check_csrf(req,csrf_token)
        with dbmaker() as db:
            user=profile(db,req)
            if user.role!="admin":
                raise HTTPException(403)
            name=name.strip()[:130]
            if not name:
                raise HTTPException(400,"Nome obrigatório")
            if db.query(Service).filter(func.lower(Service.name)==name.lower()).first():
                return flash("Serviço já cadastrado.", "/servicos")
            db.add(Service(name=name,category=category[:70],description=description[:2000],
                           price_cents=read_cents(price),monthly_cents=read_cents(monthly)))
            db.commit()
            return flash("Serviço cadastrado.", "/servicos")

    @app.post("/servicos/{service_id}/toggle")
    def services_toggle(req: Request,service_id:int,csrf_token:str=Form("",alias="csrf")):
        check_csrf(req,csrf_token)
        with dbmaker() as db:
            user=profile(db,req)
            if user.role!="admin":
                raise HTTPException(403)
            item=db.get(Service,service_id)
            if not item:
                raise HTTPException(404)
            item.active=not item.active
            db.commit()
            return flash("Situação atualizada.","/servicos")

    # ------------------------------------------------------------------
    # DEALS, VALUES PER LEAD, SERVICE LINKAGE
    # ------------------------------------------------------------------
    @app.get("/negocios")
    def deals_page(req:Request,lead:int=0):
        with dbmaker() as db:
            profile(db,req)
            leads=db.query(Lead).order_by(Lead.company,Lead.name).limit(1000).all()
            services=db.query(Service).filter_by(active=True).order_by(Service.name).all()
            entries=db.query(Deal).order_by(Deal.id.desc()).limit(300).all()
            if lead:
                entries=[d for d in entries if d.lead_id==lead]
            lookup={x.id:x for x in leads}
            rows="".join('<tr><td><a href="/inbox?lead='+str(d.lead_id)+'">'+esc((lookup[d.lead_id].company or lookup[d.lead_id].name) if d.lead_id in lookup else str(d.lead_id))+'</a></td>'
                        +'<td><b>'+esc(d.service_name)+'</b><small class="wc-mutedline">'+esc(d.notes[:90])+'</small></td>'
                        +'<td>'+money(d.setup_cents)+'</td><td>'+money(d.monthly_cents)+'</td>'
                        +'<td><form class="wc-inline" method="post" action="/negocios/'+str(d.id)+'/status">'+csrf_field(req)
                        +'<select name="status">'+select([(v,v) for v in ("Em negociação","Ganha","Perdida")],d.status)+'</select><button class="wc-btn small">Salvar</button></form></td></tr>' for d in entries)
            lead_opts=select([(str(x.id),(x.company or x.name)+" · "+x.name) for x in leads],str(lead))
            services_opt=select([(str(s.id),s.name+" ("+money(s.price_cents)+")") for s in services],include_empty="Escolher serviço cadastrado")
            form=('<form method="post" action="/negocios" class="wc-form-grid">'+csrf_field(req)
                  +'<label>Lead / empresa<select name="lead_id" required>'+lead_opts+'</select></label>'
                  +'<label>Serviço<select name="service_id" id="wc-deal-service">'+services_opt+'</select></label>'
                  +'<label>Valor da proposta (R$)<input name="setup" id="wc-deal-price" inputmode="decimal" value="0,00" required></label>'
                  +'<label>Recorrência mensal (R$)<input name="monthly" id="wc-deal-monthly" inputmode="decimal" value="0,00" required></label>'
                  +'<label class="full">Observações / personalização<textarea name="notes" maxlength="2500" placeholder="Ex.: 2 unidades no mesmo site, páginas, integrações, prazo..."></textarea></label>'
                  +'<button class="wc-btn primary">Vincular serviço ao lead</button></form>')
            catalog=json.dumps({str(s.id):{"setup":cents_input(s.price_cents),"monthly":cents_input(s.monthly_cents)} for s in services})
            content=heading("Propostas e valores","Valores por lead, serviços associados e andamento da negociação.",
                            '<a href="/servicos" class="wc-btn">Gerenciar catálogo</a>')
            content+='<div class="wc-section-grid"><section class="wc-box"><h2>Adicionar serviço à proposta</h2>'+form+'</section><section class="wc-box"><h2>Oportunidades</h2><div class="wc-table-scroll"><table class="wc-table"><thead><tr><th>Lead</th><th>Serviço</th><th>Implantação</th><th>Mensal</th><th>Etapa</th></tr></thead><tbody>'+rows+'</tbody></table></div></section></div>'
            content+='<script>window.wcServiceCatalog='+catalog+';</script><script src="/assets/commercial.js?v=3" defer></script>'
            return page(req,"Propostas",content,"deals")

    @app.post("/negocios")
    def deals_create(req:Request,lead_id:int=Form(...),service_id:str=Form(""),setup:str=Form("0"),monthly:str=Form("0"),notes:str=Form(""),csrf_token:str=Form("",alias="csrf")):
        check_csrf(req,csrf_token)
        with dbmaker() as db:
            user=profile(db,req)
            lead=getlead(db,lead_id)
            sid=int(service_id) if service_id.isdigit() else 0
            service=db.get(Service,sid) if sid else None
            if not service or not service.active:
                raise HTTPException(400,"Escolha um serviço ativo")
            item=Deal(lead_id=lead_id,service_id=service.id,service_name=service.name,
                      setup_cents=read_cents(setup),monthly_cents=read_cents(monthly),
                      notes=notes.strip()[:2500])
            db.add(item)
            event(db,lead,user,"proposta.servico",service.name+" · "+money(item.setup_cents))
            db.commit()
            return flash("Serviço e valores associados ao lead.","/negocios?lead="+str(lead_id))

    @app.post("/negocios/{deal_id}/status")
    def deals_status(req:Request,deal_id:int,status:str=Form(...),csrf_token:str=Form("",alias="csrf")):
        check_csrf(req,csrf_token)
        with dbmaker() as db:
            user=profile(db,req)
            item=db.get(Deal,deal_id)
            if not item:
                raise HTTPException(404)
            if status not in ("Em negociação","Ganha","Perdida"):
                raise HTTPException(400)
            item.status=status
            lead=getlead(db,item.lead_id)
            if status=="Ganha":
                lead.stage="Fechado"
            event(db,lead,user,"proposta.status",status+" · "+item.service_name)
            db.commit()
            return flash("Proposta atualizada.","/negocios?lead="+str(lead.id))

    # ------------------------------------------------------------------
    # MEETINGS: associated service + negotiated setup & recurring amounts
    # ------------------------------------------------------------------
    @app.get("/agenda")
    def calendar(req:Request, lead:int=0):
        with dbmaker() as db:
            profile(db,req)
            leads=db.query(Lead).order_by(Lead.company,Lead.name).limit(1000).all()
            catalog=db.query(Service).filter_by(active=True).order_by(Service.name).all()
            meetings=db.query(Appointment).order_by(Appointment.starts_at.desc()).limit(250).all()
            extra={m.meeting_id:m for m in db.query(MeetingInfo).all()}
            lookup={x.id:x for x in leads}
            rows=""
            for meeting in meetings:
                l=lookup.get(meeting.lead_id)
                meta=extra.get(meeting.id)
                meets=('<a href="'+esc(meeting.meet_url)+'" rel="noopener noreferrer" target="_blank">Abrir Meet ↗</a>' if meeting.meet_url else "A definir")
                rows+=('<tr><td><b>'+esc(l.company or l.name if l else "Lead")+'</b><small class="wc-mutedline">'+esc(l.name if l else "")+'</small></td>'
                       +'<td>'+date_display(meeting.starts_at)+'</td><td>'+esc(meta.service_name if meta else "A definir")+'</td>'
                       +'<td>'+money(meta.expected_cents if meta else 0)+'</td>'
                       +'<td>'+money(meta.monthly_cents if meta else 0)+'</td><td>'+meets+'</td></tr>')
            lead_opts=select([(str(x.id),(x.company or x.name)+" · "+x.name) for x in leads],str(lead))
            catalog_opts=select([(str(s.id),s.name) for s in catalog],include_empty="Serviço a definir")
            form=('<form method="post" action="/agenda" class="wc-form-grid">'+csrf_field(req)
                  +'<label>Empresa / Lead<select name="lead_id" required>'+lead_opts+'</select></label>'
                  +'<label>Serviço a apresentar<select name="service_id" id="wc-meeting-service">'+catalog_opts+'</select></label>'
                  +'<label>Data / hora em Brasília<input name="starts_at" type="datetime-local" required></label>'
                  +'<label>Assunto<input name="subject" maxlength="150" value="Apresentação da proposta" required></label>'
                  +'<label>Valor estimado do projeto (R$)<input name="expected" id="wc-meeting-price" inputmode="decimal" value="0,00" required></label>'
                  +'<label>Mensalidade prevista (R$)<input name="monthly" id="wc-meeting-monthly" inputmode="decimal" value="0,00" required></label>'
                  +'<label class="full">Link Google Meet<input name="meet_url" type="url" maxlength="500" placeholder="https://meet.google.com/xxx-xxxx-xxx"></label>'
                  +'<label class="full">Detalhes da reunião<textarea name="notes" maxlength="2000" placeholder="Objetivo, dificuldades da empresa, orçamento discutido..."></textarea></label>'
                  +'<button class="wc-btn primary">Agendar reunião</button></form>')
            meta=json.dumps({str(s.id):{"setup":cents_input(s.price_cents),"monthly":cents_input(s.monthly_cents)} for s in catalog})
            content=heading("Reuniões e apresentações","Cada reunião guarda empresa, serviço, valores e link do Meet.")
            content+='<div class="wc-section-grid"><section class="wc-box"><h2>Nova reunião</h2>'+form+'</section><section class="wc-box"><h2>Agenda comercial</h2><div class="wc-table-scroll"><table class="wc-table"><thead><tr><th>Lead</th><th>Data</th><th>Serviço</th><th>Projeto</th><th>Mensal</th><th>Meet</th></tr></thead><tbody>'+rows+'</tbody></table></div></section></div>'
            content+='<script>window.wcServiceCatalog='+meta+';</script><script src="/assets/commercial.js?v=3" defer></script>'
            return page(req,"Agenda",content,"meetings")

    @app.post("/agenda")
    def meeting_create(req:Request,lead_id:int=Form(...),service_id:str=Form(""),starts_at:str=Form(...),
                       subject:str=Form(...),expected:str=Form("0"),monthly:str=Form("0"),
                       meet_url:str=Form(""),notes:str=Form(""),csrf_token:str=Form("",alias="csrf")):
        check_csrf(req,csrf_token)
        if not valid_website_link(meet_url):
            raise HTTPException(400,"O link deve ser um Meet válido")
        try:
            dt=datetime.fromisoformat(starts_at)
        except ValueError:
            raise HTTPException(400,"Data inválida")
        if not subject.strip():
            raise HTTPException(400,"Assunto é obrigatório")
        with dbmaker() as db:
            user=profile(db,req)
            lead=getlead(db,lead_id)
            service=db.get(Service,int(service_id)) if service_id.isdigit() else None
            meeting=Appointment(lead_id=lead_id,subject=subject.strip()[:150],starts_at=dt,meet_url=meet_url[:500])
            db.add(meeting)
            db.flush()
            value=MeetingInfo(meeting_id=meeting.id,service_name=service.name if service else "A definir",
                              expected_cents=read_cents(expected),monthly_cents=read_cents(monthly),
                              notes=notes[:2000])
            db.add(value)
            lead.stage="Reunião marcada"
            event(db,lead,user,"reuniao.agendada",subject+" · "+value.service_name+" · "+money(value.expected_cents))
            db.commit()
            return flash("Reunião vinculada ao lead com serviço e valores.","/agenda?lead="+str(lead_id))

    # ------------------------------------------------------------------
    # REPORTING: actual inbound/outbound counts and monetary pipeline
    # ------------------------------------------------------------------
    @app.get("/metricas")
    def metrics(req: Request, month:str=""):
        with dbmaker() as db:
            profile(db,req)
            if not re.fullmatch(r"\d{4}-\d{2}",month or ""):
                month=datetime.now().strftime("%Y-%m")
            try:
                start=datetime.strptime(month+"-01","%Y-%m-%d")
            except ValueError:
                month=datetime.now().strftime("%Y-%m")
                start=datetime.strptime(month+"-01","%Y-%m-%d")
            end=(start.replace(year=start.year+1,month=1) if start.month==12
                 else start.replace(month=start.month+1))
            leads=db.query(Lead).filter(Lead.created_at>=start,Lead.created_at<end).all()
            messages=db.query(Message).filter(Message.created_at>=start,Message.created_at<end).all()
            meetings=db.query(Appointment).filter(Appointment.starts_at>=start,Appointment.starts_at<end).all()
            inbound=[m for m in messages if m.direction=="in"]
            outbound=[m for m in messages if m.direction=="out"]
            templates=[m for m in outbound if m.kind=="template"]
            unique_repliers=len({m.lead_id for m in inbound})
            responders=set(m.lead_id for m in inbound)
            templated=set(m.lead_id for m in templates)
            replied_after=set()
            bylead=defaultdict(list)
            for m in messages:
                bylead[m.lead_id].append(m)
            for lid,items in bylead.items():
                if any(a.kind=="template" and a.direction=="out" and any(b.direction=="in" and b.created_at>=a.created_at for b in items) for a in items):
                    replied_after.add(lid)
            source_count=Counter(l.source for l in leads)
            won=db.query(Deal).join(Lead,Deal.lead_id==Lead.id).filter(Deal.status=="Ganha",Lead.created_at>=start,Lead.created_at<end).all()
            open_deals=db.query(Deal).join(Lead,Deal.lead_id==Lead.id).filter(Deal.status=="Em negociação",Lead.created_at>=start,Lead.created_at<end).all()
            won_setup=sum(x.setup_cents for x in won)
            won_monthly=sum(x.monthly_cents for x in won)
            potential=sum(x.setup_cents for x in open_deals)
            lost=sum(1 for l in leads if l.stage=="Perdido")
            closed=sum(1 for l in leads if l.stage=="Fechado")
            rate=(len(replied_after)/len(templated)*100 if templated else 0)
            items=[("Leads recebidos",len(leads),"Entradas de leads no período"),
                   ("Mensagens recebidas",len(inbound),"WhatsApp / contatos de entrada"),
                   ("Mensagens enviadas",len(outbound),"Saídas registradas pela API"),
                   ("Templates enviados",len(templates),"Contatos iniciados por template"),
                   ("Leads que responderam",unique_repliers,"Respostas recebidas no período"),
                   ("Retorno de template",f"{rate:.1f}%","Leads com resposta após template no mês"),
                   ("Reuniões marcadas",len(meetings),"Por data de reunião"),
                   ("Negócios fechados",closed,"Leads na etapa Fechado"),
                   ("Receita negociada ganha",money(won_setup),"Soma de valores de propostas ganhas"),
                   ("Recorrência ganha",money(won_monthly),"Soma mensal de propostas ganhas"),
                   ("Pipeline aberto",money(potential),"Propostas ainda em negociação"),
                   ("Perdidos",lost,"Leads na etapa Perdido")]
            cards="".join('<div class="wc-kpi"><small>'+esc(label)+'</small><strong>'+esc(value)+'</strong><p>'+esc(desc)+'</p></div>' for label,value,desc in items)
            maxcount=max([1, *source_count.values()])
            sources_html="".join('<div class="wc-source-bar"><span>'+esc(s)+'</span><div><i style="width:'+str(round(100*n/maxcount))+'%"></i></div><b>'+str(n)+'</b></div>' for s,n in source_count.most_common())
            stage_count=Counter(l.stage for l in leads)
            steps="".join('<div class="wc-stage-stat"><span>'+esc(s)+'</span><strong>'+str(stage_count[s])+'</strong></div>' for s in stages)
            monthlydaily=Counter(l.created_at.strftime("%d/%m") for l in leads)
            chart="".join('<div class="wc-tiny-bar"><span style="height:'+str(8+int(100*count/max(monthlydaily.values())))+'px"></span><small>'+esc(day)+'</small></div>' for day,count in sorted(monthlydaily.items(),key=lambda v:datetime.strptime(v[0],"%d/%m").day))
            content=heading("Métricas comerciais","Entradas, saídas, respostas, reuniões, serviços e valores reais cadastrados.")
            content+='<form class="wc-filters" method="get"><label>Competência <input type="month" name="month" value="'+esc(month)+'"></label><button class="wc-btn primary">Atualizar período</button></form>'
            content+='<div class="wc-kpis">'+cards+'</div><div class="wc-metrics-lower"><section class="wc-box"><h2>Leads por origem</h2>'+sources_html+'</section><section class="wc-box"><h2>Funil por etapa</h2>'+steps+'</section></div>'
            content+='<section class="wc-box"><h2>Entradas de leads por dia</h2><div class="wc-tiny-chart">'+chart+'</div></section>'
            content+='<p class="wc-hint">Valores são somas de serviços e propostas registrados no CRM, não faturamento confirmado em banco. O retorno de template considera respostas posteriores no mês e pode não indicar causalidade da campanha; entrega/leitura depende de status recebidos da Meta.</p>'
            return page(req,"Métricas",content,"metrics")
