"""Automatic status calls: Cheppu phones the citizen when a request is received and when it is rejected. Each is a one-call campaign,
so calling hours, the concurrency cap, the do-not-call list, the retry and VOICE_CALL_TO_OVERRIDE all apply. What is said is read from
the case when the call is placed, so a decision changed in between is never announced wrongly."""
import logging
import time

from app.services import campaigns, cases, evolution, i18n, store

log = logging.getLogger("cheppu.case_calls")
PHONE_DELAY = 10 * 60  # someone who applied by phone is still on that call
A_HOUR = 3  # "received" calls to one number: anyone can type somebody else's number into a form


def queue(key: str, event: str) -> bool:
    """event: "received" or "rejected". Never raises: the request or the decision is already saved."""
    try:
        row = store.get_submission(key) if campaigns.configured() else None
        mobile = row and store.mobile10(row["mobile"])
        if not mobile or campaigns.is_optout(mobile):
            return False
        source, n = f"{campaigns.CASE}{event}:{key}", len(campaigns.CASE)
        if store._run("SELECT 1 FROM campaign_calls c JOIN campaigns p ON p.id=c.campaign_id WHERE p.source=? AND c.status IN ('queued', 'calling')", (source,), fetch=True):
            return False
        if event == "received" and store._run(
                "SELECT COUNT(*) FROM campaign_calls c JOIN campaigns p ON p.id=c.campaign_id WHERE c.mobile=? AND p.created_at>? "
                f"AND substr(COALESCE(p.source, ''), 1, {n})=?", (mobile, time.time() - 3600, campaigns.CASE), fetch=True)[0][0] >= A_HOUR:
            return False
        camp = campaigns.create(row["ref"], "Request status", row["lang"] or i18n.DEFAULT, "automatic", source)
        campaigns.add_people(camp, [("", mobile, None)])  # the details stay in the case
        if row["channel"] == "phone" and event == "received":
            store._run("UPDATE campaign_calls SET next_at=? WHERE campaign_id=?", (time.time() + PHONE_DELAY, camp))
        campaigns.set_status(camp, "running")
        store.add_event(key, "call", "", {"status": "queued", "about": event})
        return True
    except Exception as e:
        log.warning("status call not queued for %s: %s", key, type(e).__name__)
        return False


def message(event_key: str) -> str | None:
    """What the agent says, in English (it speaks the call's language). None when the case has moved on and the call is out of date."""
    event, key = event_key.split(":", 1)
    row = store.get_submission(key)
    if not row or (row["status"] != "rejected" if event == "rejected" else row["status"] in cases.DONE):
        return None
    about = f"{cases.title(row['request_type'])}, reference {row['ref']}"
    office, phone = cases.contact({**row, "lang": "en-IN"})
    ask = f"For help, contact {office}" + (f" or call {phone}." if phone else ".")
    whatsapp = evolution.enabled()
    if event == "received":
        return (f"Tell the citizen their application is received: {about}. It is now with the office, which checks the documents and makes the final decision. "
                f"{ask}" + (" These details are also sent on WhatsApp." if whatsapp else ""))
    docs = cases.needed_docs(row)
    reason = i18n.ui("en-IN", f"reason_{row['reason']}") if row["reason"] in store.REASONS else ""
    parts = [f"Tell the citizen their application was not accepted: {about}.", f"Reason: {reason}" if reason else "",
             f"The office wrote: {row['status_note'].rstrip(' .')}." if row["status_note"] else "",
             f"Documents needed to apply again: {', '.join(docs[:8])}." + (" There are more: ask at the office." if len(docs) > 8 else "") if docs else "",
             ask, "The form link to apply again is sent on WhatsApp; they can also reply there to fill it." if whatsapp and row["reason"] != "duplicate" else ""]
    return " ".join(p for p in parts if p)
