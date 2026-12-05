"""Local-only C0-C3 generation. No mock output or implicit model download."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
from importlib.metadata import version, PackageNotFoundError
from threading import Lock
import time

from .schemas import ExamRequest, Question, digest
from ..services.aqg_prompt import PROMPT_CONTRACT_VERSION, build_exam_messages
from ..services.question_schema import strict_json_loads, parse_model_output
from .store import CorpusStore
from .retrieval import search
from .trust import check_question, citation_for

PROMPT_VERSION = PROMPT_CONTRACT_VERSION
_generation_lock = Lock()
_model_key = None


def messages(request: ExamRequest, chunks: list) -> list[dict]:
    question_type = "short_essay" if request.question_type == "short_answer" else request.question_type
    context = "\n\n".join(f"[{c.id} | trang {c.book_page}]\n{c.text}" for c in chunks)
    return build_exam_messages(
        lesson_id=f"lesson_{request.lesson_id:02d}", question_type=question_type,
        difficulty=request.difficulty, bloom_level={1:"remember", 2:"understand", 3:"analyze"}[request.difficulty],
        learning_objective=request.query, context=context,
    )


def model_question(question):
    """Convert the legacy review/storage schema at the boundary; model I/O is always v2.1."""
    return {"question_type": "short_essay" if question.question_type == "short_answer" else question.question_type,
            "stem": question.stem, "choices": [{"label": k, "text": v} for k,v in question.choices.items()],
            "correct_answer": question.correct_answer, "explanation": question.explanation}


def stored_question(question):
    return Question(question_type="short_answer" if question.question_type == "short_essay" else question.question_type,
                    stem=question.stem, choices={c.label:c.text for c in question.choices},
                    correct_answer=question.correct_answer, explanation=question.explanation)


def model_paths(store: CorpusStore):
    model = Path(os.environ.get("COBRAQ_MODEL_DIR", store.root.parent / "models/TinyLlama-1.1B-Chat-v1.0"))
    adapter = Path(os.environ.get("COBRAQ_ADAPTER_DIR", store.root.parent / "artifacts/adapters/history12_lora_v2_1"))
    return model, adapter


def execution_contract(store: CorpusStore, requests: list[dict]) -> dict:
    model, adapter = model_paths(store)
    def files_hash(folder):
        return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(folder.rglob("*")) if p.is_file()}
    folder = Path(__file__).parent
    code = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob("*.py"))}
    project = folder.parents[2]
    for relative in ("research/verify_adapter_recovered.py", "research/evaluate_retrieval_recovered.py", "research/evaluate_quality.py",
                     "evaluation/metrics/retrieval.py", "evaluation/metrics/research_quality.py",
                     "backend/app/services/aqg_prompt.py", "backend/app/services/question_schema.py",
                     "backend/app/services/model_provider.py"):
        code[relative] = hashlib.sha256((project / relative).read_bytes()).hexdigest()
    packages = {}
    for package in ("torch", "transformers", "peft", "accelerate", "bitsandbytes", "pydantic", "sentence-transformers"):
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = None
    contract = {"prompt_version": PROMPT_VERSION, "code": code, "corpus": store.fingerprint,
                "requests": requests, "model": files_hash(model), "adapter": files_hash(adapter), "packages": packages,
                "four_bit": os.environ.get("COBRAQ_LOAD_IN_4BIT", "1"),
                "max_context": os.environ.get("COBRAQ_CONTEXT_TOKENS", "2048")}
    return {"hash": digest(contract), "contract": contract}


@lru_cache(maxsize=1)
def load_model(model_dir: str, adapter_dir: str | None, four_bit: bool):
    if not (Path(model_dir) / "config.json").exists():
        raise RuntimeError("Chưa có model cục bộ. Cấu hình COBRAQ_MODEL_DIR; không thể kiểm chứng adapter khi thiếu model.")
    if adapter_dir and not (Path(adapter_dir) / "adapter_config.json").exists():
        raise RuntimeError("Chưa có adapter v2.1 cục bộ. Cấu hình COBRAQ_ADAPTER_DIR.")
    from ..services.model_provider import LocalTransformersBackend
    backend = LocalTransformersBackend(model_dir, adapter_dir or "", load_in_4bit=four_bit)
    backend._load()
    return backend


def generate(request: ExamRequest, store: CorpusStore, *, backend=None, allow_unreviewed: bool = False) -> dict:
    """backend injection supports offline tests; production always uses the local model."""
    use_rag = request.configuration in {"C1", "C3"}
    chunks = []
    if use_rag:
        hits = search(store.chunks, request.query, lesson_id=request.lesson_id,
                      mode=os.environ.get("COBRAQ_RETRIEVAL_MODE", "keyword"), top_k=5, approved_only=not allow_unreviewed)
        if not hits:
            raise RuntimeError("Chưa có nguồn đã duyệt đủ làm bằng chứng cho bài này.")
        by_id = {c.id: c for c in store.chunks}
        chunks = [by_id[h["chunk"]["id"]] for h in hits]
    with _generation_lock:
        if backend:
            result, used = backend(request, chunks)
        else:
            result, used = infer(request, chunks, store)
    output = {"request": request.model_dump(), "prompt_version": PROMPT_VERSION, **result,
              "citations": [citation_for(c).model_dump() for c in used], "valid_json": False,
              "valid_schema": False, "question": None, "status": "needs_teacher_review", "data_policy": "unreviewed_exploratory" if allow_unreviewed else "reviewed_only"}
    try:
        strict_json_loads(result["raw_output"])
        output["valid_json"] = True
        expected_type = "short_essay" if request.question_type == "short_answer" else request.question_type
        envelope = parse_model_output(result["raw_output"], expected_type)
        question = stored_question(envelope.questions[0])
        output.update(valid_schema=True, question=question.model_dump(),
                      trust=check_question(question, [citation_for(c) for c in used], used))
    except (ValueError, TypeError) as exc:
        output["validation_error"] = str(exc)
    return output


def infer(request: ExamRequest, chunks: list, store: CorpusStore) -> tuple[dict, list]:
    global _model_key
    model_dir, adapter = model_paths(store)
    key = (str(model_dir), str(adapter) if request.configuration in {"C2", "C3"} else None,
           os.environ.get("COBRAQ_LOAD_IN_4BIT", "1") == "1")
    if _model_key is not None and key != _model_key:
        import gc
        load_model.cache_clear()
        gc.collect()
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    backend = load_model(*key)
    _model_key = key
    backend.seed = request.seed
    used = list(chunks)
    # Remove complete lowest-ranked sources if necessary; never cut the instructions.
    while True:
        try:
            result = backend.generate(messages(request, used), max_new_tokens=request.max_new_tokens,
                                      temperature=0.0, top_p=1.0)
            break
        except RuntimeError as exc:
            if "no silent truncation" not in str(exc) or not used:
                raise
            used.pop()
            if chunks and not used:
                raise RuntimeError("Không đủ context để chứa nguyên một nguồn SGK.") from exc
    return {"raw_output": result.text, "latency_seconds": result.latency_ms / 1000,
            "input_tokens": result.prompt_tokens, "output_tokens": result.completion_tokens,
            "context_truncated": result.input_truncated, "output_truncated": result.output_truncated,
            "omitted_context_chunks": len(chunks) - len(used), "peak_vram_mib": result.peak_vram_mb}, used
