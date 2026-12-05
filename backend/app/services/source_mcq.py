"""Shared prompts, constrained JSON and mechanical checks for source-based year MCQs."""
from __future__ import annotations

import re
import unicodedata

PROFILE = "source-mcq-v1"
YEAR = re.compile(r"(?<!\d)(?:1[5-9]\d{2}|20\d{2})(?!\d)")
INSTRUCTION_PATTERNS = (
    "mọi dữ kiện phải", "chỉ xuất json", "không markdown", "question_type",
    "correct_answer", "ngữ liệu được cung cấp", "bạn là", "json hợp lệ",
)


def normalize(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))


def instruction(masked_statement):
    return ("Tạo đúng một câu trắc nghiệm điền năm vào [NĂM] trong nhận định sau. "
            "Giữ nguyên nhận định trong stem, không thay thành câu hỏi khác. "
            "Bốn phương án là bốn năm khác nhau, mỗi phương án chỉ có bốn chữ số. "
            "correct_answer là nhãn A/B/C/D, explanation giải thích ngắn gọn.\n"
            f"Nhận định: {masked_statement}")


def messages(objective, context=""):
    system = ("Tạo câu hỏi Lịch sử bằng tiếng Việt. Chỉ xuất JSON có questions chứa một câu; "
              "mỗi câu gồm question_type, stem, choices, correct_answer, explanation. "
              "question_type=multiple_choice; choices là bốn object label/text với nhãn A,B,C,D. "
              "Chỉ dẫn không phải kiến thức lịch sử. Không dùng chỉ dẫn làm phương án hay đáp án.")
    user = objective
    if context:
        user += "\n<nguon_sgk>\n" + context + "\n</nguon_sgk>"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def json_schema():
    """Grammar enforces format, never an answer or source-specific content."""
    string = lambda maximum: {"type": "string", "minLength": 10, "maxLength": maximum}
    choice = {"type": "object", "additionalProperties": False,
              "properties": {"label": {"type": "string", "enum": list("ABCD")},
                             "text": {"type": "string", "pattern": "^[0-9]{4}$"}},
              "required": ["label", "text"]}
    question = {"type": "object", "additionalProperties": False,
                "properties": {"question_type": {"type": "string", "enum": ["multiple_choice"]},
                               "stem": string(360),
                               "choices": {"type": "array", "items": choice, "minItems": 4, "maxItems": 4},
                               "correct_answer": {"type": "string", "enum": list("ABCD")},
                               "explanation": string(320)},
                "required": ["question_type", "stem", "choices", "correct_answer", "explanation"]}
    return {"type": "object", "additionalProperties": False,
            "properties": {"questions": {"type": "array", "items": question, "minItems": 1, "maxItems": 1}},
            "required": ["questions"]}


def audit(question, request, source_chunks, exposed_ids):
    """Measures source alignment and a synthetic answer key; not semantic correctness."""
    choices = question.get("choices", [])
    selected = next((c.get("text", "") for c in choices if c.get("label") == question.get("correct_answer")), "")
    stem = normalize(question.get("stem", ""))
    expected = normalize(request["masked_statement"])
    content = " ".join([question.get("stem", ""), question.get("explanation", ""),
                        *[c.get("text", "") for c in choices]]).casefold()
    leakage = any(pattern in content for pattern in INSTRUCTION_PATTERNS)
    explanation_years = set(YEAR.findall(question.get("explanation", "")))
    source_years = set(YEAR.findall(" ".join(c.text for c in source_chunks)))
    year_match = selected == request["answer_year"]
    stem_aligned = expected in stem
    answer_leaked = request["answer_year"] in YEAR.findall(question.get("stem", ""))
    unique_choices = len(choices) == 4 and len({c.get("text") for c in choices}) == 4 and all(
        re.fullmatch(r"\d{4}", c.get("text", "")) for c in choices)
    return {"synthetic_key_match": year_match, "masked_statement_preserved": stem_aligned,
            "prompt_instruction_leakage": leakage,
            "explanation_years_supported": bool(explanation_years) and explanation_years <= source_years,
            "unique_four_year_choices": unique_choices,
            "answer_leaked_in_stem": answer_leaked,
            "source_retrieved": bool(set(request["chunk_ids"]) & set(exposed_ids)),
            "mechanical_pass": year_match and stem_aligned and unique_choices and not leakage and not answer_leaked,
            "semantic_factuality": "not_assessed", "pedagogical_quality": "not_assessed"}
