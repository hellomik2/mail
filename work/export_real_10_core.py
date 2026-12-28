import csv
import hashlib
import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, '.')
from mailbot.normalize import normalize_email_message
from mailbot.config import load_settings
from mailbot.classify import classify

BASE = 'D:/Downloads/mail-dataset'
WORK = 'work'
settings = load_settings('config/settings.json')

MAPPING = [
    (6, 'biz_01', 'biz', 'biz@publikgasan.com', '확인 필요', '첨부 확인 필요', False, '', '첨부 확인 전 초안 없음'),
    (7, 'biz_02', 'biz', 'biz@publikgasan.com', '답장 필요', '답변 필요(초안 대상)', True, '', '저위험 답장'),
    (8, 'biz_03', 'biz', 'biz@publikgasan.com', '답장 필요', '답변 필요(초안 대상)', False, '', '계약·법적 고위험'),
    (9, 'biz_05', 'biz', 'biz@publikgasan.com', '확인 필요', '정보 공유(확인만)', False, '', '정보 공유'),
    (10, 'biz_06', 'biz', 'biz@publikgasan.com', '확인 필요', '애매한 확인 필요', False, '', '벤더 제안/방문 일정'),
    (11, 'biz_08', 'biz', 'biz@publikgasan.com', '광고성·스팸', '', False, '광고성', '광고/가격/수신거부'),
    (12, 'biz_09', 'biz', 'biz@publikgasan.com', '보통', '', False, '', '서비스 안내'),
    (13, 'worua19_01', 'worua19', 'worua19@naver.com', '답장 필요', '답변 필요(초안 대상)', True, '', '관리자 페이지 확인'),
    (14, 'worua19_03', 'worua19', 'worua19@naver.com', '작업 필요', '답변 필요(초안 대상)', False, '', '유료 시범/예산'),
    (15, 'worua19_04', 'worua19', 'worua19@naver.com', '확인 필요', '애매한 확인 필요', False, '', '정보 전달/문의 안내'),
]


def check_items_for(label_category, label_subtype):
    if label_category == '광고성·스팸':
        return ['수신거부/광고 여부 확인', '스팸 신고/차단 검토']
    if label_category == '보통':
        return ['회신 필요 여부 확인', '안내/알림 성격 확인']
    if label_category == '일반(미처리)':
        return ['업무 연락 여부 확인']
    if label_subtype == '첨부 확인 필요':
        return ['첨부 파일 실재 여부 확인', '첨부 내용/조건 확인', '필요 시 요청자 확인']
    if label_subtype == '정보 공유(확인만)':
        return ['자료 최신성/범위 확인', '추가 요청 여부 확인']
    if label_subtype == '애매한 확인 필요':
        return ['정보 공유와 요청 신호 확인', '필요한 조치/범위 확인']
    if label_subtype == '일정 확인':
        return ['일정/가능 시간 확인', '방문/미팅 목적 확인']
    if label_category == '답장 필요':
        return ['요청 내용/일정 확인', '답변에 필요한 추가 정보 확인']
    if label_category == '작업 필요':
        return ['작업 범위/일정/예산 확인', '담당/진행 방식 확인']
    return ['요청/회신 필요 여부 확인']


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


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    with open(os.path.join(BASE, 'dataset.csv'), encoding='utf-8-sig', newline='') as f:
        source_rows = {row['id']: row for row in csv.DictReader(f)}

    records = []
    for labels_id, dataset_id, account_id, account_address, cat, subtype, draft, detail, note in MAPPING:
        source = source_rows[dataset_id]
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
            reference_note = "본문에 참조 표현은 없지만 실제 첨부 있음"
        else:
            reference_note = ''

        gold = {
            'labels_id': str(labels_id),
            'dataset_id': dataset_id,
            'sample_type': 'real_api',
            'account': account_id,
            'account_address': account_address,
            'label_category': cat,
            'label_subtype': subtype,
            'label_draft_eligible': draft,
            'label_detail': detail,
            'is_core': True,
            'status': 'ready',
            'note': note,
        }
        expected = {
            'label_category': cat,
            'label_subtype': subtype,
            'label_draft_eligible': draft,
        }
        classification = {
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
        }
        category_match = result.category == cat
        subtype_match = (result.subtype or '') == (subtype or '')
        draft_match = result.draft_eligible == draft
        match = category_match and subtype_match and draft_match
        task_eligible = cat in ('작업 필요', '답장 필요') and subtype == '답변 필요(초안 대상)'

        records.append({
            'schema_version': '1.0',
            'record_type': 'email_classification',
            'id': dataset_id,
            'labels_id': str(labels_id),
            'source': {
                'root': BASE,
                'file': source['eml_file'],
                'eml_size_bytes': os.path.getsize(eml_path),
            },
            'sample_type': 'real_api',
            'account': account_id,
            'account_address': account_address,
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
            'gold': gold,
            'expected': expected,
            'classification': classification,
            'immediate_review': immediate_review_for(result),
            'check_items': check_items_for(cat, subtype),
            'task_registration': {
                'eligible': task_eligible,
                'registered': False,
                'rule': '분류 action이 작업/답장이고 category가 작업 필요/답장 필요일 때 대상',
                'note': '작업 등록 대상이지만 1차 PoC에서는 자동 등록하지 않고 수동 안내',
            },
            'match': match,
            'match_details': {
                'category_matches': category_match,
                'subtype_matches': subtype_match,
                'draft_eligible_matches': draft_match,
            },
            'review_check': {
                'basis': '제안 라벨 매핑 + 규칙 분류',
                'manual_confirmed': False,
                'manual_basis': '',
                'note': '라벨 확정 전 검토용이에요. 설정 안전 실패와 규칙/라벨 불일치를 구분해서 봐야 해요.',
            },
            'masking_status': 'raw_draft',
            'sensitivity': 'high',
        })

    jsonl_path = os.path.join(WORK, 'real-10-core.jsonl')
    csv_path = os.path.join(WORK, 'real-10-core.csv')
    manifest_path = os.path.join(WORK, 'real-10-core.manifest.json')

    with open(jsonl_path, 'w', encoding='utf-8') as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n')

    csv_fields = [
        'labels_id', 'id', 'account', 'account_address', 'source_file', 'sample_type',
        'subject', 'from_name', 'date', 'label_category', 'label_subtype',
        'label_draft_eligible', 'label_detail', 'is_core', 'status',
        'classifier_category', 'classifier_subtype', 'classifier_action',
        'classifier_draft_eligible', 'immediate_review', 'match',
        'check_items', 'note', 'masking_status', 'body_chars', 'body_sha256',
        'attachment_count', 'attachments',
    ]
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        for record in records:
            normalization = record['normalization']
            gold = record['gold']
            classification = record['classification']
            body = normalization.get('body_text') or ''
            writer.writerow({
                'labels_id': gold['labels_id'],
                'id': gold['dataset_id'],
                'account': gold['account'],
                'account_address': gold['account_address'],
                'source_file': record['source']['file'],
                'sample_type': gold['sample_type'],
                'subject': normalization.get('subject', ''),
                'from_name': normalization.get('from_name', ''),
                'date': normalization.get('date', ''),
                'label_category': gold['label_category'],
                'label_subtype': gold['label_subtype'],
                'label_draft_eligible': 'true' if gold['label_draft_eligible'] else 'false',
                'label_detail': gold['label_detail'],
                'is_core': 'true' if gold['is_core'] else 'false',
                'status': gold['status'],
                'classifier_category': classification['category'],
                'classifier_subtype': classification['subtype'],
                'classifier_action': classification['action'],
                'classifier_draft_eligible': 'true' if classification['draft_eligible'] else 'false',
                'immediate_review': 'true' if record['immediate_review']['flag'] else 'false',
                'match': 'true' if record['match'] else 'false',
                'check_items': '; '.join(record['check_items']),
                'note': gold['note'],
                'masking_status': record['masking_status'],
                'body_chars': len(body),
                'body_sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(),
                'attachment_count': normalization.get('attachment_count', 0),
                'attachments': '; '.join(attachment['filename'] for attachment in normalization.get('attachments', [])),
            })

    ids = [record['gold']['dataset_id'] for record in records]
    manifest = {
        'dataset': 'real-10-core',
        'schema_version': '1.0',
        'created_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'source_root': BASE,
        'formats': ['jsonl', 'csv'],
        'row_count': len(records),
        'ids': ids,
        'id_set_hash': hashlib.sha256(';'.join(sorted(ids)).encode('utf-8')).hexdigest(),
        'masking_status': 'raw_draft',
        'sensitivity': 'high',
        'note': '제안 라벨/규칙 분류 검토용이에요. 공유 전 마스킹과 라벨 확정이 필요해요.',
        'files': {
            'jsonl': {
                'path': 'real-10-core.jsonl',
                'rows': len(records),
                'sha256': sha256(jsonl_path),
                'bytes': os.path.getsize(jsonl_path),
            },
            'csv': {
                'path': 'real-10-core.csv',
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
    print('match true', sum(1 for record in records if record['match']))
    print('match false', sum(1 for record in records if not record['match']))


if __name__ == '__main__':
    main()
