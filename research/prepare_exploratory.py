"""Snapshot unreviewed recovered data for an explicitly exploratory C0-C3 run."""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

from backend.app.research.generation import model_question
from backend.app.research.schemas import Question, digest
from backend.app.research.store import CorpusStore, write_jsonl
from backend.app.research.retrieval import evidence_issue
from backend.app.services.aqg_prompt import build_exam_instruction
from backend.app.services.auto_exam_pipeline import AutoExamPipeline
from backend.app.services.question_schema import QuestionContent

ROOT = Path(__file__).resolve().parents[1]


def prepare(output: Path, model: Path, root: Path | None = None):
    if output.exists():
        raise ValueError("Choose a new output folder; existing runs are never overwritten")
    store = CorpusStore(root)
    chunks = {c.id: c for c in store.chunks}
    accepted, excluded = [], []
    for row in store.questions(False):
        try:
            if row.get("review_status") == "rejected":
                raise ValueError("rejected")
            question = Question.model_validate(row["question"])
            if any("giáo viên cần" in text.casefold() for text in (question.correct_answer, question.explanation)):
                raise ValueError("unfinished teacher placeholder")
            content = QuestionContent.model_validate(model_question(question))
            sources = [chunks[cid] for cid in row["chunk_ids"]]
            if not sources or any(c.review_status == "rejected" or evidence_issue(c) for c in sources):
                raise ValueError("missing/rejected/insufficient source")
            difficulty = 3 if content.question_type == "short_essay" else 2
            bloom = "analyze" if difficulty == 3 else "understand"
            lesson = f"lesson_{row['lesson_id']:02d}"
            objective = f"Đánh giá nội dung trọng tâm của bài {row['lesson_id']}: {row['lesson_title']}"
            per_chunk = max(1, 700 // len(sources))
            context = "\n\n".join(f"[{c.id} | trang {c.book_page}]\n" + AutoExamPipeline._excerpt(c.text, per_chunk) for c in sources)
        except (ValueError, KeyError, TypeError) as exc:
            excluded.append({"id": row.get("id"), "reason": str(exc)})
            continue
        accepted.append({"id": row["id"], "schema_version": "2.0", "review_status": row["review_status"],
                         "instruction": build_exam_instruction(lesson_id=lesson, question_type=content.question_type,
                            difficulty=difficulty, bloom_level=bloom, learning_objective=objective),
                         "context": context, "response": {"questions": [content.model_dump()]},
                         "chunk_ids": list(row["chunk_ids"]), "lesson_id": row["lesson_id"],
                         "original_content_hash": digest(row), "data_policy": "unreviewed_exploratory"})
    groups = defaultdict(list)
    for row in accepted:
        groups[tuple(sorted(row["chunk_ids"]))].append(row)
    keys = sorted(groups)
    random.Random(42).shuffle(keys)
    validation_keys = set(keys[:max(1, round(len(keys) * .15))])
    train = [r for key in keys if key not in validation_keys for r in groups[key]]
    validation = [r for key in keys if key in validation_keys for r in groups[key]]
    if not train or not validation:
        raise ValueError("Not enough usable source groups for train/validation")
    train_ids = {cid for r in train for cid in r["chunk_ids"]}
    validation_ids = {cid for r in validation for cid in r["chunk_ids"]}
    if train_ids & validation_ids:
        raise ValueError("Source leakage between training and validation")
    config = json.loads((ROOT / "research/configs/experiments.json").read_text(encoding="utf-8"))
    config["shared"].update(base_model=str(model.resolve()), retrieval_mode="keyword", rerank_top_n=1,
                            generation_context_max_chars=700, generation_max_attempts=1)
    config["shared"]["decoding"]["max_new_tokens"] = 768
    config["shared"]["lora"].update(gradient_accumulation_steps=4)
    for condition in config["conditions"]:
        if condition["use_lora"]:
            condition["adapter_path"] = str((output / "adapter").resolve())
    output.mkdir(parents=True)
    write_jsonl(output / "train.jsonl", train)
    write_jsonl(output / "validation.jsonl", validation)
    write_jsonl(output / "corpus.jsonl", [c.model_dump() for c in chunks.values()])
    requests = ROOT / "research/datasets/eval_requests.jsonl"
    (output / "requests.jsonl").write_bytes(requests.read_bytes())
    (output / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest = {"data_policy": "unreviewed_exploratory", "seed": 42,
                "train_examples": len(train), "validation_examples": len(validation),
                "source_chunk_overlap": sorted(train_ids & validation_ids), "excluded": excluded,
                "corpus_chunks": len(chunks), "corpus_hash": store.fingerprint,
                "teacher_labels_created": 0, "held_out_test": False,
                "evaluation_scope": "40 generation requests over the same 17-lesson corpus; not an independent held-out factuality test",
                "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.glob("*")) if p.is_file()}}
    (output / "data_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.output, args.model), ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
