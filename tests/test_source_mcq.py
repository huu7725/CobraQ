from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.research.schemas import SourceChunk
from backend.app.research.store import read_jsonl
from backend.app.services.aqg_prompt import training_messages
from backend.app.services.source_mcq import PROFILE, YEAR, audit, instruction, json_schema, messages
from research.prepare_source_mcq import candidates, make_example, prepare, source_groups, sentence_issue
from research.run_source_mcq import focused_quote, summarize
from research.report_source_mcq import paired_key_comparison, wilson


def chunk(cid="a", page=7, lesson=1, text=None):
    return SourceChunk(id=cid, text=text or "Liên hợp quốc được thành lập năm 1945 để duy trì hòa bình và an ninh quốc tế.",
                       source="SGK", source_sha256="0"*64, book_page=page, pdf_page=page+2,
                       lesson_id=lesson, lesson_title="Liên hợp quốc", topic_id=1, provenance="review_pdf_extract")


class SourceMcqTests(unittest.TestCase):
    def test_instruction_and_incomplete_ocr_never_become_year_facts(self):
        for text in ("Ằ< ứA Trình bày khái quát cuộc kháng chiến giai đoạn 1969 -",
                     "Trình bày khái quát cuộc kháng chiến chống Mỹ trong giai đoạn 1969.",
                     "Việt Nam mở rộng hoạt động đối ngoại trong giai đoạn 1977 -"):
            self.assertTrue(sentence_issue(text))
            self.assertEqual(candidates([chunk(text=text)])[0], [])

    def test_synthetic_statistical_summary_is_paired_and_counts_failures(self):
        rows = [{"condition": c, "prompt_id": str(i), "synthetic_key_match": c == "C3"}
                for c in ("C2", "C3") for i in range(5)]
        comparison = paired_key_comparison(rows, "C2", "C3")
        self.assertEqual(comparison["right_only_correct"], 5)
        self.assertEqual(comparison["exact_mcnemar_p_two_sided"], .0625)
        with self.assertRaises(ValueError): paired_key_comparison(rows[:-1], "C2", "C3")
        lo, hi = wilson(20, 20)
        self.assertGreater(lo, .8)
        self.assertAlmostEqual(hi, 1)

    def test_generated_key_and_mask_are_traceable_not_teacher_approved(self):
        source = chunk()
        facts, _ = candidates([source])
        self.assertEqual(len(facts), 1)
        sample = make_example(facts[0], 0, 42)
        question = sample["response"]["questions"][0]
        chosen = next(c["text"] for c in question["choices"] if c["label"] == question["correct_answer"])
        self.assertEqual(chosen, "1945")
        self.assertNotIn("1945", sample["instruction"])
        self.assertEqual(sample["review_status"], "review_required")
        self.assertIn(facts[0]["statement"], source.text)
        self.assertEqual(len({c["text"] for c in question["choices"]}), 4)

    def test_multiyear_statement_is_not_assigned_an_ambiguous_key(self):
        source = chunk(text="Cuộc kháng chiến từ năm 1945 đến năm 1954 đã diễn ra trên nhiều địa bàn khác nhau.")
        self.assertEqual(candidates([source])[0], [])

    def test_same_page_and_duplicate_sources_share_split_group(self):
        sources = [chunk(), chunk("b", 8), chunk("c", 7, text="Tổ chức này đã có nhiều hoạt động phối hợp quốc tế và bảo vệ hòa bình thế giới.")]
        facts, _ = candidates(sources)
        groups = source_groups(sources, facts)
        self.assertEqual(groups["a"], groups["b"])
        self.assertEqual(groups["a"], groups["c"])

    def test_preparation_freezes_three_disjoint_splits_and_no_target_in_request(self):
        sources = [chunk(str(i), 10+i, text=text) for i, text in enumerate([
            "Tổ chức Liên hợp quốc thành lập năm 1945 để duy trì hòa bình và an ninh quốc tế.",
            "Việt Nam gia nhập tổ chức thương mại thế giới năm 2007 và mở rộng quan hệ kinh tế.",
            "Hiệp hội các quốc gia Đông Nam Á ra đời năm 1967 nhằm tăng cường hợp tác khu vực.",
            "Chiến dịch Điện Biên Phủ kết thúc thắng lợi năm 1954 và đánh dấu bước phát triển mới.",
        ])]
        with tempfile.TemporaryDirectory() as folder, patch("research.prepare_source_mcq.CorpusStore", return_value=SimpleNamespace(chunks=sources, fingerprint="hash")):
            out = Path(folder) / "run"
            result = prepare(out, Path(folder) / "model", train_limit=20, test_limit=20)
            self.assertGreater(result["train"], 0)
            groups = [{r["source_group"] for r in read_jsonl(out/f"{name}.jsonl")} for name in ("train", "validation", "test")]
            self.assertFalse(groups[0] & groups[1] or groups[0] & groups[2] or groups[1] & groups[2])
            for request in read_jsonl(out/"requests.jsonl"):
                self.assertNotIn(request["answer_year"], YEAR.findall(request["instruction"]))
            with self.assertRaises(ValueError): prepare(out, Path(folder) / "model")

    def test_train_and_runtime_share_the_exact_profile_prompt(self):
        record = {"prompt_profile": PROFILE, "instruction": instruction("Năm [NĂM], sự kiện diễn ra."), "context": "Nguồn"}
        self.assertEqual(training_messages(record), messages(record["instruction"], record["context"]))
        self.assertNotIn("nguon_sgk", messages(record["instruction"])[1]["content"])

    def test_audit_catches_wrong_key_prompt_copy_and_answer_leak(self):
        source = chunk()
        fact = candidates([source])[0][0]
        sample = make_example(fact, 0, 42)
        question = sample["response"]["questions"][0]
        request = {**fact}
        self.assertTrue(audit(question, request, [source], [source.id])["mechanical_pass"])
        wrong = deepcopy(question)
        wrong["correct_answer"] = next(c["label"] for c in wrong["choices"] if c["text"] != "1945")
        self.assertFalse(audit(wrong, request, [source], [source.id])["synthetic_key_match"])
        copied = {**question, "explanation": "Mọi dữ kiện phải được ngữ liệu hỗ trợ."}
        self.assertTrue(audit(copied, request, [source], [source.id])["prompt_instruction_leakage"])
        leaked = {**question, "stem": question["stem"] + " Đáp án 1945."}
        self.assertFalse(audit(leaked, request, [source], [source.id])["mechanical_pass"])

    def test_retrieval_quote_uses_query_overlap_not_the_answer_key(self):
        first = "Tổ chức có nhiều thành viên."
        second = "Việt Nam gia nhập Liên hợp quốc năm 1977."
        self.assertEqual(focused_quote(first+" "+second, "Việt Nam gia nhập Liên hợp quốc [NĂM]"), second)

    def test_failure_stays_in_metric_denominator(self):
        rows = [{"condition":"C3", "valid_schema":True, "valid_json":True, "synthetic_key_match":True},
                {"condition":"C3", "failure_stage":"runtime"}]
        summary = summarize(rows, 2)["conditions"]["C3"]
        self.assertEqual(summary["synthetic_key_match_rate"], .5)
        self.assertEqual(summary["schema_valid_count"], 1)
        self.assertEqual(summary["failure_stages"]["runtime"], 1)

    @unittest.skipUnless(importlib.util.find_spec("lmformatenforcer"), "optional GPU runtime dependency")
    def test_actual_json_grammar_accepts_vietnamese_target(self):
        from backend.app.services.model_provider import constrained_json_parser
        sample = make_example(candidates([chunk()])[0][0], 0, 42)
        parser = constrained_json_parser(json_schema())
        for char in json.dumps(sample["response"], ensure_ascii=False):
            self.assertIn(char, parser.get_allowed_characters())
            parser = parser.add_character(char)
        self.assertTrue(parser.can_end())

    @unittest.skipUnless(importlib.util.find_spec("lmformatenforcer"), "optional GPU runtime dependency")
    def test_tokenizer_does_not_stop_inside_vietnamese_byte_fallback(self):
        import torch
        from transformers import AutoTokenizer
        from backend.app.services.model_provider import constrained_prefix_allowed_tokens
        model = Path(__file__).resolve().parents[1] / "models/TinyLlama-1.1B-Chat-v1.0"
        if not model.is_dir(): self.skipTest("local tokenizer not present")
        tokenizer = AutoTokenizer.from_pretrained(str(model), local_files_only=True)
        source = chunk(text="Năm 1986, công cuộc đổi mới bắt đầu và mở ra những chuyển biến kinh tế quan trọng.")
        target = make_example(candidates([source])[0][0], 0, 42)["response"]
        raw = json.dumps(target, ensure_ascii=False)
        # LMFE may choose a different token segmentation around JSON delimiters.
        # This regression targets the Vietnamese byte-fallback inside the stem.
        partial = raw[:raw.index("đổi mới") + len("đổi mới")]
        generated = tokenizer.encode(partial, add_special_tokens=False)
        prefix = tokenizer.encode("prompt", add_special_tokens=False)
        callback = constrained_prefix_allowed_tokens(tokenizer, json_schema())
        for token in generated:
            allowed = callback(0, torch.tensor(prefix))
            self.assertTrue(token in allowed, f"Token rejected inside Vietnamese stem: {token}")
            self.assertNotIn(tokenizer.eos_token_id, allowed)
            prefix.append(token)
        self.assertNotIn(tokenizer.eos_token_id, callback(0, torch.tensor(prefix)))


if __name__ == "__main__": unittest.main()
