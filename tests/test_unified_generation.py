import json
from pathlib import Path
import tempfile
import unittest
from backend.app.research.generation import messages, generate, model_question
from backend.app.research.schemas import ExamRequest, Question, SourceChunk
from backend.app.research.store import CorpusStore, write_jsonl
from backend.app.services.aqg_prompt import build_exam_messages
from backend.app.services.question_schema import parse_model_output
from research.train_lora import load_jsonl
from research.run_exploratory import INPUT_FILES, load_completed_rows, validate_resume_provenance
from copy import deepcopy


class UnifiedGenerationTests(unittest.TestCase):
    def test_resume_accepts_only_frozen_request_prefix(self):
        requests = [{"prompt_id": "q1", "lesson_id": "lesson_01"}]
        row = {"condition": "C0", "prompt_id": "q1", "request": requests[0],
               "data_policy": "unreviewed_exploratory", "status": "error"}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "results.jsonl"
            path.write_text(json.dumps(row) + "\n", encoding="utf-8")
            self.assertEqual(load_completed_rows(path, requests), [row])
            for changed in ({**row, "condition": "C2"},
                            {**row, "request": {"prompt_id": "q1", "lesson_id": "lesson_02"}},
                            {**row, "data_policy": "reviewed_only"}):
                path.write_text(json.dumps(changed) + "\n", encoding="utf-8")
                with self.assertRaises(ValueError): load_completed_rows(path, requests)

    def test_resume_rejects_incomplete_tail_or_duplicate_rows(self):
        request = {"prompt_id": "q1"}
        row = {"condition": "C0", "prompt_id": "q1", "request": request,
               "data_policy": "unreviewed_exploratory"}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "results.jsonl"
            for content in (json.dumps(row), (json.dumps(row) + "\n") * 2):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError): load_completed_rows(path, [request])

    def test_resume_rejects_changed_inputs_model_and_runtime_but_allows_runner_bookkeeping(self):
        original = {key: {} for key in ("config", "packages", "model_sha256", "adapter_sha256")}
        original.update(selected_prompt_ids=["q1"], input_sha256={name: "hash" for name in INPUT_FILES},
                        code_sha256={"backend/app/services/aqg_prompt.py": "prompt",
                                     "research/run_exploratory.py": "old-runner"})
        current = deepcopy(original)
        current["code_sha256"]["research/run_exploratory.py"] = "new-runner"
        validate_resume_provenance(original, current)
        for group in ("config", "packages", "model_sha256", "adapter_sha256", "input_sha256", "code_sha256"):
            changed = deepcopy(current)
            key = "backend/app/services/aqg_prompt.py" if group == "code_sha256" else (
                "corpus.jsonl" if group == "input_sha256" else "changed")
            changed[group][key] = "different"
            with self.assertRaises(ValueError): validate_resume_provenance(original, changed)

    def test_runtime_uses_shared_training_prompt_contract(self):
        request = ExamRequest(query="Liên hợp quốc", lesson_id=1, difficulty=2, configuration="C0")
        self.assertEqual(messages(request, []), build_exam_messages(lesson_id="lesson_01", question_type="multiple_choice",
                         difficulty=2, bloom_level="understand", learning_objective=request.query))

    def test_strict_envelope_and_duplicate_keys(self):
        q = {"question_type":"short_essay", "stem":"Trình bày vai trò của tổ chức này?", "choices":[],
             "correct_answer":"Duy trì hòa bình quốc tế.", "explanation":"Nguồn SGK nêu rõ vai trò duy trì hòa bình quốc tế."}
        raw = json.dumps({"questions":[q]})
        self.assertEqual(len(parse_model_output(raw, "short_essay").questions), 1)
        for bad in (json.dumps(q), "```json\n" + raw + "\n```", '{"questions":[],"questions":[]}'):
            with self.assertRaises(ValueError): parse_model_output(bad, "short_essay")

    def test_recovered_api_parses_the_canonical_model_envelope(self):
        with tempfile.TemporaryDirectory() as folder:
            q = Question(question_type="multiple_choice", stem="Tổ chức này được thành lập năm nào?",
                         choices={"A":"1945","B":"1946","C":"1947","D":"1948"}, correct_answer="A",
                         explanation="Theo sách giáo khoa, tổ chức này thành lập năm 1945.")
            raw = json.dumps({"questions":[model_question(q)]})
            result = generate(ExamRequest(query="Liên hợp quốc",lesson_id=1,configuration="C0"), CorpusStore(Path(folder)),
                              backend=lambda r,c: ({"raw_output":raw}, c))
            self.assertTrue(result["valid_schema"])
            self.assertEqual(result["question"], q.model_dump())
            self.assertEqual(result["prompt_version"], "2.1")

    def test_draft_rag_is_explicit_and_never_changes_review_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            store = CorpusStore(Path(folder))
            source = SourceChunk(id="draft", text="Liên hợp quốc thành lập năm 1945 nhằm duy trì hòa bình và an ninh quốc tế.",
                                 source="SGK", source_sha256="0"*64, book_page=7, pdf_page=9, lesson_id=1,
                                 lesson_title="Liên hợp quốc", topic_id=1, provenance="review_pdf_extract")
            write_jsonl(store.root / "corpus/chunks.jsonl", [source.model_dump()])
            q = {"question_type":"multiple_choice", "stem":"Liên hợp quốc được thành lập vào năm nào?",
                 "choices":[{"label":k,"text":v} for k,v in zip("ABCD",["1945","1946","1947","1948"])],
                 "correct_answer":"A", "explanation":"Theo sách giáo khoa, Liên hợp quốc thành lập năm 1945."}
            raw = json.dumps({"questions":[q]})
            result = generate(ExamRequest(query="Liên hợp quốc",lesson_id=1), store, allow_unreviewed=True,
                              backend=lambda r,c: ({"raw_output":raw}, c))
            self.assertTrue(result["valid_schema"])
            self.assertEqual(result["data_policy"], "unreviewed_exploratory")
            self.assertIn("unapproved_source", result["trust"]["issues"])
            self.assertEqual(store.chunks[0].review_status, "review_required")

    def test_unreviewed_training_requires_explicit_flag_and_keeps_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "train.jsonl"
            row = {"instruction":"Sinh câu hỏi", "response":{}, "review_status":"review_required"}
            write_jsonl(path,[row])
            with self.assertRaises(ValueError): load_jsonl(path)
            self.assertEqual(load_jsonl(path,allow_unreviewed=True)[0]["review_status"], "review_required")
            row["review_status"] = "rejected"; write_jsonl(path,[row])
            with self.assertRaises(ValueError): load_jsonl(path,allow_unreviewed=True)


if __name__ == "__main__": unittest.main()
