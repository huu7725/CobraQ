"""Export source-MCQ metrics with all failed generations in the denominator."""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

from backend.app.research.schemas import SourceChunk
from backend.app.research.store import read_jsonl
from backend.app.services.question_schema import parse_model_output
from backend.app.services.source_mcq import audit
from research.run_source_mcq import file_hash, summarize


def wilson(successes, total):
    if not total:
        return [None, None]
    z = 1.959963984540054
    proportion = successes / total
    denominator = 1 + z*z/total
    center = (proportion + z*z/(2*total)) / denominator
    width = z * math.sqrt(proportion*(1-proportion)/total + z*z/(4*total*total)) / denominator
    return [max(0.0, center-width), min(1.0, center+width)]


def paired_key_comparison(rows, left, right):
    by_condition = {condition: {r["prompt_id"]: bool(r.get("synthetic_key_match"))
                    for r in rows if r["condition"] == condition} for condition in (left, right)}
    if by_condition[left].keys() != by_condition[right].keys():
        raise ValueError("Paired comparison needs exactly the same requests")
    gains = sum(not value and by_condition[right][key] for key, value in by_condition[left].items())
    losses = sum(value and not by_condition[right][key] for key, value in by_condition[left].items())
    n = gains + losses
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(gains, losses)+1)) / 2**n) if n else 1.0
    return {"left": left, "right": right, "paired_requests": len(by_condition[left]),
            "right_only_correct": gains, "left_only_correct": losses,
            "exact_mcnemar_p_two_sided": p,
            "interpretation": "exploratory, unadjusted comparisons on this synthetic test only"}


def report(folder):
    rows = read_jsonl(folder / "source-results.jsonl")
    requests = read_jsonl(folder / "requests.jsonl")
    contract = json.loads((folder / "execution-contract.json").read_text(encoding="utf-8"))
    if not all(file_hash(folder / name) == digest for name, digest in contract["inputs"].items()):
        raise ValueError("Snapshot changed after experiment")
    expected = {(condition, request["prompt_id"]) for condition in ("C0", "C1", "C2", "C3") for request in requests}
    actual = [(r["condition"], r["prompt_id"]) for r in rows]
    if set(actual) != expected or len(actual) != len(expected):
        raise ValueError("Missing, unexpected or duplicate result rows")
    chunks = {row["id"]: SourceChunk.model_validate(row) for row in read_jsonl(folder / "corpus.jsonl")}
    for row in rows:
        if row["valid_schema"]:
            question = parse_model_output(row["raw_output"], "multiple_choice").questions[0].model_dump()
            checks = audit(question, row["request"], [chunks[cid] for cid in row["request"]["chunk_ids"]],
                           [c["chunk_id"] for c in row["citations"]])
            if question != row["question"] or any(row.get(k) != value for k, value in checks.items()):
                raise ValueError("Stored question or metrics differ from raw output")
    summary = summarize(rows, len(requests))
    fields = ["condition", "runs", "schema_valid_count", "synthetic_key_match_count", "mechanical_pass_count",
              "prompt_instruction_leakage_rate", "output_truncated_rate", "latency_median_seconds", "peak_vram_mib"]
    metrics = [{key: condition if key == "condition" else values[key] for key in fields}
               for condition, values in summary["conditions"].items()]
    for metric in metrics:
        group = [r for r in rows if r["condition"] == metric["condition"]]
        metric["source_found_at_1_count"] = (sum(bool(set(r["request"]["chunk_ids"]) & {
            c["chunk_id"] for c in r.get("citations", [])}) for r in group)
            if metric["condition"] in ("C1", "C3") else None)
    fields.append("source_found_at_1_count")
    comparisons = [paired_key_comparison(rows, a, b) for a, b in (("C0", "C1"), ("C2", "C3"), ("C0", "C2"), ("C1", "C3"))]
    uncertainty = {m["condition"]: {"key_match_wilson_95": wilson(m["synthetic_key_match_count"], m["runs"])} for m in metrics}
    (folder / "exploratory-statistics.json").write_text(json.dumps({"uncertainty": uncertainty,
        "paired_comparisons": comparisons}, ensure_ascii=False, indent=2), encoding="utf-8")
    with (folder / "metrics.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader(); writer.writerows(metrics)
    per_row = ["condition", "prompt_id", "valid_json", "valid_schema", "synthetic_key_match", "masked_statement_preserved",
               "answer_leaked_in_stem", "prompt_instruction_leakage", "explanation_years_supported", "mechanical_pass",
               "source_retrieved", "output_truncated", "latency_ms", "completion_tokens", "failure_stage", "error"]
    with (folder / "per-request.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=per_row); writer.writeheader()
        writer.writerows({key: row.get(key) for key in per_row} for row in rows)
    data = json.loads((folder / "data-manifest.json").read_text(encoding="utf-8"))
    training = json.loads((folder / "adapter/training_manifest.json").read_text(encoding="utf-8"))
    candidate_rows = [{"question": r["question"], "citations": r["citations"], "prompt_id": r["prompt_id"],
                       "data_policy": "synthetic_unreviewed", "review_status": "review_required",
                       "mechanical_pass": True, "semantic_factuality": "not_assessed"}
                      for r in rows if r["condition"] == "C3" and r.get("mechanical_pass")]
    (folder / "c3-candidates.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in candidate_rows), encoding="utf-8")
    lines = ["# Thực nghiệm sinh trắc nghiệm có nguồn SGK", "",
        f"Đã chạy đủ {len(rows)} lượt, {len(requests)} yêu cầu dùng chung cho mỗi C0–C3. Dữ liệu tổng hợp, không gán nhãn giáo viên.", "",
        "| Cấu hình | Đúng schema | Đúng năm theo khóa tổng hợp | Qua kiểm tra cơ học | Trung vị (giây) |",
        "|---|---:|---:|---:|---:|"]
    if (folder / "diagnostic-note.md").is_file():
        lines[2:2] = [(folder / "diagnostic-note.md").read_text(encoding="utf-8"), ""]
    for m in metrics:
        latency = f"{m['latency_median_seconds']:.2f}" if m["latency_median_seconds"] is not None else "N/A"
        lines.append(f"| {m['condition']} | {m['schema_valid_count']}/{m['runs']} | {m['synthetic_key_match_count']}/{m['runs']} | {m['mechanical_pass_count']}/{m['runs']} | {latency} |")
    lines += ["", "C0: nền; C1: nền + RAG; C2: QLoRA; C3: QLoRA + RAG. Cả bốn dùng cùng grammar JSON, seed, giới hạn token và cơ chế kiểm tra.", "",
        "## Dữ liệu và thiết lập", "",
        f"- {data['corpus_chunks']} đoạn nguồn; {data['derived_facts']} nhận định một mốc năm tự trích xuất. {data['train']} mẫu train, {data['validation']} validation, {data['test']} test.",
        f"- Bài trong test: {', '.join(map(str, data['test_lessons']))}. Tách theo trang/nhóm nội dung trùng; không trùng nguồn giữa train/validation/test.",
        f"- Model nền TinyLlama 1.1B; {training['epochs_completed']} epoch; train {training['train_runtime_seconds']:.1f} giây; peak VRAM train {training['peak_vram_mb']:.1f} MiB.",
        "- Test là điền năm từ nhận định SGK được che mốc. Đáp án máy trích và ID nguồn giữ ngoài prompt; chỉ C1/C3 nhận trích đoạn truy xuất.",
        "- RAG dùng BM25 theo bài, lấy tối đa ba nguồn và đưa một trích đoạn tập trung vào prompt. Corpus truy xuất có cả trang test, là nguồn cần tìm trong bài toán RAG.",
        "- Không tạo nhãn teacher_approved. Không sửa JSON lỗi hoặc bỏ lượt thất bại khỏi mẫu số.", "",
        "## Cách đọc kết quả", "",
        "Đúng năm nghĩa là phương án model chọn khớp năm máy lấy từ nguồn. Qua kiểm tra cơ học còn yêu cầu giữ nhận định đã che năm, bốn năm khác nhau, không lộ năm đúng trong stem và không phát hiện mẫu sao chép chỉ dẫn.",
        "JSON/schema được ràng buộc khi sinh, nên tỷ lệ này không chứng minh tác động của LoRA/RAG. Chỉ số sao chép chỉ dẫn và hỗ trợ năm là bộ lọc quy tắc, không xác nhận đầy đủ ngữ nghĩa.",
        "Cần đọc đúng năm và giữ nhận định cùng nhau: model có thể chọn năm trùng khóa tổng hợp nhưng đặt một câu hỏi khác, hoặc chép đúng nguồn trong lời giải rồi chọn sai nhãn phương án. Bộ lọc giữ riêng các trường hợp này thay vì coi JSON hợp lệ là câu hỏi dùng được.",
        "Đây là test tổng hợp của dạng điền năm trên một tập nguồn nhỏ, chưa chứng minh chất lượng sư phạm, hiệu quả học sinh hay độ đúng toàn bộ Lịch sử 12. Không so trực tiếp điểm này với vòng cũ vì dạng bài, tập dữ liệu và cơ chế sinh khác nhau.", "",
        "Vòng clean là xác nhận kỹ thuật sau chẩn đoán và sửa decoder/bộ lọc. Một số dạng nhận định đã được quan sát ở vòng trước; không diễn giải đây là nghiên cứu xác nhận độc lập hoàn toàn chưa từng quan sát test. Các so sánh thống kê chỉ mang tính thăm dò.", "",
        "## Tệp tái lập", "",
        "- data-manifest.json, train/validation/test.jsonl: dữ liệu, nhóm nguồn và hash.",
        "- execution-contract.json: hash mã đo, model, adapter, dữ liệu, thư viện và grammar.",
        "- source-results.jsonl: raw output, lỗi, citation và telemetry từng lượt.",
        "- metrics.csv, per-request.csv: tổng hợp và kiểm tra từng yêu cầu.",
        "- exploratory-statistics.json: khoảng Wilson 95% và so sánh cặp McNemar chính xác, chưa hiệu chỉnh đa kiểm định; chỉ mang tính thăm dò trên tập tổng hợp này.",
        "- adapter/training_manifest.json: quá trình huấn luyện.", ""]
    lines += [f"Các ứng viên C3 qua kiểm tra cơ học được xuất tại c3-candidates.jsonl ({len(candidate_rows)} câu), vẫn giữ review_required và không tự nhập ngân hàng phục vụ học sinh.", ""]
    c3 = [r for r in rows if r["condition"] == "C3"]
    examples = ([r for r in c3 if r.get("mechanical_pass")][:1]
                + [r for r in c3 if r.get("valid_schema") and not r.get("mechanical_pass")][:1]
                + [r for r in c3 if not r.get("valid_schema")][:1])
    if examples:
        lines += ["## Ví dụ để đối chiếu", ""]
        for row in examples:
            lines += [f"### {row['condition']} / {row['prompt_id']}", "",
                      f"Năm máy trích từ nguồn: {row['request']['answer_year']}. Qua kiểm tra cơ học: {bool(row.get('mechanical_pass'))}.", "",
                      "```json", json.dumps(row.get("question") or {"error": row.get("error"), "raw_output": row.get("raw_output")},
                                            ensure_ascii=False, indent=2), "```", ""]
    (folder / "report.md").write_text("\n".join(lines), encoding="utf-8")
    pdf = Path(__file__).resolve().parents[1] / "research/sources/history12_kntt_2023_sample.pdf"
    source_pdf_matches = pdf.is_file() and {file_hash(pdf)} == {c.source_sha256 for c in chunks.values()}
    (folder / "report-audit.json").write_text(json.dumps({"rows_verified": len(rows), "raw_outputs_revalidated": True,
        "input_hashes_verified": True, "source_pdf_sha256_matches_corpus": source_pdf_matches,
        "files": {name: file_hash(folder / name) for name in
        ("report.md", "metrics.csv", "per-request.csv", "source-results.jsonl", "c3-candidates.jsonl")}}, indent=2), encoding="utf-8")
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(report(args.run_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
