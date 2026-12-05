# CobraQ Research Pipeline

The current source-based synthetic MCQ workflow is documented in
[SOURCE_MCQ_PROTOCOL.md](SOURCE_MCQ_PROTOCOL.md). It creates year-cloze examples
directly from textbook passages without manual teacher labels, splits by source
page/duplicate group, and compares C0-C3 with the same constrained JSON decoder.
Use `prepare_source_mcq`, `train_lora --allow-unreviewed`, `run_source_mcq`, and
`report_source_mcq`. The original reviewed-data workflow below remains separate.

This directory contains the reproducible research workflow for the Grade 12
History Auto-Exam system. The operational demo and the C0-C3 experiments share
the same corpus and output schema.

## Frozen scope

- Textbook: `Lịch sử 12 - Kết nối tri thức với cuộc sống`.
- Content: 6 topics, 17 lessons, glossary, and transcription table.
- Corpus config: `research/configs/history12_kntt.json`.
- Ablation config: `research/configs/experiments.json`.
- Teacher rubric: `research/rubrics/teacher_rubric.json`.

The textbook PDF and derived OCR corpus are local research data and are excluded
from Git. Do not redistribute the textbook or OCR output without permission.

## 1. Build the corpus

Prerequisites:

- Tesseract 5 with local `vie` and `eng` trained data.
- Poppler `pdftoppm`.
- Python dependencies from `requirements/backend.txt`.

Run:

```powershell
python scripts/data/ingest_history12.py --output-dir data/research/history12_kntt
```

Outputs:

- `ocr/pages/`: page text for source audit.
- `ocr/tsv/`: word boxes and confidence values.
- `chunks.jsonl`: traceable RAG units.
- `manifest.json`: source SHA-256 and OCR parameters.
- `summary.json`: page/chunk coverage.
- `chroma_db/`: multilingual vector index.

Low-coverage pages are retried with PSM 6 and 11. Suspicious chunks remain
searchable but cannot receive `auto_verified` status before human review.

Create the OCR review queue:

```powershell
python research/build_ocr_review_queue.py
```

Prepare the teacher-review workbook and render the 55 source pages referenced by
the queue:

```powershell
python research/prepare_ocr_review.py
```

Open `outputs/cobraq_ocr_review/CobraQ_OCR_Review.xlsx`. Reviewers must fill in
`review_status`, `corrected_text` when needed, `reviewer_id`, `review_date`, and
`review_comment`. The risk priority is technical pre-triage only and is never
treated as teacher approval.

Check progress without changing the corpus:

```powershell
python research/apply_ocr_review.py
```

After all 61 rows have been reviewed, create a separate reviewed corpus and
immutable audit log:

```powershell
python research/apply_ocr_review.py --apply --reindex
```

The command refuses to apply when a row is pending, the source text was edited,
a correction is empty, or reviewer identity/date is missing. The raw
`chunks.jsonl` is never overwritten.
Restart the API after reindexing so all cached pipeline state uses the reviewed
collection.

## 2. Prepare AQG requests and LoRA data

Build the reproducible 600-item annotation candidate set from the reviewed
corpus:

```powershell
python research/build_aqg_candidates.py
```

Review `outputs/cobraq_aqg_review/CobraQ_AQG_600_Review.xlsx`. Source and draft
columns are integrity-checked; teacher edits belong only in the `teacher_*`
columns. Complete the nine rubric criteria, decision, factual-error flag,
reviewer ID, and review date in `DANH_GIA`.

Validate progress without writing training data:

```powershell
python research/finalize_aqg_dataset.py `
  --workbook outputs/cobraq_aqg_review/CobraQ_AQG_600_Review.xlsx
```

After the rubric gates pass, export teacher-approved train/validation/test
splits:

```powershell
python research/finalize_aqg_dataset.py `
  --workbook outputs/cobraq_aqg_review/CobraQ_AQG_600_Review.xlsx --apply
```

Splits are grouped by source chunk within each lesson so evidence used for
training cannot reappear in validation or test.

Export the same 600 approved items with the compact v2 model target:

```powershell
python research/build_compact_aqg_dataset.py --apply
```

The compact files are written to `data/research/aqg_v2/approved` with the
original 480/60/60 split. Inside `response.questions[]`, the model target keeps
only `question_type`, `stem`, `choices`, `correct_answer`, and `explanation`.
Question ID, lesson metadata, difficulty, Bloom level, citations, and experiment
condition remain outside the target under `provenance` so the server can assign
them deterministically. The exporter verifies the review-workbook hash, exact
field preservation, split counts, and source-chunk isolation before writing.

Generate a deterministic set of 40 lesson-balanced requests:

```powershell
python research/build_eval_requests.py
```

LoRA training JSONL requires `instruction`, optional `context`, and `response`.
Every response must be valid CobraQ question JSON and teacher-reviewed. Split
train/validation/test by lesson or content cluster, not random question rows.

Install GPU research dependencies and train:

```powershell
pip install -r requirements/research.txt
python research/train_lora.py --train data/research/aqg_v2/approved/train.jsonl `
  --validation data/research/aqg_v2/approved/validation.jsonl `
  --output artifacts/adapters/history12_lora_v2_1 --qlora `
  --max-length 2048 --batch-size 1 --save-steps 10 `
  --resume-from-checkpoint auto
```

AQG v2.1 uses `backend/app/services/aqg_prompt.py` as the only prompt builder
for training, held-out verification, and runtime inference. Both training and
local inference serialize the same `system`/`user` messages with the tokenizer's
native chat template. MCQ and short-essay rules are separate, and C0/C2 omit the
evidence section completely instead of inserting a fake context sentence. The
prompt contract version and chat-template hash are written to `run_config.json`
and the training manifest; v2 checkpoints cannot be resumed into v2.1.
The C2/C3 experiment config now points to the v2.1 artifact, so pilot execution
remains fail-closed until that artifact has been trained and fingerprinted.

The completed v2.1 token audit covers all 480 train and 60 validation records.
Combined total-token mean/p95/p99/max are 1,113.70 / 1,497 / 1,698 / 1,892;
no record exceeds the 2,048-token training limit and no record is truncated. The
machine-readable audit is `research/results/PROMPT_TOKEN_AUDIT_V2_1.json`.

The training script stops when CUDA is unavailable unless `--allow-cpu` is used
for a smoke test. The completed v2 QLoRA run used an RTX 3050 Ti Laptop GPU,
480/60 reviewed train/validation examples, three epochs, and 2,947.96 MiB peak
PyTorch VRAM. It finished 180 optimizer steps in 47 minutes 43 seconds; validation
loss decreased from 0.2580 to 0.2285 and no input/target pair was truncated. Its
manifest is `artifacts/adapters/history12_lora_v2/training_manifest.json`.

After training v2.1, verify one deterministic batch while loading the model only
once:

```powershell
python research/verify_adapter.py --adapter artifacts/adapters/history12_lora_v2_1 `
  --test data/research/aqg_v2/approved/test.jsonl --count 10 `
  --max-new-tokens 1280
```

The report is written to
`artifacts/adapters/history12_lora_v2_1/verification_batch_report.json`. It stores
raw/parsed output, strict runtime-schema status, latency, VRAM and truncation for
every selected held-out item, plus aggregate JSON/schema rates. Use `--index N`
for the old single-item behavior or `--indices 0,4,11` for a fixed custom batch.
These checks do not approve historical factuality or pedagogy.

## 3. Run the gated C0-C3 pilot

```powershell
python research/run_experiments.py --phase pilot --backend local
```

The 40-request design is frozen at `research/configs/eval_design_v2.json`: it
covers all 17 lessons with 14/13/13 requests at difficulty 1/2/3. Regenerate it
deterministically with `python research/build_eval_requests.py`.

The pilot manifest is frozen at `research/configs/pilot_v2.json`. It selects the
same 10 requests for every condition, covers all six topics and 10 distinct
lessons, and preserves a 7 MCQ / 3 short-essay mix. The runner writes:

- `data/research/pilot_v2_results.jsonl`: all 40 attempts;
- `data/research/pilot_v2_results.summary.json`: condition metrics;
- `data/research/pilot_v2_results.pilot_report.json`: GO/NO-GO decision and
  exact gate failures.

The report separates JSON validity from schema validity and includes automatic
time-fact support, citation validity, structural distractor checks, p50/p95
latency, throughput, input truncation and peak VRAM. Raw output and telemetry are
retained even when JSON/schema validation fails, so runtime metrics do not select
only successful questions. The execution contract hashes the prompt builder,
pipeline, model backend, strict schema, retrieval/trust code, evaluator, runner,
configs, request set, and adapter runtime files. Any change invalidates an older
GO report and requires a new pilot. These automatic checks do not replace factual
and pedagogical review by teachers.

Only after the pilot decision is `go`, run the registered 40 requests per
condition:

```powershell
python research/run_experiments.py --phase full --backend local `
  --pilot-report data/research/pilot_v2_results.pilot_report.json
```

The full runner is blocked when the pilot is `no_go` or when the request set,
pilot manifest, experiment configuration, adapter configuration/model, or
training manifest has changed since the pilot. Re-run the pilot after any such
change. Use `--phase custom --limit N` only for non-registered debugging runs;
custom mode cannot launch the 40x4 experiment.

- C0: base SLM.
- C1: base SLM + RAG.
- C2: LoRA SLM.
- C3: LoRA SLM + RAG.

The runner writes one JSONL record per request/condition. A failed JSON or schema
generation is an experimental result and remains in the denominator.

The frozen v2 pilot run on 18 August 2026 produced a `no_go` decision. C0 and C1
both had 0/10 schema-valid generations, C2 had 8/10, and C3 had 0/10. C2 also
contained one automatically detected unsupported time fact; its observed p95
latency was 199,546 ms. Most C3 failures were duplicate-choice or other schema
violations. Therefore the registered 40x4 run remains blocked. The unchanged raw
attempts, summary, and exact gate failures are retained in the three pilot output
files above; a remediated pipeline must be registered and pass a new pilot before
the full experiment is allowed.

## 4. Teacher and student evaluation

Teachers use `research/rubrics/teacher_scoring_template.csv` in a blinded review.
After unblinding, compute weighted scores with:

```powershell
python research/score_teacher_rubric.py path/to/teacher_scores.csv
```

Student response CSV uses long format: `student_id,item_id,is_correct`.

```powershell
python research/analyze_student_items.py path/to/student_responses.csv
```

The report includes item difficulty, point-biserial discrimination, Cronbach's
alpha, and a warning when the student sample is below 100.

## 6. Independent teacher and retrieval review queues

Build the 60-question independent review queue from the approved train and
validation records, excluding the held-out test split:

```powershell
python research/build_review_queues.py
```

The CSV and Excel workbook are written to
`outputs/cobraq_teacher_review_60/CobraQ_Independent_Review_60.xlsx`. The queue
covers all 17 lessons with 42 multiple-choice and 18 short-essay items. Teacher
ratings and decisions are intentionally blank. The `issue_flags` column marks
repeated stems and the known essay answer placeholder for independent review.

The same command creates the 51-row retrieval queue at
`research/datasets/retrieval_gold.csv`. Review it in
`outputs/retrieval_gold_review/Retrieval_Gold_Teacher_Review.xlsx`; fill
`relevant_chunk_ids`, `reviewer_id`, `review_status=teacher_approved`, and
`comment` only after reading the SGK evidence. Run `evaluate_retrieval.py` only
after all rows have teacher-approved relevance labels.

Capture the exact runtime before training/evaluation:

```powershell
python research/capture_environment.py
```

## 5. API

- `GET /api/research/config`
- `GET /api/research/corpus/stats`
- `POST /api/research/search`
- `POST /api/research/generate`

Set these environment variables for local SLM deployment:

- `COBRAQ_MODEL_BACKEND=local`
- `COBRAQ_BASE_MODEL=TinyLlama/TinyLlama-1.1B-Chat-v1.0`
- `COBRAQ_ADAPTER_PATH=artifacts/adapters/history12_lora_v2_1`
- `COBRAQ_CORPUS_DIR=data/research/history12_kntt`

The API backend is retained only as a development/reference baseline. Research
claims about SLM cost and latency must use the local backend.

## 6. Quality gates

- RAG questions require valid chunk citations and exact source quotes.
- Near-duplicate multiple-choice options are rejected before Trust Layer review.
- Dates/years in the stem, correct answer, and explanation must exist in evidence.
- Evidence with pending OCR review forces `needs_teacher_review`.
- Every student-facing question must have status `teacher_approved`.
- BLEU/ROUGE/BERTScore are secondary; factuality and blinded teacher scores are
  primary outcomes.
