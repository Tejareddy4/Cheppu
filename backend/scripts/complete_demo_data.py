"""Prepare, review and atomically apply the December 2026 data completion pack.

Uses the application's configured database, encryption and document formats.
Default is a read-only preview. --apply prepares embeddings/PDFs before one DB
transaction. No calls, WhatsApp messages, callbacks or campaigns are dispatched.
Run from the repository root: python backend/scripts/complete_demo_data.py [--apply]
"""
import argparse
import copy
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config
from app.graph.state import Conv, Letter
from app.services import cases, eligibility, i18n, pdf, rag, seal, store

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'docs' / 'data-completion-2026-12-13'
PACK = 'demo-20261213-v1'
IST = timezone(timedelta(hours=5, minutes=30))
DAY = '2026-12-13'
MARKER = 'data_completion:' + PACK
PORTAL = 'https://ts.meeseva.telangana.gov.in/TSDeptPortal/Meeseva-Applications.html'
FAQ_URL = 'https://www.mgov.telangana.gov.in/faqnew.html'


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


def qa_text(items):
    return '\n\n'.join(f"Q: {q}\nA: {a}" for q, a in items)


def eligibility_qa(service):
    rules = eligibility.rules(service) or {}
    if not rules:
        return [('Who can apply and how is eligibility decided?',
                 'Use the purpose, declarations and applicant category printed on this form. No separate automated eligibility test is configured for this service. The receiving department verifies eligibility; completion of a form is not approval.')]
    result = [('Who can apply?', eligibility.about(service, 'en-IN') +
               ' These are the configured screening rules; the receiving office confirms the current rules and any category-specific exceptions.')]
    for q in rules['questions']:
        v = eligibility.view(service, q, 'en-IN')
        if q['kind'] == 'choice':
            answer = 'Choose the applicable category: ' + '; '.join(o['label'] for o in v['options']) + '.'
        elif q.get('min'):
            limits = eligibility.limits(service)
            minimum = q['min']
            if '{' in minimum:
                answer = 'Configured category thresholds: ' + '; '.join(f"{k.removeprefix('age_').replace('_', ' ')}: {n:g} years" for k, n in limits.items() if k.startswith('age_')) + '. Age questions are skipped for categories without an age threshold in this configuration.'
            else:
                answer = f"The configured minimum is {limits[minimum]:g}" + (' percent.' if q['key'] == 'disability' else ' years.')
        else:
            answer = eligibility.rule(service, q, 'en-IN')
        if q.get('only_if'):
            answer += ' Ask this only when ' + '; '.join(f"{k} is {' or '.join(v)}" for k, v in q['only_if'].items()) + '.'
        result.append((v['question'], answer + ' If unsure, say so and ask the office to verify; do not invent an answer.'))
    return result


def common_qa(title, office, docs, service, fields):
    return [
        ('What is this application for?', title + '. Select this form only when its purpose matches your request.'),
        *eligibility_qa(service),
        ('Where should I submit the application?', office + '. Confirm the office jurisdiction for your address or the event/property location.'),
        ('Which documents should I prepare?', '; '.join(docs) if docs else 'No supporting-document checklist is specified in the stored form. Confirm with the receiving office; an empty checklist is not a waiver of verification.'),
        ('What questions will I be asked?', f'The complete list of {len(fields)} stored form questions follows in this guide. Answer each applicable field from your own records. Ask for help with unclear or inapplicable fields.'),
        ('How do I fill and review the application?', 'Choose the form, answer the questions, verify names, dates, address and identifiers, then review the completed PDF before confirming. Sign and attach the documents required by the receiving office.'),
        ('What are the fee, processing time and deadline?', 'The stored form does not establish a current fee, guaranteed processing time or application window. Check the current service entry and obtain an official receipt. A Cheppu case due date is an office follow-up target, not a promised approval date.'),
        ('Can I apply without a missing document?', 'Ask the receiving office whether an alternative is accepted. Record exactly which documents are missing and supply them before requesting review. Never mark a missing document as verified.'),
        ('How can I track my application status?', 'Keep the CH reference from Cheppu and the receiving office acknowledgement number. The local status can be received, in_progress, approved, rejected or closed. A prepared PDF or local received status does not by itself prove filing on an external government portal.'),
        ('How do I correct a wrong name, address or mobile number?', 'Correct the draft before confirmation. If already submitted, quote the original reference and ask the receiving office to correct the record or explain its resubmission process. Updating a Cheppu draft does not automatically change an external portal record.'),
        ('What should I do if my application is rejected?', 'Read the recorded reason and missing-document list. Correct the specified issue and request review through the receiving office. Do not treat a rejection as approval or submit an identical duplicate.'),
        ('Can I apply again next month, January 2027?', 'A new month alone does not establish eligibility. Check any existing application, the current opening dates, your age/category/residency and the required documents. Reassess changed circumstances and obtain office guidance on renewal or reapplication.'),
        ('Can someone help me in another language?', 'Choose a supported language in Cheppu or ask the office for help. Check the completed form against the supporting documents before signing.'),
        ('Will completing this form guarantee the benefit?', 'No. Screening and preparation are followed by document verification and the competent authority decision. Do not rely on a demo case as evidence of a real sanction.'),
    ]


def meetings():
    specs = [
        ('14', '10:00', 'Water, sanitation and streetlight review',
         'Review water leaks, unreliable supply, blocked drains, waste collection and non-working streetlights.',
         [('10:00-10:10 Registration and problem locations', 'Record ward, landmark, duration, earlier complaint reference and urgency.'),
          ('10:10-10:30 Water supply and leaks', 'Group supply interruptions and leaking pipes by location; identify the responsible water-supply team.'),
          ('10:30-10:45 Drainage and sanitation', 'Review blocked drains, waste collection points and cleaning requests.'),
          ('10:45-11:00 Streetlights', 'Record pole/location details and route requests to the appropriate maintenance office.'),
          ('11:00-11:20 Questions and action register', 'Prepare complaint letters, assign a demo owner and record proposed follow-up dates.'),
          ('11:20-11:30 Readback and closure', 'Read the proposed actions aloud and explain how to track the reference.')],
         [('Who should attend?', 'Demo residents reporting water, drainage, waste or streetlight problems, together with a demo Panchayat Secretary and maintenance representatives.'),
          ('What should I bring?', 'The location/landmark, date the problem began, any earlier complaint reference and photographs if available. Do not bring identity documents solely to ask a general question.'),
          ('Will repairs be completed at this meeting?', 'No repair is promised. This demo records issues, routes requests and shows follow-up tracking.'),
          ('Can I report a dangerous electrical fault?', 'Do not approach or touch exposed wiring. Seek immediate help from the responsible emergency or electricity service; do not wait for this demonstration.'),
          ('How do I track the water complaint?', 'Keep the CH reference and office acknowledgement; check the latest status and recorded follow-up action.')]),
        ('15', '10:30', 'Eligibility and application document clinic',
         'Practice pension, income certificate, rural job card and other published form preparation, including document checks and eligibility questions.',
         [('10:30-10:40 Welcome and service selection', 'Explain which form matches each request and how demo information is labeled.'),
          ('10:40-11:00 Pension screening', 'Review category, age or disability, income, land, vehicle and household employment/pension questions using configured rules.'),
          ('11:00-11:15 Income certificate and residency', 'Review jurisdiction, family income sources, purpose and the published form checklist.'),
          ('11:15-11:30 Rural job card questions', 'Review rural residence, adult age, willingness to work and existing card/e-KYC status.'),
          ('11:30-11:50 Other forms and missing documents', 'Walk through all applicable fields and distinguish missing information from an eligibility failure.'),
          ('11:50-12:00 Review and next steps', 'Read back the draft, explain signing/submission and save the demo reference.')],
         [('Does attending make me eligible?', 'No. The clinic demonstrates screening; the receiving department decides after verification.'),
          ('What documents should I bring?', 'Use the checklist of the selected form. Pension examples include identity, age/category evidence and bank details; income and job-card examples use their own checklists. Only synthetic records are used in this demo.'),
          ('What if I do not know an eligibility answer?', 'Use the unsure option and request an office check. Do not guess income, age, land or disability evidence.'),
          ('Can I prepare a form for another household member?', 'Select the correct applicant and use their confirmed facts and documents; do not reuse another person’s answers.'),
          ('Can an approved example be used as a real sanction?', 'No. Every example is marked DEMO and is not a government decision.')]),
        ('16', '14:00', 'Application status and January readiness review',
         'Practice tracking received, in-progress, approved, rejected and closed requests, resolving missing documents and preparing for January 2027 applications.',
         [('14:00-14:10 Reference and acknowledgement check', 'Distinguish a CH reference, saved PDF and receiving-office acknowledgement.'),
          ('14:10-14:30 Application status review', 'Read status notes and case history for each of the five supported statuses.'),
          ('14:30-14:50 Rejections and corrections', 'Review missing documents, wrong details, duplicates and eligibility failures; identify the next action.'),
          ('14:50-15:10 January 2027 readiness', 'Check existing requests, changed age/residency or income, required documents and the current application window.'),
          ('15:10-15:20 Citizen feedback', 'Practice both resolved and not-resolved feedback after an office closes a case.'),
          ('15:20-15:30 Questions and follow-up checklist', 'Record unresolved questions and the office confirmation required before a new application.')],
         [('Can I create a new application in January automatically?', 'No. January does not automatically open a scheme or change eligibility. Verify the applicable rules, window, documents and existing request first.'),
          ('What does received mean?', 'The request is saved in Cheppu. Check the external acknowledgement separately before claiming a government portal submission.'),
          ('What if my request is rejected for missing documents?', 'Read the exact missing list, obtain the documents and ask the office how to correct or resubmit with the original reference.'),
          ('What if the office closed the case but the problem remains?', 'Record that it is not fixed and follow up with the reference; an office closure and citizen confirmation are separate.'),
          ('What is APA?', 'No APA feature or defined scheme is present in the current application. This demo covers next-month application readiness, not an invented APA approval process.')]),
    ]
    out = []
    for day, clock, title, purpose, agenda, faq in specs:
        faq += [('Where is the meeting?', 'Demo venue: Ramapuram Gram Panchayat community hall. This is a fictional schedule, not a confirmed public event.'),
                ('Is there a fee, food or transport?', 'The demonstration has no registration charge. Food and transport are not arranged or promised.'),
                ('How can I ask a question?', 'Use the meeting question form on the website or ask staff during the demonstration. Do not include Aadhaar, bank account numbers or other sensitive details in public questions.'),
                ('Which languages are supported?', 'The demo agenda can be discussed in Telugu and English; select a supported Cheppu language for assistance.'),
                ('Are minutes or decisions already available?', 'No. This is an upcoming demo meeting. Agenda items are proposed discussions, not completed decisions or minutes.')]
        out.append({'id': f'{PACK}-meeting-{day}', 'name': 'DEMO: ' + title, 'date': f'2026-12-{day}', 'time': clock,
                    'description': 'DEMO ONLY - synthetic schedule for application testing. ' + purpose + '\n\n' + qa_text(faq),
                    'agenda': [{'name': n, 'description': d} for n, d in agenda], 'faq': faq})
    return out


def build():
    store._ready = True  # Existing schema only; never initialize/migrate production.
    forms = store.list_templates(active_only=True)
    old_forms, new_forms, inventory, documents = [], [], [], {}
    for f in forms:
        d = copy.deepcopy(f['data'])
        if d.get('completion_pack') == PACK:
            continue
        old_forms.append({'id': f['id'], 'data': f['data']})
        source = d.get('source', '')
        description = (d.get('description') or '').strip() or f"Use {f['title']} to request the service identified in the form. The receiving office is {d.get('office', 'the office printed on the form')}."
        faq = common_qa(f['title'], d.get('office', 'the office printed on the form'), d.get('documents', []), d.get('service', ''), d.get('fields', []))
        d.update(description=description + '\n\nApplication guidance and FAQ:\n' + qa_text(faq),
                 faq=[{'question': q, 'answer': a} for q, a in faq], completion_pack=PACK,
                 guidance_updated_on=DAY, guidance_basis='Existing published form fields and document checklist; not a new government order.',
                 document_checklist_status='listed_in_stored_form' if d.get('documents') else 'not_specified_in_stored_form',
                 source_reference=source, source_catalog_url=PORTAL)
        for field in d.get('fields', []):
            if not (field.get('question_en') or '').strip():
                field['question_en'] = 'Please provide: ' + (field.get('label_en') or field['key'].replace('_', ' ')) + '.'
        new_forms.append({'id': f['id'], 'title': f['title'], 'data': d})
        lines = [f"Published form: {f['title']}", f"About this form: {d['description']}", f"Submit at: {d.get('office') or 'Confirm with the office'}",
                 'Documents required: ' + '; '.join(d.get('documents', [])),
                 'Questions on the form: ' + '; '.join(x.get('question_en') or x.get('label_en', '') for x in d.get('fields', []))]
        lines += [' '.join([tr.get('title', ''), *tr.get('keywords', [])]) for tr in d.get('i18n', {}).values()]
        documents['Form: ' + f['id']] = '\n'.join(lines)
        inventory.append({'id': f['id'], 'title': f['title'], 'source': source, 'faq_count': len(faq),
                          'questions': [x['question_en'] for x in d['fields']], 'documents': d.get('documents', []),
                          'unverified': ['current fee', 'current processing time', 'current application window'] + ([] if d.get('documents') else ['supporting-document checklist'])})
    notices = []
    from app.services import notices as notice_service
    for service in config.offered():
        t = i18n.rtype('en-IN', service)
        fields = config.REQUEST_TYPES[service]['fields']
        questions = [t['fields'].get(f['key'], {}).get('question') or f.get('label_en') or f['key'] for f in fields]
        faq = common_qa(t['title'], t['office'], t['documents'], service, fields)
        body = qa_text(faq) + '\n\nComplete application questions:\n' + '\n'.join(f'{i}. {q}' for i, q in enumerate(questions, 1))
        rules = eligibility.rules(service) or {}
        if rules.get('sources'):
            body += '\n\nRule sources recorded in the application:\n' + '\n'.join(s['title'] + ': ' + s['url'] for s in rules['sources'])
        n = {'id': f'{PACK}-guide-{service}', 'kind': 'guide', 'date': DAY, 'title': t['title'] + ': application questions and next steps',
             'body': body, 'source_url': '', 'provenance': 'Compiled from existing Cheppu service definitions; SAMPLE qualifications remain applicable.', 'completion_pack': PACK}
        notices.append(n)
        documents[notice_service.source(n['id'])] = notice_service.doc(n)
        inventory.append({'id': service, 'title': t['title'], 'faq_count': len(faq), 'questions': questions, 'documents': t['documents']})
    workflow = [
        ('What are the application status meanings?', 'received: saved locally; in_progress: being handled; approved: marked approved by the office; rejected: see the reason and missing documents; closed: processing ended. These local statuses must be checked against the official acknowledgement. Demo statuses are simulations.'),
        ('What should I prepare for January 2027?', 'Choose the exact service; check whether a current request is open; confirm the application window; review current eligibility and category; collect the current document checklist; correct personal details; keep the previous reference; review and sign the draft before official submission.'),
        ('Does turning the required age next month guarantee approval?', 'No. Confirm the date of birth, age on the relevant application date, all other criteria, documents and opening dates. The application stores age answers but does not certify future eligibility.'),
        ('What do missing_documents, not_eligible, wrong_details, duplicate and other mean?', 'These are the recorded rejection reasons. Supply the specified missing documents, ask for a current eligibility review, correct the identified field, follow the original open reference for a duplicate, or read the office note for another reason.'),
        ('Can I assume the December health campaign is scheduled?', 'No. The existing December health campaign has no confirmed date, venue, detailed activities or insurance eligibility in its record. Ask the organizer to publish these details. Do not promise free insurance, checkups or attendance arrangements from the title alone.'),
        ('How do I update my mobile income certificate?', 'Clarify whether you mean the mobile number on an application, your MeeSeva account, a draft income certificate or correction of an issued certificate. Use the appropriate office correction process with the original reference.'),
        ('What is next month APA?', 'APA has no defined feature or eligibility rules in the current application. Use the January application-readiness checklist and confirm the intended scheme before treating it as a separate process.'),
        ('Are demo meeting questions real citizen submissions?', 'No. Entries named Demo participant and records prefixed DEMO are synthetic training examples.'),
    ]
    n = {'id': f'{PACK}-workflow', 'kind': 'guide', 'date': DAY, 'title': 'Application status, corrections and January 2027 readiness FAQ', 'body': qa_text(workflow), 'source_url': '', 'completion_pack': PACK}
    notices.append(n)
    documents[notice_service.source(n['id'])] = notice_service.doc(n)
    planned_meetings = meetings()
    for m in planned_meetings:
        documents['Meeting: ' + m['id']] = rag.meeting_doc(m)
    return {'old_forms': old_forms, 'forms': new_forms, 'inventory': inventory, 'notices': notices, 'meetings': planned_meetings, 'documents': documents}


def demo_cases():
    scenarios = [(s, 'received', None, 'Ready for demonstration review; no government submission has occurred.') for s in config.offered()]
    scenarios += [
        ('income_certificate', 'in_progress', None, 'Demo officer is checking residency and income evidence.'),
        ('income_certificate', 'rejected', 'missing_documents', 'Provide the missing income evidence and request review with the original reference.'),
        ('income_certificate', 'rejected', 'wrong_details', 'Correct the applicant name to match the supporting identity document.'),
        ('pension_new', 'rejected', 'not_eligible', 'Demo applicant age is 56; the configured old-age threshold is 57. Recheck date of birth and all rules before applying again.'),
        ('job_card', 'rejected', 'duplicate', 'A demo household already has an active job card; ask the office about the existing card.'),
        ('income_certificate', 'approved', None, 'DEMO approval only: simulated document verification is complete. This is not a valid certificate.'),
        ('water_or_streetlight_complaint', 'closed', None, 'DEMO closure: citizen confirms the reported streetlight is working.'),
        ('grievance', 'closed', None, 'DEMO closure with citizen reporting the issue is not fixed; follow up with the original reference.'),
    ]
    result = []
    answers_by_service = {'income_certificate': {'resident': 'yes'}, 'job_card': {'has_card': 'no', 'rural': 'yes', 'age': 35, 'willing': 'yes'},
                          'pension_new': {'pension_type': 'old_age', 'age': 60, 'income_ok': 'yes', 'land_over': 'no', 'vehicle': 'no', 'job_or_pension': 'no'}}
    for i, (service, status, reason, note) in enumerate(scenarios, 1):
        key = f'{PACK}-case-{i:02d}:{service}'
        name = f'DEMO Applicant {i:02d}'
        t = i18n.rtype('en-IN', service)
        values = {'applicant_name': name, 'beneficiary_name': name, 'mobile': '0000000000', 'village': 'DEMO Ramapuram', 'mandal': 'DEMO Mandal',
                  'district': 'DEMO District', 'since_when': '1 December 2026', 'description': 'DEMO ONLY: Request for review of a synthetic application; no real incident or claim.',
                  'income_source': 'Demo agricultural labour', 'annual_income': '120000', 'purpose': 'DEMO scholarship document preparation',
                  'household_adults': f'{name}, age 35; DEMO Household Member, age 33', 'survey_number': 'DEMO-101/A',
                  'location_detail': 'DEMO community hall lane, streetlight pole DEMO-01', 'problem': 'DEMO streetlight is not working', 'pension_type': 'old age'}
        fields = {f['key']: values.get(f['key'], 'DEMO ' + f['key'].replace('_', ' ')) for f in config.REQUEST_TYPES[service]['fields']}
        fields['demo_data'] = 'true'
        answers = copy.deepcopy(answers_by_service.get(service, {}))
        if reason == 'not_eligible':
            answers['age'] = 56
        if reason == 'duplicate':
            answers['has_card'] = 'yes'
        record = eligibility.record(Conv(id=key, request_type=service, eligibility={
            'answers': answers, 'result': 'override' if reason in ('not_eligible', 'duplicate') else 'ok'}))
        if record:
            record['demo'] = True
        letter = Letter(date=DAY, from_lines=[name, fields['village'], fields['mandal'], fields['district']], to=t['office'],
                        subject='DEMO ONLY: ' + t['title'], body='SYNTHETIC DEMONSTRATION - NOT FOR OFFICIAL SUBMISSION.\n\n' + note + '\n\n' + '\n'.join(f'{k.replace("_", " ")}: {v}' for k, v in fields.items()),
                        enclosures=t['documents'], signer=name, readback='Demo application for ' + t['title'], lang='en-IN')
        result.append({'id': key, 'name': name, 'service': service, 'status': status, 'reason': reason, 'note': 'DEMO ONLY. ' + note,
                       'fields': fields, 'eligibility': record, 'raw_answers': answers, 'limits': eligibility.limits(service),
                       'letter': letter.model_dump(), 'department': cases.route(service, fields)['key'],
                       'missing_docs': ['Proof of income listed in the selected form'] if reason == 'missing_documents' else [],
                       'citizen_fixed': 'yes' if status == 'closed' and service == 'water_or_streetlight_complaint' else 'no' if status == 'closed' else None})
    return result


def prepare_embeddings(documents):
    cache_dir = OUT / 'embedding-cache'
    cache_dir.mkdir(exist_ok=True)
    jobs = [(source, i, content) for source, text in documents.items() for i, content in enumerate(rag.chunks(text))]
    def one(job):
        source, i, content = job
        key = hashlib.sha256((config.GEMINI_EMBED_MODEL + '\n' + content).encode()).hexdigest()
        path = cache_dir / (key + '.json')
        if path.exists():
            vector = json.loads(path.read_text())
        else:
            for attempt in range(4):
                response = httpx.post(f'https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_EMBED_MODEL}:embedContent',
                                      headers={'x-goog-api-key': config.GEMINI_API_KEY}, timeout=45,
                                      json={'content': {'parts': [{'text': content}]}, 'taskType': 'RETRIEVAL_DOCUMENT', 'outputDimensionality': 768})
                if response.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                response.raise_for_status()
                vector = response.json()['embedding']['values']
                dump(path, vector)
                break
        assert len(vector) == 768
        return source, i, content, vector
    with ThreadPoolExecutor(max_workers=4) as pool:
        output = []
        for n, row in enumerate(pool.map(one, jobs), 1):
            output.append(row)
            if n % 20 == 0 or n == len(jobs):
                print(f'Embeddings prepared: {n}/{len(jobs)}', flush=True)
    return output


def render_cases(rows):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            for r in rows:
                path = OUT / (r['id'].split(':')[0] + '.pdf')
                if not path.exists():
                    page.set_content(pdf.render_html(Letter(**r['letter'])), wait_until='load')
                    page.evaluate('document.fonts.ready')
                    page.pdf(path=str(path), format='A4', print_background=True, prefer_css_page_size=True)
                r['pdf'] = path.read_bytes()
                assert r['pdf'].startswith(b'%PDF')
        finally:
            browser.close()


def apply(plan, rows, vectors):
    now = time.time()
    with psycopg.connect(config.DATABASE_URL) as db:
        db.execute("SET LOCAL lock_timeout = '5s'")
        db.execute("SET LOCAL statement_timeout = '60s'")
        db.execute('SELECT pg_advisory_xact_lock(%s)', (2026121301,))
        if db.execute('SELECT 1 FROM settings WHERE key=%s', (MARKER,)).fetchone():
            raise RuntimeError('This pack is already applied; no duplicate data was written.')
        for before, after in zip(plan['old_forms'], plan['forms']):
            current = db.execute('SELECT data FROM templates WHERE id=%s FOR UPDATE', (before['id'],)).fetchone()
            if not current or json.loads(current[0]) != before['data']:
                raise RuntimeError('A form changed during preparation; aborting without changes: ' + before['id'])
            db.execute('UPDATE templates SET data=%s WHERE id=%s', (json.dumps(after['data'], ensure_ascii=False), after['id']))
        for n in plan['notices']:
            db.execute('INSERT INTO notices(id,data,created) VALUES(%s,%s,%s)', (n['id'], json.dumps(n, ensure_ascii=False), now))
        for m in plan['meetings']:
            db.execute('INSERT INTO meetings(id,name,description,date,time,agenda,created) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                       (m['id'], m['name'], m['description'], m['date'], m['time'], json.dumps(m['agenda']), now))
            for i, (question, _) in enumerate(m['faq']):
                db.execute('INSERT INTO meeting_questions(id,at,meeting_id,channel,lang,name,question) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                           (m['id'] + f'-q{i:02d}', now + i / 100, m['id'], 'demo', 'en-IN', 'Demo participant', question))
        # Only app-equivalent defaults: never invent a real citizen's outcome.
        legacy = db.execute("SELECT session_id,status FROM submissions WHERE status IS NULL FOR UPDATE").fetchall()
        dump(OUT / 'legacy-status-backup.json', [{'id': k, 'status': s} for k, s in legacy])
        for key, _ in legacy:
            db.execute("UPDATE submissions SET status='received' WHERE session_id=%s AND status IS NULL", (key,))
            db.execute('INSERT INTO case_events(id,submission_key,at,kind,by_email,detail) VALUES(%s,%s,%s,%s,%s,%s)',
                       (PACK + '-normalize-' + hashlib.sha256(key.encode()).hexdigest()[:12], key, now, 'updated', 'data-completion',
                        json.dumps({'note': 'Materialized the existing application default: NULL status already displayed as received. No new office decision.', 'completion_pack': PACK})))
        for i, r in enumerate(rows):
            created = now - 86400 * 2 + i
            acknowledged = r['status'] != 'received'
            office_ref = f'DEMO-ACK-{i+1:03d}' if acknowledged else None
            db.execute('INSERT INTO submissions(session_id,created_at,lang,request_type,mobile,fields,letter,office,channel,whatsapp_status,pdf,status,status_note,status_at,reason,missing_docs,eligibility,department,assignee,priority,due_at,office_ref,citizen_fixed,citizen_fixed_at) VALUES(%s,to_timestamp(%s),%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                       (r['id'], created, 'en-IN', r['service'], seal.dumps(r['fields']), seal.dumps(r['letter']), r['letter']['to'], 'demo', 'skipped', seal.seal_bytes(r['pdf']),
                        r['status'], r['note'], now, r['reason'], json.dumps(r['missing_docs']), seal.dumps(r['eligibility']) if r['eligibility'] else None, r['department'], 'DEMO review officer' if acknowledged else None,
                        'normal', now + 7 * 86400, office_ref, r['citizen_fixed'], now if r['citizen_fixed'] else None))
            events = [('received', created, {'channel': 'demo', 'department': r['department'], 'demo': True})]
            if acknowledged:
                events += [('acknowledged', created + 60, {'office_ref': office_ref, 'demo': True}), ('status', now, {'status': r['status'], 'reason': r['reason'], 'note': r['note'], 'demo': True})]
            if r['citizen_fixed']:
                events.append(('citizen', now + .01, {'fixed': r['citizen_fixed'] == 'yes', 'demo': True}))
            for j, (kind, at, detail) in enumerate(events):
                db.execute('INSERT INTO case_events(id,submission_key,at,kind,by_email,detail) VALUES(%s,%s,%s,%s,%s,%s)',
                           (r['id'] + f'-event-{j}', r['id'], at, kind, 'demo-seed', json.dumps(detail)))
            db.execute('INSERT INTO intents(id,session_id,at,updated,channel,lang,mobile,name,request_type,outcome,answers,limits,reason,missing,notify) VALUES(%s,%s,%s,%s,%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s,0)',
                       (r['id'] + '-intent', r['id'].split(':')[0], created, now, 'demo', 'en-IN', r['name'], r['service'], 'submitted',
                        seal.dumps(r['raw_answers']), json.dumps(r['limits']), None, '[]'))
        for source, text in plan['documents'].items():
            db.execute('INSERT INTO doc_texts(source,content,updated) VALUES(%s,%s,%s) ON CONFLICT(source) DO UPDATE SET content=excluded.content,updated=excluded.updated', (source, text, now))
            db.execute('DELETE FROM doc_chunks WHERE source=%s', (source,))
            db.execute('INSERT INTO settings(key,value) VALUES(%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value', ('kb_hash:' + source, json.dumps(rag._digest(text))))
        with db.cursor() as cur:
            cur.executemany('INSERT INTO doc_chunks(source,chunk,content,embedding) VALUES(%s,%s,%s,%s::vector)', [(s, i, t, str(v)) for s, i, t, v in vectors])
        summary = {'pack': PACK, 'applied_at': now, 'forms_enriched': len(plan['forms']), 'meetings_added': len(plan['meetings']),
                   'meeting_questions_added': sum(len(m['faq']) for m in plan['meetings']), 'guides_added': len(plan['notices']),
                   'demo_applications_added': len(rows), 'legacy_statuses_normalized': len(legacy), 'documents_indexed': len(plan['documents']), 'chunks_indexed': len(vectors)}
        db.execute('INSERT INTO settings(key,value) VALUES(%s,%s)', (MARKER, json.dumps(summary)))
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if not config.DATABASE_URL:
        raise RuntimeError('A PostgreSQL DATABASE_URL is required.')
    store._ready = True
    if existing := store.get_setting(MARKER):
        print(json.dumps({'already_applied': existing}, indent=2))
        return
    plan = build()
    rows = demo_cases()
    dump(OUT / 'plan.json', plan)
    dump(OUT / 'demo-cases.json', rows)
    dump(OUT / 'forms-before.json', plan['old_forms'])
    old_sources = list(plan['documents'])
    with psycopg.connect(config.DATABASE_URL) as db:
        db.execute('SET TRANSACTION READ ONLY')
        dump(OUT / 'knowledge-before.json', db.execute('SELECT source,content,updated FROM doc_texts WHERE source=ANY(%s)', (old_sources,)).fetchall())
        dump(OUT / 'chunks-before.json', db.execute('SELECT source,chunk,content,embedding::text FROM doc_chunks WHERE source=ANY(%s)', (old_sources,)).fetchall())
        dump(OUT / 'hashes-before.json', db.execute('SELECT key,value FROM settings WHERE key=ANY(%s)', (['kb_hash:' + s for s in old_sources],)).fetchall())
    preview = {'database_host': urlparse(config.DATABASE_URL).hostname, 'forms': len(plan['forms']), 'form_and_service_questions': sum(len(i['questions']) for i in plan['inventory']),
               'faq_answers': sum(i['faq_count'] for i in plan['inventory']) + 8 + sum(len(m['faq']) for m in plan['meetings']),
               'meetings': len(plan['meetings']), 'demo_applications': len(rows), 'knowledge_documents': len(plan['documents']),
               'knowledge_chunks': sum(len(rag.chunks(t)) for t in plan['documents'].values()), 'artifacts': str(OUT)}
    dump(OUT / 'preview.json', preview)
    print(json.dumps(preview, indent=2), flush=True)
    if not args.apply:
        return
    if not config.GEMINI_API_KEY:
        raise RuntimeError('Embedding key is required before applying.')
    render_cases(rows)
    print('All demo application PDFs prepared.', flush=True)
    vectors = prepare_embeddings(plan['documents'])
    summary = apply(plan, rows, vectors)
    dump(OUT / 'result.json', summary)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == '__main__':
    main()
