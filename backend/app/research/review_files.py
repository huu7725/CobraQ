"""Read filled teacher PDF forms and stage an all-or-nothing research revision batch."""
from __future__ import annotations
from datetime import date
from io import BytesIO
import hashlib
import json
from pathlib import Path
import re
import tempfile
from pypdf import PdfReader
from .schemas import digest
from .store import CorpusStore, _review_lock, write_jsonl

SCHEMA = 'cobraq-teacher-pdf-v1'
DECISIONS = {'approve':'teacher_approved','revise':'review_required','reject':'rejected','unsure':'review_required'}
KINDS = ('chunks','questions','gold')

def _text(fields, name):
    value = fields.get(name, {}).get('/V', '')
    if value is None: return ''
    value = str(value)
    if len(value) > 20000: raise ValueError('Nội dung một ô vượt quá 20000 ký tự')
    return value.strip()

def read_forms(files):
    actions, seen = [], set()
    for filename, content in files:
        try:
            pdf = PdfReader(BytesIO(content), strict=False)
            if pdf.is_encrypted: raise ValueError('Không dùng phiếu có mật khẩu')
            if len(pdf.pages) > 150: raise ValueError('Một phiếu vượt quá 150 trang')
            metadata = json.loads(str((pdf.metadata or {}).get('/CobraQReview', '{}')))
            if metadata.get('schema') != SCHEMA: raise ValueError('Đây không phải phiếu PDF có ô điền của CobraQ')
            items = metadata.get('items')
            if not isinstance(items, list) or not 1 <= len(items) <= 500: raise ValueError('Danh mục phiếu không hợp lệ')
            fields = pdf.get_fields() or {}
            if not fields: raise ValueError('Phiếu không còn ô điền; hãy gửi bản đã lưu, không dùng bản in thành PDF')
            reviewer = _text(fields, 'reviewer')
            reviewed_at = _text(fields, 'reviewed_at')
            for item in items:
                kind, row_id, prefix, expected = (item.get(k) for k in ('kind','id','prefix','hash'))
                if kind not in KINDS or not isinstance(row_id,str) or not isinstance(prefix,str) or not re.fullmatch(r'[a-z][0-9]{1,5}',prefix) or not isinstance(expected,str) or not re.fullmatch('[0-9a-f]{64}',expected):
                    raise ValueError('Mã mục hoặc mã đối chiếu trong phiếu không hợp lệ')
                decision = _text(fields, prefix+'_decision').lstrip('/')
                if decision in ('','Off'): continue
                if decision not in DECISIONS: raise ValueError(f'{row_id}: quyết định không hợp lệ')
                if not reviewer or len(reviewer)>200: raise ValueError('Điền họ tên hoặc mã giáo viên ở trang đầu')
                try: date.fromisoformat(reviewed_at)
                except ValueError as exc: raise ValueError('Điền ngày duyệt ở trang đầu theo YYYY-MM-DD') from exc
                key=(kind,row_id)
                if key in seen: raise ValueError(f'{row_id}: mục có quyết định xuất hiện nhiều lần; chọn một bản thống nhất')
                seen.add(key)
                note=_text(fields,prefix+'_notes')
                if decision!='approve' and not note: raise ValueError(f'{row_id}: ghi lý do khi cần sửa, loại hoặc chưa đủ thông tin')
                values={}
                required=('text',) if kind=='chunks' else ('stem','A','B','C','D','answer','explanation') if kind=='questions' else ('A','B','C','other')
                for field in required:
                    name=prefix+'_'+field
                    if name not in fields and not (kind=='questions' and field in 'ABCD'):
                        raise ValueError(f'{row_id}: thiếu ô nội dung {field}')
                    values[field]=_text(fields,name)
                actions.append({'kind':kind,'id':row_id,'expected_hash':expected,'decision':DECISIONS[decision],
                                'teacher':reviewer,'teacher_date':reviewed_at,'notes':note,'values':values,
                                'file':Path(filename).name,'file_hash':hashlib.sha256(content).hexdigest()})
        except (ValueError,KeyError) as exc:
            raise ValueError(f'{Path(filename).name}: {exc}') from exc
        except Exception as exc:
            raise ValueError(f'{Path(filename).name}: không đọc được PDF có ô điền') from exc
    return sorted(actions,key=lambda a:KINDS.index(a['kind']))

def _original_spacing(value, original):
    # PDF appearances contain explicit soft line breaks. Preserve the source text
    # when only layout whitespace differs; retain actual teacher edits.
    if re.sub(r"\s+", " ", value).strip() == re.sub(r"\s+", " ", original).strip():
        return original
    return value


def _stage(store, actions, actor):
    snapshot={kind:store.rows(kind) for kind in KINDS}
    with tempfile.TemporaryDirectory(prefix='cobraq-review-import-') as directory:
        folder=Path(directory)
        write_jsonl(folder/'corpus/chunks.jsonl',snapshot['chunks'])
        write_jsonl(folder/'datasets/independent_review_60.jsonl',snapshot['questions'])
        import csv
        gold=folder/'datasets/retrieval_gold_recovered.csv';gold.parent.mkdir(parents=True,exist_ok=True)
        if snapshot['gold']:
            columns=list(dict.fromkeys(key for row in snapshot['gold'] for key in row))
            with gold.open('w',encoding='utf-8',newline='') as stream:
                writer=csv.DictWriter(stream,fieldnames=columns);writer.writeheader();writer.writerows(snapshot['gold'])
        staged=CorpusStore(folder);summaries=[]
        for action in actions:
            kind,row_id=action['kind'],action['id']
            current=next((r for r in staged.rows(kind) if r['id']==row_id),None)
            if current is None or digest(current)!=action['expected_hash']:
                raise ValueError(f'{row_id}: dữ liệu đã đổi hoặc phiếu đã nhập; cần đối chiếu lại')
            values=action['values']
            kwargs={'expected_hash':action['expected_hash'],'decision':action['decision'],'reviewer':action['teacher'],
                    'notes':json.dumps({'source':'teacher_pdf','teacher_date':action['teacher_date'],'uploaded_by':actor,
                                       'file':action['file'],'file_hash':action['file_hash'],'teacher_comment':action['notes']},ensure_ascii=False)}
            if kind=='chunks': kwargs['source_text']=_original_spacing(values['text'],current['text'])
            if kind=='questions':
                question={**current['question'],'choices':dict(current['question']['choices'])}
                question.update(stem=_original_spacing(values['stem'],question['stem']),correct_answer=_original_spacing(values['answer'],question['correct_answer']),explanation=_original_spacing(values['explanation'],question['explanation']))
                if question['question_type']=='multiple_choice':question['choices']={key:_original_spacing(values[key],question['choices'][key]) for key in 'ABCD'}
                kwargs['question']=question
            if kind=='gold':
                candidates=json.loads(current['candidate_chunk_ids'])
                selected=[]
                for key in 'ABC':
                    value=values[key].lstrip('/')
                    if value not in ('','Off','No','Yes'):
                        raise ValueError(f'{row_id}: dấu chọn nguồn không hợp lệ')
                    if value=='Yes':
                        if key not in candidates:raise ValueError(f'{row_id}: không có nguồn gợi ý {key}')
                        selected.append(candidates[key])
                if values['other'] and action['decision']=='teacher_approved':
                    raise ValueError(f'{row_id}: nguồn ngoài A/B/C cần được ánh xạ trước; giữ phiếu ở trạng thái cần sửa')
                kwargs['relevant_chunk_ids']=selected
                if values['other']:kwargs['notes']+='\nNguồn khác: '+values['other']
            try: staged.review(kind,row_id,**kwargs)
            except (ValueError,KeyError) as exc:raise ValueError(f'{row_id}: {exc}') from exc
            summaries.append({'kind':kind,'id':row_id,'decision':action['decision'],'teacher':action['teacher'],'teacher_date':action['teacher_date']})
        events=[(p.relative_to(folder),p.read_bytes()) for p in sorted((folder/'reviews').glob('*/*.json'))]
    return snapshot,summaries,events

def process_forms(store, files, actor, *, expected_preview_hash=None):
    actions=read_forms(files)
    with _review_lock:
        snapshot,summaries,events=_stage(store,actions,actor)
        preview_hash=digest({'snapshot':snapshot,'actions':actions,'actor':actor})
        if expected_preview_hash is not None:
            if expected_preview_hash!=preview_hash:raise ValueError('Phiếu hoặc dữ liệu đã thay đổi sau khi kiểm tra; kiểm tra lại trước khi nhập')
            written=[]
            try:
                for relative,data in events:
                    path=store.root/relative
                    if path.exists():raise ValueError('Trùng mã revision; hãy kiểm tra lại')
                    path.parent.mkdir(parents=True,exist_ok=True)
                    temporary=path.with_suffix('.tmp')
                    written.append(temporary);temporary.write_bytes(data)
                    temporary.replace(path);written[-1]=path
            except Exception:
                for path in reversed(written):path.unlink(missing_ok=True)
                raise
        return {'count':len(actions),'rows':summaries,'preview_hash':preview_hash,
                'imported':expected_preview_hash is not None,'notice':'Không có quyết định đã điền' if not actions else 'Đã kiểm tra đủ điều kiện nhập'}
