"""Read-only verification of the December data pack against live app readers."""
import io
import json
import sys
from pathlib import Path

import psycopg
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config
from app.services import cases, meetings, rag, store
from complete_demo_data import OUT, PACK, MARKER, dump


def main():
    store._ready = True
    store._connect = lambda: psycopg.connect(config.DATABASE_URL, autocommit=True,
                                            options='-c default_transaction_read_only=on')
    summary = store.get_setting(MARKER)
    assert summary, 'Data pack has not been applied'
    plan = json.loads((OUT / 'plan.json').read_text(encoding='utf-8'))
    current = rag.public_sources()
    forms = {f['id']: f for f in store.list_templates(active_only=True)}
    for old, new in zip(plan['old_forms'], plan['forms']):
        actual = forms[new['id']]['data']
        assert actual == new['data'], new['id']
        assert actual['fields'] == old['data']['fields'], new['id']
        assert actual.get('documents') == old['data'].get('documents'), new['id']
        assert actual['description'] and all(q['answer'] for q in actual['faq'])
    counts = dict(store._run('SELECT source,count(*) FROM doc_chunks GROUP BY source', fetch=True))
    for source, text in plan['documents'].items():
        assert current[source] == text, source + ' public view differs'
        assert store.kb_text(source) == text, source + ' stored full text differs'
        assert counts[source] == len(rag.chunks(text)), source + ' incomplete index'
    upcoming, past = meetings.split()
    assert len([m for m in upcoming if m['id'].startswith(PACK)]) == 3
    for m in plan['meetings']:
        actual = store.get_meeting(m['id'])
        assert actual['agenda'] == m['agenda']
        assert len(actual['agenda']) == 6
        assert len(store.meeting_questions(m['id'])) == len(m['faq']) == 10
    examples = json.loads((OUT / 'demo-cases.json').read_text(encoding='utf-8'))
    case_report = []
    for expected in examples:
        row = store.get_submission(expected['id'])
        assert row and row['status'] == expected['status']
        assert row['fields'] == expected['fields']
        assert row['eligibility'] == expected['eligibility']
        assert not row['mobile'] and row['whatsapp_status'] == 'skipped'
        assert row['letter']['subject'].startswith('DEMO ONLY:')
        file = store.submission_pdf(row['id'])
        reader = PdfReader(io.BytesIO(file))
        text = '\n'.join(page.extract_text() for page in reader.pages)
        assert 'NOT FOR OFFICIAL SUBMISSION' in text
        public = cases.public_status(row)
        assert public['status'] == row['status'] and public['steps']
        case_report.append({'reference': row['ref'], 'service': row['request_type'], 'status': row['status'], 'reason': row['reason'], 'id': row['id']})
    demo_intents = [x for x in store.list_intents() if x['id'].startswith(PACK)]
    assert len(demo_intents) == len(examples)
    assert all(not x['mobile'] and x['notify'] == 0 for x in demo_intents)
    probes = []
    for f in plan['forms']:
        hits = rag._by_words(f['title'], current)
        expected = 'Form: ' + f['id']
        accepted = [x for x in hits if x[3] >= rag.MIN_WORDS][:4]
        probes.append({'title': f['title'], 'found_in_top4': expected in [h[1] for h in accepted]})
    report = {'summary': summary, 'checks': ['all active form data matches the prepared pack',
              'original form fields and document lists preserved', 'all public documents match stored text and chunk counts',
              'three upcoming meetings with six agenda items and ten FAQs each',
              'all demo cases readable through application status and PDF readers',
              'no callable demo numbers; notifications disabled'],
              'title_retrieval_passed': sum(x['found_in_top4'] for x in probes), 'title_retrieval_total': len(probes),
              'retrieval_probes': probes, 'cases': case_report,
              'limitations': ['No APA feature exists in the inspected code or schema; January application-readiness guidance was added.',
                              'Current fees, processing times, application windows and any missing official requirements need office confirmation.',
                              'The four empty form document lists remain explicitly described as unspecified, not invented.',
                              'Original historical meeting outcomes and the health campaign schedule were not invented.',
                              'Verification covers database and application readers; no calls, messages or government submissions were made.']}
    dump(OUT / 'verification.json', report)
    body = '# Database completion report\n\nApplied to the shared production database on 13 December 2026.\n\n'
    body += '\n'.join(f'- {k.replace("_", " ")}: {v}' for k, v in summary.items() if k not in ('pack', 'applied_at'))
    body += '\n\n## Verification\n\n' + '\n'.join('- ' + c for c in report['checks'])
    body += f'\n- Form-title retrieval: {report["title_retrieval_passed"]}/{len(probes)} in the accepted top four.\n'
    body += '\n## Demo applications\n\n| Reference | Service | Status | Reason |\n|---|---|---|---|\n'
    body += '\n'.join(f"| {r['reference']} | {r['service']} | {r['status']} | {r['reason'] or ''} |" for r in case_report)
    body += '\n\n## Remaining source limitations\n\n' + '\n'.join('- ' + x for x in report['limitations'])
    body += '\n\n## Files\n\n`plan.json` contains all guidance and the complete question inventory. `forms-before.json`, `knowledge-before.json`, `chunks-before.json`, `hashes-before.json` and `legacy-status-backup.json` preserve changed data. `demo-cases.json` and the PDFs contain only synthetic applicants.\n'
    (OUT / 'REPORT.md').write_text(body, encoding='utf-8')
    print(json.dumps({'verified': True, 'summary': summary, 'title_retrieval': f'{report["title_retrieval_passed"]}/{len(probes)}',
                      'report': str(OUT / 'REPORT.md')}, indent=2))


if __name__ == '__main__':
    main()
