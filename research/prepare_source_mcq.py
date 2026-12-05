"""Create synthetic year-cloze MCQs and page/duplicate-disjoint source splits."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
import re

from backend.app.research.retrieval import evidence_issue
from backend.app.research.store import CorpusStore, write_jsonl
from backend.app.services.question_schema import QuestionContent
from backend.app.services.source_mcq import PROFILE, YEAR, instruction, normalize

ROOT = Path(__file__).resolve().parents[1]
DATASET_VERSION = "year-cloze-clean-v2"


def sentence_issue(sentence):
    if re.search(r"(?i)hãy |em hãy|chia sẻ|nêu được|nếu được|trình bày|hoàn thành|so sánh|quan sát|hình \d|hinh \d|nguồn:|mục tiêu|bài học", sentence):
        return "instruction_or_caption"
    if re.search(r"[<>]|[-–—:]$", sentence) or not sentence.endswith((".", "!")):
        return "ocr_or_incomplete_sentence"
    return ""


def candidates(chunks):
    facts, excluded = [], []
    for chunk in chunks:
        if chunk.review_status == "rejected" or evidence_issue(chunk):
            excluded.append({"chunk_id": chunk.id, "reason": "rejected_or_insufficient_evidence"})
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", " ".join(chunk.text.split())):
            years = set(YEAR.findall(sentence))
            if (len(years) != 1 or not 55 <= len(sentence) <= 230 or len(sentence.split()) < 9
                    or sentence_issue(sentence)):
                continue
            year = next(iter(years))
            masked = re.sub(rf"\b{year}\b", "[NĂM]", sentence)
            identity = hashlib.sha256(normalize(sentence).encode()).hexdigest()[:20]
            facts.append({"fact_id": identity, "chunk_ids": [chunk.id], "source_sha256": chunk.source_sha256,
                          "book_page": chunk.book_page, "pdf_page": chunk.pdf_page,
                          "lesson_id": chunk.lesson_id, "topic_id": chunk.topic_id,
                          "statement": sentence, "masked_statement": masked, "answer_year": year,
                          "review_status": "review_required", "prompt_profile": PROFILE})
    # Keep all duplicate source IDs, so they cannot land in another split or be hidden during evaluation.
    unique = {}
    for fact in facts:
        if fact["fact_id"] in unique:
            unique[fact["fact_id"]]["chunk_ids"].extend(fact["chunk_ids"])
        else:
            unique[fact["fact_id"]] = fact
    return list(unique.values()), excluded


def source_groups(chunks, facts):
    """Union pages containing duplicate/near-duplicate text or the same derived fact."""
    pages = {c.id: (c.source_sha256, c.book_page) for c in chunks}
    parent = {page: page for page in pages.values()}
    def find(page):
        while parent[page] != page:
            parent[page] = parent[parent[page]]
            page = parent[page]
        return page
    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)
    for i, a in enumerate(chunks):
        left = set(normalize(a.text).split())
        for b in chunks[i + 1:]:
            right = set(normalize(b.text).split())
            if left and right and len(left & right) / len(left | right) >= .8:
                union(pages[a.id], pages[b.id])
    for fact in facts:
        for cid in fact["chunk_ids"][1:]:
            union(pages[fact["chunk_ids"][0]], pages[cid])
    return {cid: hashlib.sha256(str(find(page)).encode()).hexdigest()[:16] for cid, page in pages.items()}


def make_example(fact, variant, seed):
    rng = random.Random(f"{seed}:{fact['fact_id']}:{variant}")
    correct = int(fact["answer_year"])
    offsets = [v for v in range(-12, 13) if v]
    rng.shuffle(offsets)
    wrong = [str(correct + delta) for delta in offsets if 1500 <= correct + delta <= 2099][:3]
    if len(wrong) != 3:
        raise ValueError("Not enough distinct year distractors")
    choices = [fact["answer_year"], *wrong]
    rng.shuffle(choices)
    question = {"question_type": "multiple_choice",
                "stem": f"Điền năm vào [NĂM]: {fact['masked_statement']}",
                "choices": [{"label": label, "text": text} for label, text in zip("ABCD", choices)],
                "correct_answer": "ABCD"[choices.index(fact["answer_year"])],
                "explanation": f"SGK trang {fact['book_page']} ghi: {fact['statement']}"}
    QuestionContent.model_validate(question)
    return {**fact, "id": f"synthetic-{fact['fact_id']}-{variant}", "schema_version": "2.0",
            "data_policy": "synthetic_unreviewed", "instruction": instruction(fact["masked_statement"]),
            "context": f"[SGK | trang {fact['book_page']}]\n{fact['statement']}",
            "response": {"questions": [question]}}


def prepare(output, model, seed=42, train_limit=144, test_limit=20):
    if output.exists():
        raise ValueError("Output exists; use a new run folder")
    store = CorpusStore()
    chunks = store.chunks
    facts, excluded = candidates(chunks)
    group_by_chunk = source_groups(chunks, facts)
    groups = defaultdict(list)
    for fact in facts:
        fact["source_group"] = group_by_chunk[fact["chunk_ids"][0]]
        groups[fact["source_group"]].append(fact)
    strata = defaultdict(list)
    for group, items in groups.items():
        strata[min(f["lesson_id"] for f in items)].append(group)
    assignments = {}
    rng = random.Random(seed)
    for lesson in sorted(strata):
        keys = sorted(strata[lesson]); rng.shuffle(keys)
        # One validation/test source per lesson when the corpus has enough distinct pages.
        for i, key in enumerate(keys):
            assignments[key] = "test" if i == 0 and len(keys) >= 3 else (
                "validation" if i == 1 and len(keys) >= 3 else "train")
    split_facts = {name: [f for f in facts if assignments[f["source_group"]] == name]
                   for name in ("train", "validation", "test")}
    for name, rows in split_facts.items():
        random.Random(f"{seed}:{name}").shuffle(rows)
        if not rows:
            raise ValueError(f"No examples in {name}")
    train = [make_example(f, variant, seed) for variant in (0, 1) for f in split_facts["train"]][:train_limit]
    validation = [make_example(f, 0, seed) for f in split_facts["validation"]][:24]
    # Round robin by lesson keeps evaluation coverage visible and selected before model outputs.
    by_lesson = defaultdict(list)
    for fact in split_facts["test"]:
        by_lesson[fact["lesson_id"]].append(fact)
    selected = []
    while any(by_lesson.values()) and len(selected) < test_limit:
        for lesson in sorted(by_lesson):
            if by_lesson[lesson] and len(selected) < test_limit:
                selected.append(by_lesson[lesson].pop())
    test = [make_example(f, 0, seed) for f in selected]
    requests = [{"prompt_id": r["id"], "lesson_id": f"lesson_{r['lesson_id']:02d}",
                 "topic_id": r["topic_id"], "question_type": "multiple_choice", "num_questions": 1,
                 "masked_statement": r["masked_statement"], "instruction": r["instruction"],
                 "answer_year": r["answer_year"], "chunk_ids": r["chunk_ids"],
                 "source_group": r["source_group"], "book_page": r["book_page"]} for r in test]
    for request in requests:
        if request["answer_year"] in YEAR.findall(request["instruction"]):
            raise ValueError("Target year leaked into the model request")
    group_sets = {name: {r["source_group"] for r in rows} for name, rows in
                  (("train", train), ("validation", validation), ("test", test))}
    if any(group_sets[a] & group_sets[b] for a, b in (("train", "validation"), ("train", "test"), ("validation", "test"))):
        raise ValueError("Source leakage")
    output.mkdir(parents=True)
    for name, rows in (("train", train), ("validation", validation), ("test", test), ("requests", requests)):
        write_jsonl(output / f"{name}.jsonl", rows)
    write_jsonl(output / "corpus.jsonl", [c.model_dump() for c in chunks])
    config = {"profile": PROFILE, "seed": seed, "model": str(model.resolve()), "adapter": str((output / "adapter").resolve()),
              "retrieval": {"mode": "keyword", "top_k": 3, "exposed_chunks": 1},
              "decoding": {"max_new_tokens": 1024, "temperature": 0.0, "top_p": 1.0, "constrained_json": True},
              "data_policy": "synthetic_unreviewed", "conditions": ["C0", "C1", "C2", "C3"]}
    (output / "source-config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    training = json.loads((ROOT / "research/configs/experiments.json").read_text(encoding="utf-8"))
    training["shared"].update(base_model=str(model.resolve()), seed=seed)
    training["shared"]["lora"].update(gradient_accumulation_steps=4)
    (output / "training-config.json").write_text(json.dumps(training, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest = {"profile": PROFILE, "data_policy": "synthetic_unreviewed", "seed": seed,
                "dataset_version": DATASET_VERSION,
                "corpus_hash": store.fingerprint, "corpus_chunks": len(chunks), "derived_facts": len(facts),
                "train": len(train), "validation": len(validation), "test": len(test),
                "test_lessons": sorted({r["lesson_id"] for r in test}),
                "source_group_overlap": [], "teacher_labels_created": 0,
                "split_unit": "source PDF page connected by duplicate/near-duplicate text",
                "scope": "synthetic year-cloze only; source alignment does not certify historical semantics",
                "excluded_chunks": excluded,
                "chunk_source_groups": group_by_chunk,
                "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in output.glob("*") if p.is_file()}}
    (output / "data-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {k: v for k, v in manifest.items() if k not in ("chunk_source_groups", "files", "excluded_chunks")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--train-limit", type=int, default=144)
    parser.add_argument("--test-limit", type=int, default=20)
    args = parser.parse_args()
    print(json.dumps(prepare(args.output, args.model, train_limit=args.train_limit, test_limit=args.test_limit), ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
