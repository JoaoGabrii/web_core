"""Run WebCore CRM on Windows/local PC and sync WhatsApp webhook events from Cloudflare.

The online relay holds inbound messages while the computer is off.
Acknowledgements are sent only AFTER local SQLite transaction commits.
"""
import json
import logging
import os
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime, timedelta

import httpx
import uvicorn
from sqlalchemy.exc import IntegrityError

import app as crm

LOG = logging.getLogger("webcore.sync")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def wa_timestamp(value):
    try:
        ts = int(value)
        if 0 < ts < 4102444800:
            return datetime.utcfromtimestamp(ts)
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return datetime.utcnow()


def message_text(message):
    kind = message.get("type", "other")
    if kind == "text":
        return message.get("text", {}).get("body", "")
    if kind == "button":
        return message.get("button", {}).get("text", "")
    if kind == "interactive":
        i = message.get("interactive") or {}
        return (i.get("button_reply") or i.get("list_reply") or {}).get("title") or json.dumps(i, ensure_ascii=False)
    return "[Mensagem recebida: " + str(kind) + "]"


def apply_event(db, payload):
    data = json.loads(payload)
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts = {
                str(c.get("wa_id", "")): (c.get("profile") or {}).get("name", "")
                for c in value.get("contacts", [])
            }
            for message in value.get("messages", []):
                mid = message.get("id")
                if not mid or db.query(crm.Message).filter_by(provider_id=mid).first():
                    continue
                try:
                    number = crm.normalize_phone(message.get("from", ""))
                except Exception:
                    continue
                lead = db.query(crm.Lead).filter_by(phone=number).first()
                if not lead:
                    lead = crm.Lead(
                        name=contacts.get(number) or number,
                        phone=number, source="WhatsApp", stage="Novo",
                        consent=False
                    )
                    db.add(lead)
                    db.flush()
                    crm.event(db, lead, None, "lead.whatsapp", "Criado a partir do webhook")
                at = wa_timestamp(message.get("timestamp"))
                db.add(crm.Message(
                    lead_id=lead.id,
                    direction="in",
                    kind=str(message.get("type", "other"))[:20],
                    body=str(message_text(message))[:4000],
                    status="received",
                    provider_id=mid,
                    created_at=at
                ))
                if not lead.last_inbound_at or at > lead.last_inbound_at:
                    lead.last_inbound_at = at
                if lead.stage == "Novo":
                    lead.stage = "Em contato"
                crm.event(db, lead, None, "whatsapp.recebido")
            for status in value.get("statuses", []):
                mid = status.get("id")
                if not mid:
                    continue
                existing = db.query(crm.Message).filter_by(provider_id=mid).first()
                if existing:
                    existing.status = str(status.get("status") or "unknown")[:25]


def sync_once(client, base, headers):
    response = client.get(base + "/pull", headers=headers)
    response.raise_for_status()
    events = response.json().get("events", [])
    if not events:
        return 0
    done = []
    for envelope in events:
        try:
            with crm.DB() as db:
                apply_event(db, envelope["payload"])
                db.commit()
            done.append(envelope["id"])
        except Exception:
            LOG.exception("Falha ao salvar evento recebido; evento NÃO será marcado como sincronizado")
            break
    if done:
        ack = client.post(base + "/ack", headers=headers, json={"ids": done})
        ack.raise_for_status()
    return len(done)


def sync_loop():
    base = os.getenv("WEBHOOK_RELAY_URL", "").strip().rstrip("/")
    token = os.getenv("WEBHOOK_SYNC_TOKEN", "").strip()
    if not base or not token:
        LOG.info("Modo local sem relay configurado: recepção offline não ativa.")
        return
    if not base.startswith("https://"):
        LOG.error("URL do relay deve usar HTTPS")
        return
    headers = {"Authorization": "Bearer " + token}
    time.sleep(5)
    with httpx.Client(timeout=20.0) as client:
        while True:
            try:
                count = sync_once(client, base, headers)
                if count:
                    LOG.info("Sincronizados %s eventos de webhook do WhatsApp", count)
                time.sleep(2 if count == 100 else 15)
            except Exception as exc:
                LOG.error("Sincronização temporariamente indisponível: %s", str(exc)[:250])
                time.sleep(30)


def open_browser_when_ready():
    """Open the local login only after the HTTP server responds successfully."""
    endpoint = "http://127.0.0.1:8787/healthz"
    for _ in range(120):
        time.sleep(1)
        try:
            with urllib.request.urlopen(endpoint, timeout=1.0) as response:
                if response.status == 200:
                    webbrowser.open("http://127.0.0.1:8787/login", new=2)
                    return
        except Exception:
            continue
    LOG.warning("CRM nao ficou acessivel na porta 8787; consulte as mensagens do terminal")


if __name__ == "__main__":
    threading.Thread(target=sync_loop, name="webcore-relay-sync", daemon=True).start()
    threading.Thread(target=open_browser_when_ready, name="webcore-browser", daemon=True).start()
    LOG.info("WebCore CRM LOCAL: http://127.0.0.1:8787/login")
    uvicorn.run(crm.app, host="127.0.0.1", port=8787, log_level="info", access_log=False)
