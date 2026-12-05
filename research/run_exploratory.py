"""Run real local C0-C3 on a frozen unreviewed snapshot; never create teacher labels."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import time

from backend.app.core.config import get_settings
from backend.app.research.schemas import SourceChunk
from backend.app.research.retrieval import evidence_issue
from backend.app.research.store import read_jsonl
from backend.app.services.auto_exam_pipeline import AutoExamPipeline, AutoExamRequest, GenerationValidationError
from backend.app.services.trust_layer import Chunk
from research.evaluate_pilot import summarize_condition


INPUT_FILES = ("config.json", "corpus.jsonl", "data_manifest.json", "requests.jsonl",
               "token-audit.json", "train.jsonl", "validation.jsonl")
def error_result_fields(error):
    fields = {"error_type": type(error).__name__, "error": str(error), "failure_stage": "runtime"}
    if isinstance(error, GenerationValidationError):
        fields.update(error.telemetry)
    return fields

def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_completed_rows(output, requests):
    content = output.read_bytes()
    if content and not content.endswith(b"\n"):
        raise ValueError("Result file has an incomplete final line; preserve it and recover before resume")
    rows = [json.loads(line) for line in content.decode("utf-8").splitlines() if line.strip()]
    expected = [(condition, record) for condition in ("C0", "C1", "C2", "C3") for record in requests]
    if len(rows) > len(expected):
        raise ValueError("Too many existing result rows")
    for row, (condition, request) in zip(rows, expected):
        if (row.get("condition") != condition or row.get("prompt_id") != request["prompt_id"]
                or row.get("request") != request or row.get("data_policy") != "unreviewed_exploratory"):
            raise ValueError("Existing results do not match the frozen C0-C3 requests and policy")
    return rows


def validate_resume_provenance(previous, current):
    for key in ("config", "selected_prompt_ids", "packages", "model_sha256", "adapter_sha256"):
        if previous.get(key) != current[key]:
            raise ValueError(f"Cannot resume after a change to {key}; use a new run folder")
    for name in INPUT_FILES:
        if previous.get("input_sha256", {}).get(name) != current["input_sha256"].get(name):
            raise ValueError(f"Cannot resume after input changed: {name}")
    for name, digest in previous.get("code_sha256", {}).items():
        # Runner bookkeeping may evolve; generation and evaluator code must remain identical.
        if Path(name).as_posix().replace("\\", "/") == "research/run_exploratory.py":
            continue
        if current["code_sha256"].get(name) != digest:
            raise ValueError(f"Cannot resume after runtime code changed: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--resume", action="store_true",
                        help="Continue an existing c0c3-N.jsonl without overwriting rows")
    args = parser.parse_args()
    folder = args.run_dir.resolve()
    config_path = folder / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    os.environ["COBRAQ_BASE_MODEL"] = config["shared"]["base_model"]
    os.environ["COBRAQ_VECTOR_ENABLED"] = "false"
    os.environ["COBRAQ_EXTERNAL_AI_ENABLED"] = "false"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    get_settings.cache_clear()
    pipeline = AutoExamPipeline(config_path)
    chunks = [SourceChunk.model_validate(row) for row in read_jsonl(folder / "corpus.jsonl")]
    pipeline.vector.upsert_chunks(config["shared"]["corpus_id"], [
        Chunk(id=c.id, text=c.text, source=c.source, page=c.book_page,
              metadata={"lesson_id": f"lesson_{c.lesson_id:02d}", "review_required": c.review_status != "teacher_approved"})
        for c in chunks if c.review_status != "rejected" and not evidence_issue(c)])
    all_requests = read_jsonl(folder / "requests.jsonl")
    if args.limit == 10:
        manifest = json.loads((Path(__file__).parent / "configs/pilot_v2.json").read_text(encoding="utf-8"))
        by_id = {row["prompt_id"]: row for row in all_requests}
        requests = [by_id[prompt_id] for prompt_id in manifest["selection"]["selected_prompt_ids"]]
    else:
        requests = all_requests[:args.limit]
    if not 1 <= args.limit <= 40 or len(requests) != args.limit:
        raise ValueError("limit must be between 1 and 40 and available in the frozen requests")
    output = folder / f"c0c3-{args.limit}.jsonl"
    if output.exists() and not args.resume:
        raise ValueError("Output exists; choose a separate run folder")
    code_files = [Path(p) for p in ("backend/app/services/aqg_prompt.py", "backend/app/services/question_schema.py",
                  "backend/app/services/model_provider.py", "backend/app/services/auto_exam_pipeline.py",
                  "research/run_exploratory.py", "research/train_lora.py", "research/evaluate_pilot.py",
                  "backend/app/services/vector_service.py", "backend/app/services/trust_layer.py")]
    provenance = {"phase": "exploratory", "data_policy": "unreviewed_exploratory", "teacher_reviewed": False,
                  "semantic_factuality": "not_assessed", "retrieval_gold_metrics": None,
                  "held_out_test": False, "requests_per_condition": len(requests),
                  "selected_prompt_ids": [r["prompt_id"] for r in requests],
                  "model": config["shared"]["base_model"], "config": config,
                  "model_sha256": {p.name: file_hash(p) for p in Path(config["shared"]["base_model"]).glob("*.safetensors")},
                  "adapter_sha256": {p.name: file_hash(p) for p in (folder / "adapter").glob("*.safetensors")},
                  "training_manifest": json.loads((folder / "adapter/training_manifest.json").read_text(encoding="utf-8")),
                  "packages": {name: version(name) for name in ("torch", "transformers", "peft", "accelerate", "bitsandbytes")},
                  "code_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in code_files},
                  "input_sha256": {name: file_hash(folder / name) for name in INPUT_FILES if (folder / name).is_file()}}
    rows = []
    previous_elapsed = 0.0
    if output.exists():
        rows = load_completed_rows(output, requests)
        previous = json.loads(output.with_suffix(".summary.json").read_text(encoding="utf-8"))
        validate_resume_provenance(previous, provenance)
        if len(rows) == 4 * len(requests):
            print(f"Already complete: {len(rows)} result rows; no generation was repeated", flush=True)
            return
        previous_elapsed = float(previous.get("elapsed_seconds", 0))
        provenance["resume_history"] = [*previous.get("resume_history", []), {
            "resumed_at": datetime.now(timezone.utc).isoformat(), "completed_before_resume": len(rows),
            "previous_results_sha256": file_hash(output),
            "previous_code_sha256": previous.get("code_sha256", {}),
        }]
    completed = {(row["condition"], row["prompt_id"]) for row in rows}
    started = time.time()
    mode = "a" if output.exists() else "x"
    with output.open(mode, encoding="utf-8") as stream:
        for condition in ("C0", "C1", "C2", "C3"):
            for index, record in enumerate(requests, 1):
                key = (condition, record["prompt_id"])
                if key in completed:
                    continue
                request = AutoExamRequest(condition_id=condition, **{key: record[key] for key in (
                    "lesson_id", "question_type", "difficulty", "bloom_level", "num_questions", "learning_objective")})
                row = {"condition": condition, "prompt_id": record["prompt_id"], "request": record,
                       "run_at": datetime.now(timezone.utc).isoformat(), "data_policy": "unreviewed_exploratory"}
                try:
                    row.update(status="ok", **pipeline.generate(request))
                except Exception as exc:
                    row.update(status="error", **error_result_fields(exc))
                rows.append(row)
                stream.write(json.dumps(row, ensure_ascii=False) + "\n"); stream.flush()
                print(f"[{condition}] {index}/{len(requests)} {row['status']} "
                      f"tokens={row.get('completion_tokens', 0)} elapsed={time.time()-started:.1f}s", flush=True)
                # Persist a summary after each generation, including malformed output and failures.
                summary = {**provenance, "completed_runs": len(rows),
                           "elapsed_seconds": previous_elapsed + time.time() - started,
                           "complete": len(rows) == 4 * len(requests),
                           "conditions": {c: summarize_condition([r for r in rows if r["condition"] == c], c)
                                          for c in ("C0", "C1", "C2", "C3")}}
                path = output.with_suffix(".summary.json")
                temporary = path.with_suffix(".tmp")
                temporary.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
                temporary.replace(path)
    for backend in pipeline._backends.values(): backend.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__": main()
