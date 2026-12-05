from __future__ import annotations
from io import BytesIO
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject,NameObject,TextStringObject,ArrayObject
from backend.app.api.research import router,get_store
from backend.app.core.security import get_current_user
from backend.app.research.store import CorpusStore,write_jsonl
from backend.app.research.schemas import SourceChunk,Question,digest
from backend.app.research.review_files import SCHEMA,process_forms,read_forms

class TeacherPdfTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=CorpusStore(Path(self.temp.name))
        self.chunk=SourceChunk(id='s1',text='Liên hợp quốc được thành lập năm 1945 để duy trì hòa bình và an ninh quốc tế.',source='SGK',source_sha256='0'*64,book_page=7,pdf_page=9,lesson_id=1,lesson_title='Liên hợp quốc',topic_id=1,provenance='review_pdf_extract').model_dump()
        self.question={'id':'C01','lesson_id':1,'question':Question(question_type='multiple_choice',stem='Liên hợp quốc được thành lập năm nào?',choices={'A':'1945','B':'1946','C':'1947','D':'1948'},correct_answer='A',explanation='Liên hợp quốc được thành lập năm 1945 theo nguồn SGK.').model_dump(),'chunk_ids':['s1'],'book_page':7,'quote':self.chunk['text'],'review_status':'review_required','reviewer_id':'','reviewed_at':''}
        write_jsonl(self.store.root/'corpus/chunks.jsonl',[self.chunk]);write_jsonl(self.store.root/'datasets/independent_review_60.jsonl',[self.question])
        gold={'id':'N01','query':'Liên hợp quốc thành lập năm nào?','lesson_id':1,'candidate_chunk_ids':json.dumps({'A':'s1'}),'relevant_chunk_ids':'[]','review_status':'review_required','reviewer_id':'','reviewed_at':''}
        file=self.store.root/'datasets/retrieval_gold_recovered.csv'
        with file.open('w',encoding='utf-8',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(gold));writer.writeheader();writer.writerow(gold)
        self.user={'sub':'uploader@example.invalid','role':'teacher'}
        app=FastAPI();app.include_router(router,prefix='/api');app.dependency_overrides[get_store]=lambda:self.store;app.dependency_overrides[get_current_user]=lambda:self.user
        self.client=TestClient(app)
    def pdf(self,*,source='approve',question='approve',reviewer='Giáo viên Nguyễn Văn An',when='2026-11-26',bad_question=False,gold=False):
        writer=PdfWriter();writer.add_blank_page(width=595,height=842)
        items=[];values={'reviewer':reviewer,'reviewed_at':when}
        if source:
            items.append({'kind':'chunks','id':'s1','prefix':'s1','hash':digest(self.chunk)})
            values.update(s1_decision='/'+source,s1_text=self.chunk['text'],s1_notes='Đã đối chiếu SGK')
        if question:
            items.append({'kind':'questions','id':'C01','prefix':'q1','hash':digest(self.question)})
            q=self.question['question'];values.update(q1_decision='/'+question,q1_stem=q['stem'],q1_answer=q['correct_answer'],q1_explanation='Giáo viên cần hoàn thiện đáp án trước khi phê duyệt.' if bad_question else q['explanation'],q1_notes='Đã kiểm tra')
            values.update({'q1_'+label:value for label,value in q['choices'].items()})
        if gold:
            row=self.store.rows('gold')[0];items.append({'kind':'gold','id':'N01','prefix':'g1','hash':digest(row)})
            values.update(g1_decision='/approve',g1_A='/Yes',g1_B='/Off',g1_C='/Off',g1_other='',g1_notes='Nguồn A đủ trả lời')
        fields=ArrayObject()
        for name,value in values.items():fields.append(writer._add_object(DictionaryObject({NameObject('/FT'):NameObject('/Tx'),NameObject('/T'):TextStringObject(name),NameObject('/V'):TextStringObject(value)})))
        writer._root_object[NameObject('/AcroForm')]=writer._add_object(DictionaryObject({NameObject('/Fields'):fields}))
        writer.add_metadata({'/CobraQReview':json.dumps({'schema':SCHEMA,'items':items},ensure_ascii=False)})
        stream=BytesIO();writer.write(stream);return stream.getvalue()
    def files(self,**kwargs):return [('teacher.pdf',self.pdf(**kwargs))]
    def no_revisions(self):self.assertEqual(list((self.store.root/'reviews').glob('*/*.json')),[])
    def test_preview_no_write_and_explicit_import(self):
        files=self.files();result=process_forms(self.store,files,self.user['sub']);self.assertEqual(result['count'],2);self.no_revisions()
        result=process_forms(self.store,files,self.user['sub'],expected_preview_hash=result['preview_hash']);self.assertTrue(result['imported']);self.assertEqual(len(self.store.questions()),1)
        event=json.loads(next((self.store.root/'reviews/questions').glob('*.json')).read_text(encoding='utf-8'))
        self.assertEqual(event['row']['reviewer_id'],'Giáo viên Nguyễn Văn An');self.assertIn(self.user['sub'],event['notes'])
    def test_invalid_later_record_writes_nothing(self):
        with self.assertRaises(ValueError):process_forms(self.store,self.files(bad_question=True),self.user['sub'])
        self.no_revisions()
    def test_missing_source_approval_blocks_question(self):
        with self.assertRaises(ValueError):process_forms(self.store,self.files(source=None),self.user['sub'])
        self.no_revisions()
    def test_unfilled_decision_does_not_approve(self):
        result=process_forms(self.store,self.files(source='Off',question='Off'),self.user['sub']);self.assertEqual(result['count'],0);self.no_revisions()
    def test_missing_name_and_invalid_date(self):
        for kwargs in ({'reviewer':''},{'when':'26/11/2026'}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):read_forms(self.files(**kwargs))
    def test_duplicate_files_rejected(self):
        files=self.files()
        with self.assertRaises(ValueError):read_forms(files+files)
    def test_changed_preview_and_repeat_import_rejected(self):
        files=self.files();result=process_forms(self.store,files,self.user['sub'])
        with self.assertRaises(ValueError):process_forms(self.store,files,self.user['sub'],expected_preview_hash='bad')
        self.no_revisions();process_forms(self.store,files,self.user['sub'],expected_preview_hash=result['preview_hash'])
        with self.assertRaises(ValueError):process_forms(self.store,files,self.user['sub'])
    def test_gold_sources_are_applied_first(self):
        files=self.files(gold=True);result=process_forms(self.store,files,self.user['sub']);self.assertEqual(result['count'],3)
        process_forms(self.store,files,self.user['sub'],expected_preview_hash=result['preview_hash']);self.assertEqual(self.store.rows('gold')[0]['review_status'],'teacher_approved')
    def test_write_failure_rolls_back_all_new_revisions(self):
        files=self.files();result=process_forms(self.store,files,self.user['sub']);original=Path.replace;calls=[]
        def fail_second(source,target):
            if Path(target).is_relative_to(self.store.root):
                calls.append(target)
                if len(calls)==2:raise OSError('simulated storage failure')
            return original(source,target)
        with patch.object(Path,'replace',fail_second),self.assertRaises(OSError):process_forms(self.store,files,self.user['sub'],expected_preview_hash=result['preview_hash'])
        self.no_revisions()
    def test_routes_require_teacher_and_preview(self):
        files=[('files',('review.pdf',self.pdf(),'application/pdf'))]
        self.user={'sub':'student@example.invalid','role':'student'}
        self.assertEqual(self.client.post('/api/research/review-files/preview',files=files).status_code,403)
        self.user={'sub':'uploader@example.invalid','role':'teacher'}
        response=self.client.post('/api/research/review-files/preview',files=files);self.assertEqual(response.status_code,200,response.text);self.no_revisions()
        response=self.client.post('/api/research/review-files/import',files=files,data={'preview_hash':response.json()['preview_hash']});self.assertEqual(response.status_code,200,response.text)
    def test_pdf_soft_line_breaks_preserve_original_content(self):
        from backend.app.research.review_files import _original_spacing
        original=self.chunk['text']
        self.assertEqual(_original_spacing(original.replace(' ', '\n', 1),original),original)
        self.assertEqual(_original_spacing('Nội dung giáo viên thực sự sửa',original),'Nội dung giáo viên thực sự sửa')

    def test_nonform_pdf_and_wrong_extension(self):
        with self.assertRaises(ValueError):read_forms([('invalid.pdf',b'invalid')])
        self.assertEqual(self.client.post('/api/research/review-files/preview',files=[('files',('review.txt',b'text','text/plain'))]).status_code,422)

if __name__=='__main__':unittest.main()
