import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime

sys.path.insert(0, '.')
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from mailbot.normalize import normalize_email_message
from mailbot.config import load_settings
from mailbot.classify import classify

BASE = 'D:/Downloads/mail-dataset'
WORK = 'work'
settings = load_settings('config/settings.json')

PATTERNS = {
    'api_key': r'(?i)(apikey|api_key|sk-[A-Za-z0-9_-]{10,}|ghp_[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{12}|Bearer\s+[A-Za-z0-9._-]{10,})',
    'phone_kr': r'0\d{1,2}[-.\s]?\d{3,4}[-.\s]?\d{4}',
    'rrn': r'\d{6}[-]?[1-4]\d{6}',
    'biz_no': r'\d{3}-\d{2}-\d{5}',
    'bank_like': r'\d{3,4}-\d{2,6}-\d{2,6}',
    'code_like': r'(?i)(로그인 코드|보안 코드|verification code|security code|인증코드)\D{0,20}([0-9]{4,8})',
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def immediate_review_for(result):
    reasons = []
    for reason in result.high_risk_reasons:
        reasons.append(f'고위험 사유: {reason}')
    if result.ambiguity and '애매한 확인 필요' not in result.high_risk_reasons:
        reasons.append('하위 유형: 애매한 확인 필요')
    if result.attachment_required:
        reasons.append('고위험 사유: 첨부 필요')
    if result.action in ('작업', '답장'):
        reasons.append(f'행동: {result.action}')
    if result.subtype == '일정 확인':
        reasons.append('하위 유형: 일정 확인')
    return {'flag': bool(reasons), 'reasons': list(dict.fromkeys(reasons))}


def sensitive_hits(row):
    text = ' '.join(str(row.get(k) or '') for k in ['body_text', 'label_reason', 'subject', 'from_name'])
    return {name: bool(re.search(pattern, text)) for name, pattern in PATTERNS.items()}


def main():
    with open(os.path.join(BASE, 'dataset.csv'), encoding='utf-8-sig', newline='') as f:
        source_rows = list(csv.DictReader(f))

    records = []
    for source in source_rows:
        dataset_id = source['id']
        account_id = dataset_id.split('_')[0]
        account_address = source['account']
        eml_path = os.path.join(BASE, source['eml_file'])
        with open(eml_path, 'rb') as f:
            raw = f.read()
        message = normalize_email_message(raw, account_id, 'file')
        result = classify(message, settings.account(account_id))

        has_reference = bool(re.search(r'첨부|붙임', message.body_text or ''))
        if has_reference and message.attachments:
            reference_note = '본문 참조와 실제 첨부 있음'
        elif has_reference and not message.attachments:
            reference_note = '본문 참조만 있고 실제 첨부 없음'
        elif not has_reference and message.attachments:
            reference_note = '본문에 참조 표현은 없지만 실제 첨부 있음'
        else:
            reference_note = ''

        hits = sensitive_hits(source)
        record = {
            'schema_version': '1.0',
            'record_type': 'email_labeling_sheet',
            'id': dataset_id,
            'batch': source.get('batch', ''),
            'batch_no': 1 if source.get('batch') == 'batch1' else 2,
            'sample_type': 'real_api',
            'account': account_id,
            'account_address': account_address,
            'source': {
                'root': BASE,
                'file': source['eml_file'],
                'eml_size_bytes': os.path.getsize(eml_path),
            },
            'normalization': {
                'message_id': message.message_id,
                'from': message.sender,
                'from_name': source.get('from_name', ''),
                'to': list(message.recipients),
                'subject': message.subject,
                'date': message.received_at.isoformat() if message.received_at else source.get('date', ''),
                'body_text': message.body_text,
                'html_text': message.html_text,
                'attachments': [
                    {
                        'filename': attachment.filename,
                        'extension': attachment.extension,
                        'content_type': attachment.content_type,
                    }
                    for attachment in message.attachments
                ],
                'attachment_count': len(message.attachments),
                'has_attachment_reference': has_reference,
                'attachment_references': [],
                'attachment_reference_note': reference_note,
                'privacy': {
                    'body_masked': False,
                    'html_masked': False,
                    'notes': ['원본 검토용; 공유 전 마스킹 필요'],
                },
            },
            'draft_label': {
                'label': source.get('label', ''),
                'category_group': source.get('category_group', ''),
                'label_reason': source.get('label_reason', ''),
            },
            'rule_classification': {
                'category': result.category,
                'subtype': result.subtype,
                'action': result.action,
                'confidence': result.confidence,
                'visibility': result.visibility,
                'high_risk_reasons': list(result.high_risk_reasons),
                'ambiguity': result.ambiguity,
                'draft_eligible': result.draft_eligible,
                'draft_block_reasons': list(result.draft_block_reasons),
                'attachment_required': result.attachment_required,
                'attachment_flag': result.attachment_flag,
                'reason': result.reason,
            },
            'rule_immediate_review': immediate_review_for(result),
            'labeling': {
                'status': 'todo',
                'label_category': None,
                'label_subtype': None,
                'label_draft_eligible': None,
                'label_detail': None,
                'is_core': None,
                'note': '',
            },
            'masking_status': 'raw_draft',
            'sensitivity': 'high',
            'sensitive_hits': hits,
            'notes': [
                '2차 데이터셋 90통(1차 30 + 추가 60)이에요.',
                '최종 라벨은 사용자 라벨링 대기 상태예요.',
                '공유 전에는 마스킹과 민감정보 스캔이 필요해요.',
            ],
        }
        records.append(record)

    jsonl_path = os.path.join(WORK, 'dataset2-90.jsonl')
    csv_path = os.path.join(WORK, 'dataset2-90.csv')
    manifest_path = os.path.join(WORK, 'dataset2-90.manifest.json')

    with open(jsonl_path, 'w', encoding='utf-8') as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n')

    csv_fields = [
        'id', 'batch', 'batch_no', 'account', 'account_address', 'category_group',
        'draft_label', 'draft_label_reason', 'subject', 'from_name', 'from_email', 'date',
        'eml_file', 'eml_size_bytes', 'attachment_count', 'attachments', 'body_chars',
        'body_sha256', 'message_id', 'labeling_status', 'label_category', 'label_subtype',
        'label_draft_eligible', 'label_detail', 'is_core', 'note', 'masking_status',
        'sensitivity', 'rule_category', 'rule_subtype', 'rule_action',
        'rule_draft_eligible', 'rule_immediate_review', 'rule_high_risk_reasons',
        'rule_ambiguity',
    ]
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        for record in records:
            normalization = record['normalization']
            draft = record['draft_label']
            rule = record['rule_classification']
            body = normalization.get('body_text') or ''
            writer.writerow({
                'id': record['id'],
                'batch': record['batch'],
                'batch_no': record['batch_no'],
                'account': record['account'],
                'account_address': record['account_address'],
                'category_group': draft['category_group'],
                'draft_label': draft['label'],
                'draft_label_reason': draft['label_reason'],
                'subject': normalization.get('subject', ''),
                'from_name': normalization.get('from_name', ''),
                'from_email': normalization.get('from', ''),
                'date': normalization.get('date', ''),
                'eml_file': record['source']['file'],
                'eml_size_bytes': record['source']['eml_size_bytes'],
                'attachment_count': normalization.get('attachment_count', 0),
                'attachments': '; '.join(attachment['filename'] for attachment in normalization.get('attachments', [])),
                'body_chars': len(body),
                'body_sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(),
                'message_id': normalization.get('message_id', ''),
                'labeling_status': record['labeling']['status'],
                'label_category': 'TBD',
                'label_subtype': 'TBD',
                'label_draft_eligible': 'TBD',
                'label_detail': 'TBD',
                'is_core': 'TBD',
                'note': '라벨링 대기',
                'masking_status': record['masking_status'],
                'sensitivity': record['sensitivity'],
                'rule_category': rule['category'],
                'rule_subtype': rule['subtype'],
                'rule_action': rule['action'],
                'rule_draft_eligible': 'true' if rule['draft_eligible'] else 'false',
                'rule_immediate_review': 'true' if record['rule_immediate_review']['flag'] else 'false',
                'rule_high_risk_reasons': '; '.join(rule['high_risk_reasons']),
                'rule_ambiguity': 'true' if rule['ambiguity'] else 'false',
            })

    ids = [record['id'] for record in records]
    sensitive_scan = {}
    for name in PATTERNS:
        sensitive_scan[name] = {
            'count': sum(1 for record in records if record['sensitive_hits'].get(name)),
            'ids': [record['id'] for record in records if record['sensitive_hits'].get(name)],
        }

    manifest = {
        'dataset': 'mail-dataset-2',
        'version': '90',
        'schema_version': '1.0',
        'created_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'source_root': BASE,
        'row_count': len(records),
        'batch_counts': dict(Counter(record['batch'] for record in records)),
        'account_counts': dict(Counter(record['account'] for record in records)),
        'draft_label_distribution': dict(Counter(record['draft_label']['label'] for record in records)),
        'category_group_distribution': dict(Counter(record['draft_label']['category_group'] for record in records)),
        'labeling_status': dict(Counter(record['labeling']['status'] for record in records)),
        'id_set_hash': hashlib.sha256(';'.join(sorted(ids)).encode('utf-8')).hexdigest(),
        'masking_status': 'raw_draft',
        'sensitivity': 'high',
        'sensitive_scan': sensitive_scan,
        'note': '2차 90통(1차 30 + 추가 60)이에요. 최종 라벨은 사용자 라벨링 대기이고, 공유 전 마스킹이 필요해요.',
        'files': {
            'jsonl': {
                'path': 'dataset2-90.jsonl',
                'rows': len(records),
                'sha256': sha256(jsonl_path),
                'bytes': os.path.getsize(jsonl_path),
            },
            'csv': {
                'path': 'dataset2-90.csv',
                'rows': len(records),
                'sha256': sha256(csv_path),
                'bytes': os.path.getsize(csv_path),
            },
        },
    }
    with open(manifest_path, 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
        handle.write('\n')

    print('wrote', jsonl_path, csv_path, manifest_path)
    print('rows', len(records))
    print('batch', dict(Counter(record['batch'] for record in records)))
    print('labeling', dict(Counter(record['labeling']['status'] for record in records)))
    print('draft labels', dict(Counter(record['draft_label']['label'] for record in records)))


if __name__ == '__main__':
    main()
