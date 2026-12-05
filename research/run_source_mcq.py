"""Frozen C0-C3 comparison on synthetic held-out year cloze with shared JSON constraints."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import statistics
import time

from backend.app.research.retrieval import search
from backend.app.research.schemas import SourceChunk
from backend.app.research.store import read_jsonl
from backend.app.services.model_provider import LocalTransformersBackend
from backend.app.services.question_schema import parse_model_output, strict_json_loads
from backend.app.services.source_mcq import PROFILE, audit, json_schema, messages, normalize

INPUTS = ("source-config.json", "training-config.json", "data-manifest.json", "train.jsonl",
          "validation.jsonl", "test.jsonl", "requests.jsonl", "corpus.jsonl", "token-audit.json")
CODE = ("research/run_source_mcq.py", "research/prepare_source_mcq.py",
        "backend/app/services/source_mcq.py", "backend/app/services/model_provider.py",
        "backend/app/services/aqg_prompt.py", "backend/app/services/question_schema.py",
        "backend/app/research/retrieval.py", "research/train_lora.py")


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def focused_quote(text, query):
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
    terms = set(normalize(query).split())
    candidates = [s for s in sentences if len(s) <= 700]
    return max(candidates, key=lambda s: len(terms & set(normalize(s).split())), default=text[:700])


def retrieval(chunks, request, config):
    hits = search(chunks, request["masked_statement"], lesson_id=int(request["lesson_id"].split("_")[1]),
                  top_k=config["top_k"], mode=config["mode"], approved_only=False)
    by_id = {c.id: c for c in chunks}
    return [by_id[hit["chunk"]["id"]] for hit in hits]


def summarize(rows, count):
    groups = {}
    for condition in ("C0", "C1", "C2", "C3"):
        values = [r for r in rows if r["condition"] == condition]
        total = len(values)
        rate = lambda field: round(sum(bool(r.get(field)) for r in values) / total, 4) if total else None
        rates = {field + "_rate": rate(field) for field in (
            "valid_json", "valid_schema", "output_truncated", "synthetic_key_match",
            "masked_statement_preserved", "prompt_instruction_leakage", "unique_four_year_choices",
            "explanation_years_supported", "answer_leaked_in_stem", "mechanical_pass")}
        latency = [r["latency_ms"] / 1000 for r in values if "latency_ms" in r]
        groups[condition] = {"runs": total, "expected_runs": count, **rates,
            "schema_valid_count": sum(bool(r.get("valid_schema")) for r in values),
            "synthetic_key_match_count": sum(bool(r.get("synthetic_key_match")) for r in values),
            "mechanical_pass_count": sum(bool(r.get("mechanical_pass")) for r in values),
            "failure_stages": dict(Counter(r.get("failure_stage", "none") for r in values)),
            "latency_median_seconds": statistics.median(latency) if latency else None,
            "peak_vram_mib": max((r.get("peak_vram_mb", 0) for r in values), default=0),
            "source_found_at_1_count": sum(bool(r.get("source_retrieved")) for r in values) if condition in ("C1", "C3") else None}
    return {"profile": PROFILE, "complete": len(rows) == 4 * count, "completed_runs": len(rows),
            "expected_runs": 4 * count, "conditions": groups,
            "semantic_factuality": "not_assessed", "teacher_reviewed": False,
            "evaluation_scope": "synthetic held-out year cloze; JSON constraints are shared and not a learned improvement"}


def save_summary(folder, rows, count, contract_hash):
    result = {**summarize(rows, count), "contract_sha256": contract_hash}
    path = folder / "source-results.summary.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    folder = args.run_dir.resolve()
    config = json.loads((folder / "source-config.json").read_text(encoding="utf-8"))
    if config["profile"] != PROFILE or not config["decoding"]["constrained_json"]:
        raise ValueError("Wrong profile or JSON constraints disabled")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", COBRAQ_VECTOR_ENABLED="false")
    requests = read_jsonl(folder / "requests.jsonl")
    if not requests or len({r["prompt_id"] for r in requests}) != len(requests):
        raise ValueError("Missing/duplicate requests")
    chunks = [SourceChunk.model_validate(row) for row in read_jsonl(folder / "corpus.jsonl")]
    by_id = {c.id: c for c in chunks}
    # The same frozen tokenizer, model, constraints and runtime are used for all four conditions.
    contract = {"config": config, "inputs": {name: file_hash(folder / name) for name in INPUTS},
                "code": {name: file_hash(name) for name in CODE}, "grammar": json_schema(),
                "model": {p.name: file_hash(p) for p in Path(config["model"]).glob("*.safetensors")},
                "adapter": {p.name: file_hash(p) for p in Path(config["adapter"]).glob("*.safetensors")},
                "packages": {p: version(p) for p in ("torch", "transformers", "peft", "accelerate", "bitsandbytes", "lm-format-enforcer")}}
    encoded = json.dumps(contract, ensure_ascii=False, sort_keys=True).encode()
    contract_hash = hashlib.sha256(encoded).hexdigest()
    contract_path = folder / "execution-contract.json"
    output = folder / "source-results.jsonl"
    rows = []
    if output.exists():
        if not args.resume:
            raise ValueError("Results exist; use --resume")
        if json.loads(contract_path.read_text(encoding="utf-8")) != contract:
            raise ValueError("Execution contract changed; use a new run")
        content = output.read_bytes()
        if content and not content.endswith(b"\n"):
            raise ValueError("Incomplete last result; preserve it and recover explicitly")
        rows = read_jsonl(output)
        expected = [(c, r["prompt_id"]) for c in config["conditions"] for r in requests]
        if [(r["condition"], r["prompt_id"]) for r in rows] != expected[:len(rows)] or len(rows) > len(expected):
            raise ValueError("Existing rows differ from frozen request order")
    else:
        for name in CODE:
            snapshot = folder / "code-snapshot" / name
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_bytes(Path(name).read_bytes())
        contract_path.write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
    if len(rows) == 4 * len(requests):
        print("Already complete; no generation repeated")
        return
    completed = {(r["condition"], r["prompt_id"]) for r in rows}
    started = time.time()
    backend = None
    adapter_key = None
    with output.open("a" if output.exists() else "x", encoding="utf-8") as stream:
        try:
            for condition in config["conditions"]:
                adapter = config["adapter"] if condition in ("C2", "C3") else ""
                if backend is None or adapter != adapter_key:
                    if backend is not None:
                        backend.close()
                    backend = LocalTransformersBackend(config["model"], adapter, seed=config["seed"])
                    adapter_key = adapter
                for index, request in enumerate(requests, 1):
                    if (condition, request["prompt_id"]) in completed:
                        continue
                    row = {"condition": condition, "prompt_id": request["prompt_id"], "request": request,
                           "run_at": datetime.now(timezone.utc).isoformat(), "data_policy": "synthetic_unreviewed",
                           "valid_json": False, "valid_schema": False, "contract_sha256": contract_hash}
                    try:
                        retrieved = retrieval(chunks, request, config["retrieval"])
                        exposed = retrieved[:config["retrieval"]["exposed_chunks"]] if condition in ("C1", "C3") else []
                        citations = [{"chunk_id": c.id, "page": c.book_page,
                                      "quote": focused_quote(c.text, request["masked_statement"])} for c in exposed]
                        context = "\n\n".join(f"[SGK | trang {c['page']}]\n{c['quote']}" for c in citations)
                        model_messages = messages(request["instruction"], context)
                        row.update(retrieved_ids=[c.id for c in retrieved], citations=citations,
                                   prompt_sha256=hashlib.sha256(json.dumps(model_messages, ensure_ascii=False).encode()).hexdigest())
                        result = backend.generate(model_messages, json_schema=json_schema(),
                            max_new_tokens=config["decoding"]["max_new_tokens"], temperature=0.0, top_p=1.0)
                        row.update(raw_output=result.text, latency_ms=result.latency_ms,
                                   prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
                                   peak_vram_mb=result.peak_vram_mb, output_truncated=result.output_truncated)
                        row["failure_stage"] = "json_parse"
                        strict_json_loads(result.text)
                        row["valid_json"] = True
                        row["failure_stage"] = "schema_validation"
                        question = parse_model_output(result.text, "multiple_choice").questions[0].model_dump()
                        checks = audit(question, request, [by_id[cid] for cid in request["chunk_ids"]], [c.id for c in exposed])
                        row.update(valid_schema=True, question=question, **checks)
                        row.update(status="ok", failure_stage="none")
                    except Exception as exc:
                        row.update(status="error", error_type=type(exc).__name__, error=str(exc),
                                   failure_stage=row.get("failure_stage", "runtime"))
                    rows.append(row)
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n"); stream.flush()
                    save_summary(folder, rows, len(requests), contract_hash)
                    print(f"[{condition}] {index}/{len(requests)} schema={row['valid_schema']} "
                          f"key={row.get('synthetic_key_match', False)} tokens={row.get('completion_tokens', 0)} "
                          f"elapsed={time.time()-started:.1f}s", flush=True)
        finally:
            if backend is not None:
                backend.close()
    print(json.dumps(save_summary(folder, rows, len(requests), contract_hash), ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
