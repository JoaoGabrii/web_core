"""WebCore CRM — isolated MVP, independent from CRM Unifatecie.
Requires own PostgreSQL in Railway. No live WhatsApp sends without Meta credentials.
"""
import hashlib
import hmac
import html
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus

import httpx
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, create_engine, func
from sqlalchemy.orm import declarative_base, sessionmaker
from starlette.middleware.sessions import SessionMiddleware

ROOT = os.path.dirname(os.path.abspath(__file__))
URL = os.getenv("DATABASE_URL", "sqlite:///" + os.path.join(ROOT, "webcore_crm.sqlite3"))
if URL.startswith("postgres://"):
    URL = "postgresql+psycopg://" + URL[len("postgres://"):]
elif URL.startswith("postgresql://"):
    URL = "postgresql+psycopg://" + URL[len("postgresql://"):]
engine = create_engine(URL, connect_args={"check_same_thread": False} if URL.startswith("sqlite") else {}, pool_pre_ping=True)
DB = sessionmaker(engine, expire_on_commit=False)
Base = declarative_base()

STAGES = ("Novo", "Em contato", "Reunião marcada", "Proposta enviada", "Fechado", "Perdido")
SOURCES = ("Prospecção", "Instagram", "Google", "Meta", "Indicação", "Site", "Outro")


class User(Base):
    __tablename__ = "wc_users"
    id = Column(Integer, primary_key=True)
    email = Column(String(190), unique=True, nullable=False)
    name = Column(String(120), nullable=False)
    password_hash = Column(String(200), nullable=False)
    role = Column(String(20), nullable=False, default="operador")
    active = Column(Boolean, default=True)


class Lead(Base):
    __tablename__ = "wc_leads"
    id = Column(Integer, primary_key=True)
    name = Column(String(140), nullable=False)
    phone = Column(String(25), unique=True, nullable=False)
    company = Column(String(150), default="")
    source = Column(String(50), nullable=False, default="Prospecção")
    stage = Column(String(40), nullable=False, default="Novo")
    owner_id = Column(Integer, ForeignKey("wc_users.id"), nullable=True)
    consent = Column(Boolean, nullable=False, default=False)
    consent_source = Column(String(180), default="")
    last_inbound_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Message(Base):
    __tablename__ = "wc_messages"
    id = Column(Integer, primary_key=True)
    lead_id = Column(Integer, ForeignKey("wc_leads.id"), nullable=False, index=True)
    direction = Column(String(8), nullable=False)
    kind = Column(String(20), nullable=False)
    body = Column(Text, nullable=False)
    status = Column(String(25), default="received")
    provider_id = Column(String(180), nullable=True, unique=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Note(Base):
    __tablename__ = "wc_notes"
    id = Column(Integer, primary_key=True)
    lead_id = Column(Integer, ForeignKey("wc_leads.id"), nullable=False)
    author_id = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class Appointment(Base):
    __tablename__ = "wc_appointments"
    id = Column(Integer, primary_key=True)
    lead_id = Column(Integer, ForeignKey("wc_leads.id"), nullable=False)
    subject = Column(String(150), nullable=False)
    starts_at = Column(DateTime, nullable=False)
    meet_url = Column(String(500), default="")
    result = Column(String(30), default="Agendada")
    created_at = Column(DateTime, default=datetime.utcnow)


class Template(Base):
    __tablename__ = "wc_templates"
    id = Column(Integer, primary_key=True)
    name = Column(String(128), unique=True, nullable=False)
    language = Column(String(15), default="pt_BR")
    category = Column(String(20), default="MARKETING")
    body = Column(Text, nullable=False)
    meta_approved = Column(Boolean, default=False)


class Event(Base):
    __tablename__ = "wc_events"
    id = Column(Integer, primary_key=True)
    lead_id = Column(Integer, ForeignKey("wc_leads.id"), nullable=False)
    user_id = Column(Integer, nullable=True)
    action = Column(String(80), nullable=False)
    detail = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000)
    return salt.hex() + ":" + digest.hex()


def verify_password(password, stored):
    try:
        salt, expected = stored.split(":", 1)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 310000)
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


def utcnow():
    return datetime.utcnow()


def normalize_phone(s):
    digits = re.sub(r"\D", "", s or "")
    if len(digits) in (10, 11):
        digits = "55" + digits
    if not 12 <= len(digits) <= 15:
        raise HTTPException(400, "Telefone inválido. Informe DDD e número.")
    return digits


app = FastAPI(title="WebCore CRM", docs_url=None, redoc_url=None)
secret = os.getenv("SESSION_SECRET") or secrets.token_hex(32)
# SessionMiddleware is installed LAST, so it wraps the authentication gate.
app.mount("/assets", StaticFiles(directory=os.path.join(ROOT, "assets")), name="assets")


@app.on_event("startup")
def initialize():
    if os.getenv("RAILWAY_ENVIRONMENT") and not os.getenv("SESSION_SECRET"):
        raise RuntimeError("Configure SESSION_SECRET no Railway antes do deploy")
    Base.metadata.create_all(engine)
    email = (os.getenv("ADMIN_BOOTSTRAP_EMAIL") or "").strip().lower()
    password = os.getenv("ADMIN_BOOTSTRAP_PASSWORD") or ""
    if email and len(password) >= 12:
        with DB() as db:
            if not db.query(User).filter_by(email=email).first():
                db.add(User(email=email, name="Administrador WebCore", password_hash=password_hash(password), role="admin", active=True))
                db.commit()


@app.middleware("http")
async def gate(req, call_next):
    path = req.url.path
    if path in ("/login", "/healthz", "/webhook/whatsapp") or path.startswith("/assets/"):
        return await call_next(req)
    if not req.session.get("uid"):
        return RedirectResponse("/login", status_code=303)
    return await call_next(req)


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def csrf(req):
    if "csrf" not in req.session:
        req.session["csrf"] = secrets.token_hex(24)
    return req.session["csrf"]


def csrf_field(req):
    return '<input type="hidden" name="csrf" value="' + esc(csrf(req)) + '">'


def check_csrf(req, value):
    if not value or not hmac.compare_digest(str(value), str(req.session.get("csrf", ""))):
        raise HTTPException(403, "Solicitação não autorizada")


def user_of(req, db):
    user = db.get(User, req.session.get("uid"))
    if not user or not user.active:
        raise HTTPException(401, "Acesso não autorizado")
    return user


def event(db, lead, user, action, detail=""):
    db.add(Event(lead_id=lead.id, user_id=user.id if user else None, action=action, detail=detail[:2000]))


def flash(message, path):
    return RedirectResponse(path + ("&" if "?" in path else "?") + "notice=" + quote_plus(message), status_code=303)


def shell(req, title, inner, current="", public=False):
    top = '<img class="wc-logo-symbol" src="/assets/webcore-orbit.webp?v=official-1" width="52" height="52" alt="" decoding="async"><span class="brandname">webcore <small>CRM</small></span>'
    items = [("Métricas", "/metricas", "metrics"), ("Inbox", "/inbox", "inbox"), ("Funil", "/funil", "kanban"), ("Leads", "/leads", "leads"), ("Propostas", "/negocios", "deals"), ("Serviços", "/servicos", "services"), ("Reuniões", "/agenda", "meetings"), ("Templates", "/templates", "templates"), ("Equipe", "/team", "team"), ("Minha conta", "/account", "account")]
    navigation = "".join('<a href="' + url + '" class="' + ("active" if key == current else "") + '">' + name + "</a>" for name, url, key in items)
    nav = "" if public else '<aside class="sidebar"><div class="sidebrand">' + top + '</div><nav>' + navigation + '</nav><form method="post" action="/logout">' + csrf_field(req) + '<button class="logout">Sair</button></form></aside>'
    msg = req.query_params.get("notice", "")
    notice = ('<div class="notice">' + esc(msg) + '</div>') if msg else ""
    return HTMLResponse('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#101827"><title>' + esc(title) + ' — WebCore CRM</title><link rel="icon" type="image/svg+xml" href="/assets/webcore-orbit.svg?v=official-1"><link rel="icon" type="image/webp" href="/assets/webcore-orbit.webp?v=official-1"><link rel="stylesheet" href="/assets/site.css?v=brand-1"></head><body><div class="app">' + nav + '<main class="' + ("public" if public else "content") + '">' + notice + inner + '</main></div></body></html>')


def header(title, subtitle, actions=""):
    return '<div class="head"><div><p class="overline">WEBCORE / OPERAÇÃO COMERCIAL</p><h1>' + title + '</h1><p class="muted">' + subtitle + '</p></div><div class="actions">' + actions + "</div></div>"


def options(vals, selected=""):
    return "".join('<option value="' + esc(x) + '"' + (" selected" if str(x) == str(selected) else "") + ">" + esc(x) + "</option>" for x in vals)


@app.get("/healthz")
def health():
    return {"ok": True, "app": "webcore-crm"}


@app.get("/login")
def login_form(req: Request):
    inner = '<section class="login"><div class="logo"><img class="wc-login-symbol" src="/assets/webcore-orbit.webp?v=official-1" width="74" height="74" alt="Símbolo orbital WebCore"><span>webcore <b>CRM</b></span></div><h1>Acesse seu painel</h1><p>Gestão de oportunidades, conversas e reuniões.</p><form method="post" action="/login">' + csrf_field(req) + '<label>E-mail<input type="email" name="email" required autocomplete="username"></label><label>Senha<input type="password" name="password" required autocomplete="current-password"></label><button class="primary">Entrar</button></form><small>Um ambiente privado da WebCore.</small></section>'
    return shell(req, "Entrar", inner, public=True)


@app.post("/login")
def login(req: Request, email: str = Form(...), password: str = Form(...), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        u = db.query(User).filter_by(email=email.strip().lower(), active=True).first()
        if not u or not verify_password(password, u.password_hash):
            return HTMLResponse('<meta charset="utf-8"><p>Login inválido. <a href="/login">Tentar novamente</a>.</p>', status_code=401)
        req.session.clear()
        req.session["uid"] = u.id
        req.session["csrf"] = secrets.token_hex(24)
        return RedirectResponse("/", status_code=303)


@app.post("/logout")
def logout(req: Request, csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    req.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/")
def dashboard(req: Request):
    return RedirectResponse("/metricas", status_code=303)
    with DB() as db:
        user_of(req, db)
        total = db.query(func.count(Lead.id)).scalar() or 0
        meetings = db.query(func.count(Appointment.id)).scalar() or 0
        closed = db.query(func.count(Lead.id)).filter(Lead.stage == "Fechado").scalar() or 0
        inbound = {x[0] for x in db.query(Message.lead_id).filter(Message.direction == "in").distinct().all()}
        sent = db.query(func.count(Message.id)).filter(Message.direction == "out", Message.kind == "template", Message.status != "failed").scalar() or 0
        sent_leads = {x[0] for x in db.query(Message.lead_id).filter(Message.direction == "out", Message.kind == "template", Message.status != "failed").distinct().all()}
        replied = len(sent_leads & inbound)
        rate = (100 * replied / len(sent_leads)) if sent_leads else 0
        cards = [("Leads cadastrados", total), ("Leads que responderam", len(inbound)), ("Reuniões criadas", meetings), ("Negócios fechados", closed), ("Templates enviados", sent), ("Retorno após template*", f"{rate:.1f}%")]
        stats = "".join('<div class="stat"><span>' + esc(name) + '</span><strong>' + esc(value) + '</strong></div>' for name, value in cards)
        stage_stats = "".join('<div class="stageitem"><span>' + esc(s) + '</span><b>' + str(db.query(func.count(Lead.id)).filter(Lead.stage == s).scalar() or 0) + '</b></div>' for s in STAGES)
        recent = db.query(Lead).order_by(Lead.created_at.desc()).limit(10).all()
        rows = "".join('<tr><td><a href="/leads/' + str(l.id) + '">' + esc(l.name) + '</a><div class="tiny">' + esc(l.company) + '</div></td><td>' + esc(l.source) + '</td><td><span class="pill">' + esc(l.stage) + '</span></td></tr>' for l in recent)
        inner = header("Visão geral", "Acompanhe cada contato, da primeira mensagem ao fechamento.", '<a class="primary link" href="/leads">Ver leads</a>')
        inner += '<div class="stats">' + stats + '</div><div class="twocol"><section class="panel"><h2>Funil comercial</h2>' + stage_stats + '</section><section class="panel"><h2>Últimos leads</h2><table><thead><tr><th>Empresa / contato</th><th>Origem</th><th>Etapa</th></tr></thead><tbody>' + rows + '</tbody></table></section></div><p class="fine">*Retorno: leads com alguma resposta registrada e que receberam ao menos um template. Ainda não é uma análise causal por campanha.</p>'
        return shell(req, "Painel", inner, "dashboard")


@app.get("/leads")
def leads_list(req: Request, q: str = "", stage: str = ""):
    with DB() as db:
        user_of(req, db)
        query = db.query(Lead)
        if q.strip():
            token = "%" + q.strip()[:80] + "%"
            query = query.filter((Lead.name.ilike(token)) | (Lead.company.ilike(token)) | (Lead.phone.ilike(token)))
        if stage in STAGES:
            query = query.filter(Lead.stage == stage)
        leads = query.order_by(Lead.created_at.desc()).limit(300).all()
        rows = "".join('<tr><td><a href="/leads/' + str(l.id) + '">' + esc(l.name) + '</a><span class="tiny">' + esc(l.company) + '</span></td><td>' + esc(l.phone) + '</td><td>' + esc(l.source) + '</td><td><span class="pill">' + esc(l.stage) + '</span></td><td>' + ("Sim" if l.consent else "Não") + '</td></tr>' for l in leads)
        inner = header("Leads", "Pesquise contatos, acompanhe o funil e registre novos interessados.")
        inner += '<div class="twocol"><section class="panel"><h2>Novo lead</h2><form method="post" action="/leads/new">' + csrf_field(req) + '<label>Nome<input name="name" required maxlength="140"></label><label>Empresa<input name="company" maxlength="150"></label><label>WhatsApp com DDD<input name="phone" required placeholder="(18) 99999-9999"></label><label>Origem<select name="source">' + options(SOURCES) + '</select></label><button class="primary">Cadastrar</button></form></section><section class="panel"><h2>Lista de contatos</h2><form class="filters" method="get"><input name="q" placeholder="Nome, empresa ou telefone" value="' + esc(q) + '"><select name="stage"><option value="">Todas as etapas</option>' + options(STAGES, stage) + '</select><button>Filtrar</button></form><div class="scroll"><table><thead><tr><th>Contato</th><th>Telefone</th><th>Origem</th><th>Etapa</th><th>Opt-in</th></tr></thead><tbody>' + rows + '</tbody></table></div></section></div>'
        return shell(req, "Leads", inner, "leads")


@app.post("/leads/new")
def leads_new(req: Request, name: str = Form(...), company: str = Form(""), phone: str = Form(...), source: str = Form("Prospecção"), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        u = user_of(req, db)
        number = normalize_phone(phone)
        found = db.query(Lead).filter_by(phone=number).first()
        if found:
            return flash("Telefone já cadastrado. Lead existente aberto.", "/leads/" + str(found.id))
        lead = Lead(name=name.strip()[:140], company=company.strip()[:150], phone=number, source=source if source in SOURCES else "Outro", owner_id=u.id)
        if not lead.name:
            raise HTTPException(400, "Nome obrigatório")
        db.add(lead)
        db.flush()
        event(db, lead, u, "lead.criado", "Origem: " + lead.source)
        db.commit()
        return flash("Lead cadastrado com sucesso.", "/leads/" + str(lead.id))


def send_meta(payload):
    token = os.getenv("META_ACCESS_TOKEN", "").strip()
    phone_id = os.getenv("META_PHONE_NUMBER_ID", "").strip()
    if not token or not phone_id:
        raise ValueError("Integração WhatsApp ainda não configurada no Railway")
    version = os.getenv("META_GRAPH_VERSION", "v23.0")
    url = "https://graph.facebook.com/" + version + "/" + phone_id + "/messages"
    try:
        r = httpx.post(url, json=payload, headers={"Authorization": "Bearer " + token}, timeout=20.0)
    except httpx.HTTPError as ex:
        raise ValueError("Falha de conexão com a API WhatsApp") from ex
    if r.status_code >= 400:
        raise ValueError("A API WhatsApp recusou o envio (HTTP " + str(r.status_code) + ")")
    return r.json().get("messages", [{}])[0].get("id")


@app.get("/leads/{lead_id}")
def lead_detail(req: Request, lead_id: int):
    with DB() as db:
        user_of(req, db)
        lead = db.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404)
        msgs = db.query(Message).filter_by(lead_id=lead.id).order_by(Message.created_at).limit(300).all()
        notes = db.query(Note).filter_by(lead_id=lead.id).order_by(Note.created_at.desc()).limit(30).all()
        events = db.query(Event).filter_by(lead_id=lead.id).order_by(Event.created_at.desc()).limit(20).all()
        templates = db.query(Template).filter(Template.meta_approved == True).order_by(Template.name).all()
        can_text = bool(lead.last_inbound_at and utcnow() - lead.last_inbound_at < timedelta(hours=24))
        msg_html = "".join('<div class="bubble ' + ("out" if m.direction == "out" else "in") + '"><div>' + esc(m.body) + '</div><small>' + esc(m.kind) + ' · ' + esc(m.status) + ' · ' + m.created_at.strftime("%d/%m %H:%M") + '</small></div>' for m in msgs) or '<p class="muted">Nenhuma mensagem registrada.</p>'
        notes_html = "".join('<p class="noteline">' + esc(n.content) + '<small>' + n.created_at.strftime("%d/%m %H:%M") + '</small></p>' for n in notes)
        events_html = "".join('<p class="eventline">' + esc(x.action) + '<small>' + x.created_at.strftime("%d/%m %H:%M") + '</small></p>' for x in events)
        opts = "".join('<option value="' + str(x.id) + '">' + esc(x.name) + ' (' + esc(x.category) + ')</option>' for x in templates)
        inner = header(esc(lead.name), esc(lead.company or "Contato") + " · " + esc(lead.phone), '<a href="/leads" class="outline link">Voltar</a>')
        inner += '<div class="twocol"><section class="panel"><h2>Atendimento WhatsApp</h2><div class="conversation">' + msg_html + '</div>'
        inner += '<form method="post" action="/leads/' + str(lead.id) + '/message">' + csrf_field(req) + '<label>Responder mensagem<input name="text" required maxlength="4000" placeholder="' + ("Escreva sua mensagem" if can_text else "Aguarde mensagem do cliente ou use template") + '"' + ("" if can_text else " disabled") + '></label><button class="primary"' + ("" if can_text else " disabled") + '>Enviar mensagem</button></form>'
        inner += '<hr><h3>Enviar template aprovado</h3><form method="post" action="/leads/' + str(lead.id) + '/template">' + csrf_field(req) + '<select name="template_id" required>' + (opts or '<option value="">Nenhum template registrado como aprovado</option>') + '</select><button class="outline" ' + ("" if lead.consent and templates else "disabled") + '>Enviar template</button></form><p class="fine">Templates exigem permissão de contato e aprovação real na Meta. Fora da janela de 24h, mensagens livres não são enviadas.</p></section>'
        inner += '<section class="panel"><h2>Ficha do lead</h2><p><b>Origem:</b> ' + esc(lead.source) + '</p><p><b>Atendimento livre:</b> ' + ("janela de 24h aberta" if can_text else "janela fechada") + '</p>'
        inner += '<form method="post" action="/leads/' + str(lead.id) + '/stage">' + csrf_field(req) + '<label>Etapa do funil<select name="stage">' + options(STAGES, lead.stage) + '</select></label><button>Atualizar etapa</button></form>'
        inner += '<form method="post" action="/leads/' + str(lead.id) + '/consent">' + csrf_field(req) + '<label>Permissão para mensagens comerciais<select name="consent">' + options(("Não", "Sim"), "Sim" if lead.consent else "Não") + '</select></label><label>Origem e data do consentimento<input name="consent_source" maxlength="180" value="' + esc(lead.consent_source) + '" placeholder="Ex.: formulário do site, 03/12/2026"></label><button>Salvar permissão</button></form><p class="fine">Não marque Sim sem consentimento comprovável.</p>'
        inner += '<hr><h3>Notas internas</h3><form method="post" action="/leads/' + str(lead.id) + '/note">' + csrf_field(req) + '<textarea name="content" required maxlength="2000" placeholder="Próxima ação, objeção, orçamento..."></textarea><button>Adicionar nota</button></form>' + notes_html + '<hr><h3>Histórico</h3>' + events_html + '</section></div>'
        return shell(req, lead.name, inner, "leads")


@app.post("/leads/{lead_id}/stage")
def update_stage(req: Request, lead_id: int, stage: str = Form(...), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    if stage not in STAGES:
        raise HTTPException(400)
    with DB() as db:
        u = user_of(req, db)
        lead = db.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404)
        previous = lead.stage
        lead.stage = stage
        event(db, lead, u, "lead.etapa", previous + " → " + stage)
        db.commit()
        return flash("Etapa atualizada.", "/leads/" + str(lead_id))


@app.post("/leads/{lead_id}/consent")
def update_consent(req: Request, lead_id: int, consent: str = Form(...), consent_source: str = Form(""), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        u = user_of(req, db)
        lead = db.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404)
        if consent == "Sim" and not consent_source.strip():
            raise HTTPException(400, "Informe a fonte do consentimento")
        lead.consent = consent == "Sim"
        lead.consent_source = consent_source[:180]
        event(db, lead, u, "lead.optin", "Autorizado" if lead.consent else "Revogado")
        db.commit()
        return flash("Permissão registrada.", "/leads/" + str(lead_id))


@app.post("/leads/{lead_id}/note")
def add_note(req: Request, lead_id: int, content: str = Form(...), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        u = user_of(req, db)
        lead = db.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404)
        db.add(Note(lead_id=lead_id, author_id=u.id, content=content.strip()[:2000]))
        event(db, lead, u, "nota.adicionada")
        db.commit()
        return flash("Nota registrada.", "/leads/" + str(lead_id))


@app.post("/leads/{lead_id}/message")
def send_free_text(req: Request, lead_id: int, text: str = Form(...), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        u = user_of(req, db)
        lead = db.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404)
        if not lead.last_inbound_at or utcnow() - lead.last_inbound_at >= timedelta(hours=24):
            raise HTTPException(400, "Janela de 24 horas encerrada. Utilize template aprovado.")
        if not text.strip() or len(text) > 4000:
            raise HTTPException(400, "Mensagem inválida")
        payload = {"messaging_product":"whatsapp","to":lead.phone,"type":"text","text":{"preview_url":False,"body":text.strip()}}
        try:
            mid = send_meta(payload)
        except ValueError as ex:
            return flash(str(ex), "/leads/" + str(lead_id))
        db.add(Message(lead_id=lead_id, direction="out", kind="text", body=text.strip(), status="sent", provider_id=mid))
        event(db, lead, u, "mensagem.enviada")
        db.commit()
        return flash("Mensagem enviada para a API.", "/leads/" + str(lead_id))


@app.post("/leads/{lead_id}/template")
def send_template(req: Request, lead_id: int, template_id: int = Form(...), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        u = user_of(req, db)
        lead = db.get(Lead, lead_id)
        template = db.get(Template, template_id)
        if not lead or not template or not template.meta_approved:
            raise HTTPException(404)
        if not lead.consent:
            raise HTTPException(400, "Consentimento de contato não registrado.")
        payload = {"messaging_product":"whatsapp", "to":lead.phone, "type":"template", "template":{"name":template.name,"language":{"code":template.language}}}
        if "{{1}}" in template.body:
            payload["template"]["components"] = [{"type":"body","parameters":[{"type":"text","text":lead.name.split()[0]}]}]
        try:
            mid = send_meta(payload)
        except ValueError as ex:
            return flash(str(ex), "/leads/" + str(lead_id))
        body = template.body.replace("{{1}}", lead.name.split()[0])
        db.add(Message(lead_id=lead.id, direction="out", kind="template", body=body, status="sent", provider_id=mid))
        event(db, lead, u, "template.enviado", template.name)
        db.commit()
        return flash("Template enviado para a API.", "/leads/" + str(lead_id))


@app.get("/templates")
def templates_list(req: Request):
    with DB() as db:
        user_of(req, db)
        items = db.query(Template).order_by(Template.name).all()
        rows = "".join('<tr><td>' + esc(t.name) + '</td><td>' + esc(t.category) + '</td><td>' + ("Marcado como aprovado" if t.meta_approved else "Rascunho") + '</td><td>' + esc(t.body[:120]) + '</td></tr>' for t in items)
        inner = header("Templates", "Cadastre localmente os nomes dos modelos aprovados no WhatsApp Manager.")
        inner += '<div class="twocol"><section class="panel"><h2>Registrar modelo</h2><form method="post" action="/templates">' + csrf_field(req) + '<label>Nome exato na Meta<input name="name" required pattern="[a-z0-9_]+" placeholder="primeiro_contato_v1"></label><label>Categoria<select name="category">' + options(("MARKETING","UTILITY","AUTHENTICATION")) + '</select></label><label>Idioma<input name="language" value="pt_BR" required></label><label>Texto do corpo (somente {{1}} opcional)<textarea name="body" required maxlength="1024"></textarea></label><label><input type="checkbox" name="approved" value="yes"> Já está aprovado no WhatsApp Manager</label><button class="primary">Salvar</button></form></section><section class="panel"><h2>Biblioteca</h2><div class="scroll"><table><tr><th>Nome</th><th>Categoria</th><th>Situação</th><th>Prévia</th></tr>' + rows + '</table></div><p class="fine">A marcação de aprovação é manual. A API da Meta ainda pode recusar um template inexistente ou inadequado.</p></section></div>'
        return shell(req, "Templates", inner, "templates")


@app.post("/templates")
def templates_add(req: Request, name: str = Form(...), language: str = Form("pt_BR"), category: str = Form("MARKETING"), body: str = Form(...), approved: str = Form(""), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        user_of(req, db)
        if not re.fullmatch(r"[a-z0-9_]{3,128}", name) or category not in ("MARKETING","UTILITY","AUTHENTICATION") or not re.fullmatch(r"[a-z]{2}(_[A-Z]{2})?", language):
            raise HTTPException(400, "Nome ou categoria inválidos")
        if db.query(Template).filter_by(name=name).first():
            return flash("Template já cadastrado.", "/templates")
        if any("{{" + str(i) + "}}" in body for i in range(2, 30)):
            raise HTTPException(400, "Na primeira versão apenas {{1}} é suportada")
        db.add(Template(name=name, language=language, category=category, body=body[:1024], meta_approved=approved=="yes"))
        db.commit()
        return flash("Template cadastrado.", "/templates")


@app.get("/meetings")
def meetings_list(req: Request):
    with DB() as db:
        user_of(req, db)
        leads = db.query(Lead).order_by(Lead.name).limit(1000).all()
        meetings = db.query(Appointment).order_by(Appointment.starts_at.desc()).limit(100).all()
        opt = "".join('<option value="' + str(x.id) + '">' + esc(x.name) + ' — ' + esc(x.company) + '</option>' for x in leads)
        rows = ""
        for a in meetings:
            lead = db.get(Lead, a.lead_id)
            lnk = '<a target="_blank" rel="noopener noreferrer" href="' + esc(a.meet_url) + '">Abrir Meet</a>' if a.meet_url else "A definir"
            rows += '<tr><td>' + esc(lead.name if lead else "—") + '</td><td>' + esc(a.subject) + '</td><td>' + esc(a.starts_at.strftime("%d/%m/%Y %H:%M")) + '</td><td>' + lnk + '</td></tr>'
        inner = header("Reuniões", "Controle de apresentações, demonstrações e negociação por vídeo.")
        inner += '<div class="twocol"><section class="panel"><h2>Agendar reunião</h2><form method="post" action="/meetings">' + csrf_field(req) + '<label>Lead<select name="lead_id">' + opt + '</select></label><label>Assunto<input name="subject" required maxlength="150" placeholder="Apresentação do site"></label><label>Data e hora (horário de Brasília)<input type="datetime-local" name="starts_at" required></label><label>Link Google Meet<input type="url" name="meet_url" placeholder="https://meet.google.com/..."></label><button class="primary">Registrar reunião</button></form><p class="fine">O link Meet é informado manualmente nesta versão. O CRM não cria eventos no Google Calendar automaticamente.</p></section><section class="panel"><h2>Agenda</h2><div class="scroll"><table><tr><th>Lead</th><th>Assunto</th><th>Quando</th><th>Link</th></tr>' + rows + '</table></div></section></div>'
        return shell(req, "Reuniões", inner, "meetings")


@app.post("/meetings")
def meetings_add(req: Request, lead_id: int = Form(...), subject: str = Form(...), starts_at: str = Form(...), meet_url: str = Form(""), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        u = user_of(req, db)
        lead = db.get(Lead, lead_id)
        if not lead:
            raise HTTPException(404)
        if meet_url and not meet_url.startswith("https://meet.google.com/"):
            raise HTTPException(400, "Use um link do Google Meet")
        try:
            dt = datetime.fromisoformat(starts_at)
        except ValueError:
            raise HTTPException(400, "Data inválida")
        if not subject.strip():
            raise HTTPException(400)
        db.add(Appointment(lead_id=lead_id, subject=subject.strip()[:150], starts_at=dt, meet_url=meet_url))
        lead.stage = "Reunião marcada"
        event(db, lead, u, "reuniao.agendada", subject)
        db.commit()
        return flash("Reunião registrada.", "/meetings")


@app.get("/team")
def team_list(req: Request):
    with DB() as db:
        u = user_of(req, db)
        if u.role != "admin":
            raise HTTPException(403, "Apenas administrador")
        users = db.query(User).order_by(User.id).all()
        rows = "".join('<tr><td>' + esc(x.name) + '</td><td>' + esc(x.email) + '</td><td>' + esc(x.role) + '</td><td>' + ("Ativo" if x.active else "Inativo") + '</td></tr>' for x in users)
        inner = header("Equipe", "Um administrador inicial, com possibilidade de cadastrar novos perfis.")
        inner += '<div class="twocol"><section class="panel"><h2>Novo usuário</h2><form method="post" action="/team">' + csrf_field(req) + '<label>Nome<input name="name" required maxlength="120"></label><label>E-mail<input type="email" name="email" required></label><label>Senha provisória (mín. 12 caracteres)<input type="password" name="password" required minlength="12"></label><label>Perfil<select name="role">' + options(("operador","admin")) + '</select></label><button class="primary">Criar usuário</button></form></section><section class="panel"><h2>Usuários</h2><table><tr><th>Nome</th><th>E-mail</th><th>Perfil</th><th>Situação</th></tr>' + rows + '</table></section></div>'
        return shell(req, "Equipe", inner, "team")


@app.post("/team")
def team_add(req: Request, name: str = Form(...), email: str = Form(...), password: str = Form(...), role: str = Form("operador"), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    with DB() as db:
        u = user_of(req, db)
        if u.role != "admin":
            raise HTTPException(403)
        if len(password) < 12 or not name.strip() or role not in ("operador","admin"):
            raise HTTPException(400, "Confira os campos")
        if db.query(User).filter_by(email=email.strip().lower()).first():
            return flash("E-mail já cadastrado.", "/team")
        db.add(User(name=name.strip()[:120], email=email.strip().lower()[:190], password_hash=password_hash(password), role=role, active=True))
        db.commit()
        return flash("Usuário criado.", "/team")


@app.get("/webhook/whatsapp")
def whatsapp_verify(req: Request):
    mode = req.query_params.get("hub.mode")
    token = req.query_params.get("hub.verify_token", "")
    challenge = req.query_params.get("hub.challenge", "")
    expected = os.getenv("META_VERIFY_TOKEN", "")
    if mode == "subscribe" and expected and hmac.compare_digest(token, expected):
        return HTMLResponse(content=challenge, status_code=200)
    raise HTTPException(403)


@app.post("/webhook/whatsapp")
async def whatsapp_receive(req: Request):
    body = await req.body()
    sig = req.headers.get("x-hub-signature-256", "")
    secret = os.getenv("META_APP_SECRET", "")
    digest = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(digest, sig):
        raise HTTPException(403, "Assinatura inválida")
    try:
        data = json.loads(body)
    except ValueError:
        raise HTTPException(400, "JSON inválido")
    with DB() as db:
        for entry in data.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                for obj in value.get("messages", []):
                    if obj.get("type") not in ("text", "button", "interactive"):
                        continue
                    mid = obj.get("id")
                    if not mid or db.query(Message).filter_by(provider_id=mid).first():
                        continue
                    try:
                        phone = normalize_phone(obj.get("from", ""))
                    except HTTPException:
                        continue
                    lead = db.query(Lead).filter_by(phone=phone).first()
                    if not lead:
                        lead = Lead(name=phone, phone=phone, source="WhatsApp", stage="Novo", consent=False)
                        db.add(lead)
                        db.flush()
                    mtype = obj.get("type")
                    content = obj.get("text", {}).get("body", "") if mtype == "text" else obj.get("button", {}).get("text", "") if mtype == "button" else str(obj.get("interactive", {}))[:1000]
                    db.add(Message(lead_id=lead.id, direction="in", kind=mtype, body=content[:4000], provider_id=mid, status="received"))
                    lead.last_inbound_at = utcnow()
                    if lead.stage == "Novo":
                        lead.stage = "Em contato"
                    event(db, lead, None, "whatsapp.entrada")
                for s in value.get("statuses", []):
                    msg = db.query(Message).filter_by(provider_id=s.get("id")).first()
                    if msg:
                        msg.status = s.get("status", "unknown")[:25]
        db.commit()
    return {"ok": True}


@app.get("/account")
def account_form(req: Request):
    with DB() as db:
        u = user_of(req, db)
        inner = header("Minha conta", "Altere sua senha de acesso ao CRM.")
        inner += '<section class="panel" style="max-width:540px"><h2>Segurança</h2><p>Login: ' + esc(u.email) + '</p><form method="post" action="/account">' + csrf_field(req) + '<label>Senha atual<input name="current" type="password" required></label><label>Nova senha (mínimo 12 caracteres)<input name="new_password" type="password" minlength="12" required></label><button class="primary">Alterar senha</button></form></section>'
        return shell(req, "Minha conta", inner, "account")


@app.post("/account")
def account_change(req: Request, current: str = Form(...), new_password: str = Form(...), csrf_token: str = Form("", alias="csrf")):
    check_csrf(req, csrf_token)
    if len(new_password) < 12:
        raise HTTPException(400, "A nova senha deve ter ao menos 12 caracteres")
    with DB() as db:
        u = user_of(req, db)
        if not verify_password(current, u.password_hash):
            return flash("Senha atual incorreta.", "/account")
        u.password_hash = password_hash(new_password)
        db.commit()
        return flash("Senha alterada. Remova a senha de bootstrap das variáveis da Railway após confirmar o acesso.", "/account")


# Additive full commercial interface. Registers models BEFORE startup create_all.
import commercial
commercial.install(app, DB, Base, Lead, Message, Appointment, Template, Event, User,
                   STAGES, SOURCES, esc, csrf_field, check_csrf, user_of, shell, flash, event)

# Outermost middleware, installed after gate: populates request.session
# before the authentication middleware reads it.
app.add_middleware(SessionMiddleware, secret_key=secret, https_only=os.getenv("COOKIE_SECURE", "false").lower() == "true", same_site="lax", max_age=86400)
