"""Merge the OCR'd questions with the answer file into a JSON database.

Inputs
    questions.txt               OCR output of the question PDF (ocr_questions.py)
    AWS SAA-03 Solution.txt     hand-written answers and explanations
    the question PDF            its embedded text layer, merged word by word
                                with the OCR (see merge_field)

How the two question sources are combined
    The PDF text layer has every printed word, correctly spelled, but none of
    the text inside images (IAM policy JSON in a few questions). The OCR has
    the image text, but misreads some words ("lot" for IoT) and loses words
    under the "Iamrushabhshahh" watermark. So the text layer wins wherever
    both cover the same words, OCR-only lines are kept as image text, and
    OCR's blank lines decide paragraph breaks.

How answers are found
    The answer file is hand-written and inconsistent: "12]", "12.",
    "IMP>>>>12." headers with typos, answers as "D. <text>", "ans- <text>",
    "Answer: B) <paraphrase>", or "D and E" after restating every option.
    Each entry is located by matching its text to the question's stem, and
    the printed letter decides the answer unless the text is a near-verbatim
    copy of a different option. Anything uncertain lands in "warnings".

Output
    questions.json              a list of question records (schema below)

    {
      "id": 1,
      "topic": 1,
      "question": "A company collects data ...",
      "options": [{"key": "A", "text": "..."}, ...],
      "choose": 1,                    # how many answers to pick
      "answer": ["A"],                # [] when the answer file has none
      "explanation": "..." | null,
      "important": false,             # marked "IMP>>>" in the answer file
      "disputed": false,              # answer file says it is disputed
      "warnings": ["..."],            # parse issues worth a human look
      "edited": false                 # saved from the quiz editor (quiz_server.py)
    }

Records marked "edited" are kept as they are when this script is re-run, so
corrections made in the quiz editor survive a rebuild.

Usage:
    uv run build_db.py
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import pypdfium2 as pdfium

ROOT = Path(__file__).parent
DEFAULT_QUESTIONS = ROOT / "questions.txt"
DEFAULT_ANSWERS = ROOT / "AWS SAA-03 Solution.txt"
DEFAULT_PDF = ROOT / "AWS Certified Solutions Architect Associate SAA-C03.pdf"
DEFAULT_OUT = ROOT / "questions.json"

QUESTION_HEADER = re.compile(r"^Question #(\d+)\s+Topic (\d+)\s*$")
OPTION_LINE = re.compile(r"^([A-H])\.\s*(.*)$")
CHOOSE = re.compile(r"\(Choose (two|three|four)\.?\)", re.IGNORECASE)
CHOOSE_N = {"two": 2, "three": 3, "four": 4}
# OCR renderings of the "Iamrushabhshahh" watermark, whole or in fragments.
WATERMARK = re.compile(
    r"\S*(?:rushab|ushab|shabh|habhs|bhsh|shahh|shann|shahn|amrus|amfus|rushah|mrush)\S*", re.IGNORECASE
)
# Answer-file header: "12] ...", "12. ...", "IMP>>>>>12. ..."
ANSWER_HEADER = re.compile(r"^\s*(IMP\W*)?(\d{1,3})\s*[\].]\s*(.*)$")
ANSWER_PREFIX = re.compile(r"^\s*(?:ans(?:wer)?s?|correct answer)\s*[-:.)]*\s*", re.IGNORECASE)
LETTER_PREFIX = re.compile(r"^\s*(?:option\s+)?\(?([A-H])\s*[.):]\s*", re.IGNORECASE)
LETTERS_ONLY = re.compile(r"^([A-H])(?:\s*(?:,|and|&)\s*([A-H]))?(?:\s*(?:,|and|&)\s*([A-H]))?\.?$")
SEPARATOR = re.compile(r"^\s*-{3,}\s*$")


@dataclass
class Question:
    id: int
    topic: int
    stem_lines: list[str]
    options: list[list[str]]  # [[key, text], ...] with text possibly multi-line
    warnings: list[str] = field(default_factory=list)


def norm(text: str) -> str:
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return text.strip()


def similarity(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    if matcher.real_quick_ratio() < 0.5 or matcher.quick_ratio() < 0.5:
        return 0.0
    return matcher.ratio()


def is_wrapped(line: str, nxt: str) -> bool:
    """Did the PDF wrap this line, rather than the text breaking here on purpose?

    Full-width lines (~130-155 chars) ran into the margin. A shorter line that
    stops mid-sentence and continues in lowercase was wrapped too. Anything
    else (sentence ends, list items, short JSON lines from images) is a real
    break.
    """
    if 130 <= len(line) <= 155:
        return True
    return len(line) >= 80 and not line.endswith((".", "?", "!", ":", ")")) and nxt[:1].islower()


def unwrap(lines: list[str]) -> str:
    """Join PDF-wrapped lines back into paragraphs; keep deliberate short lines."""
    out = ""
    prev = ""
    for line in lines:
        line = line.strip()
        if not line:
            prev = ""  # blank line (OCR paragraph gap): always break
            continue
        if not out:
            out = line
        elif prev and out.endswith("-") and not out.endswith(" -"):
            out += line  # "Cross-" + "Region" -> "Cross-Region"
        elif prev and is_wrapped(prev, line):
            out += " " + line
        else:
            out += "\n" + line
        prev = line
    return out


def split_questions(text: str) -> dict[int, Question]:
    """Parse question blocks ('Question #N  Topic T' ... options) from page text."""
    questions: dict[int, Question] = {}
    current: Question | None = None
    text = re.sub(r"\n\s*\n===== Page \d+ =====\n", "\n", text)  # page breaks are not paragraph breaks
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("===== Page") or re.match(r"^Topic \d+\s*-?\s*Exam [A-Z]$", line):
            continue
        header = QUESTION_HEADER.match(line)
        if header:
            current = Question(int(header.group(1)), int(header.group(2)), [], [])
            questions[current.id] = current
            continue
        if current is None:
            continue
        option = OPTION_LINE.match(line)
        if option:
            current.options.append([option.group(1), option.group(2)])
        elif current.options:
            current.options[-1][1] += "\n" + line
        else:
            current.stem_lines.append(line)
    for q in questions.values():
        relabel_options(q)
    return questions


def relabel_options(q: Question) -> None:
    """The source sometimes repeats a letter (Q125 has two 'D.'); number them A, B, C... in order."""
    for i, opt in enumerate(q.options):
        expected = chr(ord("A") + i)
        if opt[0] != expected:
            q.warnings.append(f"option printed as {opt[0]} relabelled {expected}")
            opt[0] = expected


def text_layer(pdf_path: Path) -> str:
    pdf = pdfium.PdfDocument(str(pdf_path))
    pages = []
    for page in pdf:
        text = page.get_textpage().get_text_bounded()
        # pdfium marks a hyphen at a line break with \x02.
        text = text.replace("\r\n", "\n").replace("\x02", "-")
        pages.append(text)
    return "\n".join(pages)


def is_watermark(token: str) -> bool:
    return bool(WATERMARK.fullmatch(token))


def tokens(text: str) -> list[tuple[str, bool]]:
    """Split into (word, starts_new_line) pairs."""
    out = []
    for line in text.split("\n"):
        for i, word in enumerate(line.split()):
            out.append((word, i == 0 and bool(out)))
    return out


def detokenize(toks: list[tuple[str, bool]]) -> str:
    text = ""
    for word, newline in toks:
        text += ("\n" if newline else " ") + word if text else word
    return text


def clean_image_line(line: str) -> str:
    """Undo common OCR misreads in policy JSON shown as images."""
    if re.match(r'^\s*[({)}\[\]"]', line) or '":' in line:
        line = line.replace("(", "{").replace(")", "}")
        # Spaces OCR inserts around colons inside quoted strings: "aws: SourceIp", "ds : Delete*"
        line = re.sub(r'"[^"]*"', lambda m: re.sub(r"\s*:\s*", ":", m.group(0)), line)
        line = re.sub(r":{4,}", ":::", line)
    return line


def merge_field(ocr_text: str, layer_text: str) -> tuple[str, bool, bool]:
    """Word-level merge of OCR and PDF text layer.

    The text layer is the PDF's own text, so it wins wherever both sources
    cover the same words (fixes OCR misreads and words lost under the
    watermark). Words only the OCR saw come from images embedded in the page
    (IAM policies) and are kept when they form whole lines; shorter OCR-only
    scraps are watermark residue or misreads and are dropped.

    Returns (text, corrected_from_layer, has_image_text).
    """
    a, b = tokens(ocr_text), tokens(layer_text)
    key = lambda w: norm(w) or w  # noqa: E731
    out: list[tuple[str, bool]] = []
    corrected = image_text = False
    after_image = False
    matcher = SequenceMatcher(None, [key(w) for w, _ in a], [key(w) for w, _ in b], autojunk=False)

    def add_layer(toks: list[tuple[str, bool]]) -> None:
        nonlocal after_image
        if toks and after_image:
            toks = [(toks[0][0], True)] + toks[1:]  # resume on a new line after an image block
        after_image = False
        out.extend(toks)

    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        ocr_seg = [t for t in a[i1:i2] if not is_watermark(t[0])]
        image_seg = len(ocr_seg) >= 3 and any(nl for _, nl in ocr_seg)
        if op == "equal":
            # Same words: keep the text layer's spelling, the OCR's line breaks
            # (OCR saw paragraph gaps the text layer does not record).
            add_layer([(w, nl) for (w, _), (_, nl) in zip(b[j1:j2], a[i1:i2])])
        elif op == "delete" or (op == "replace" and image_seg and len(ocr_seg) > 2 * (j2 - j1) + 5):
            if op == "replace":
                add_layer(b[j1:j2])
            if image_seg:
                lines = detokenize(ocr_seg).split("\n")
                img = tokens("\n".join(clean_image_line(ln) for ln in lines))
                if img and out:
                    img[0] = (img[0][0], True)  # image block starts on its own line
                out.extend(img)
                image_text = after_image = True
            elif op == "delete" and ocr_seg:
                corrected = True  # dropped OCR noise
        else:  # replace / insert: trust the text layer
            add_layer(b[j1:j2])
            corrected = True
    return detokenize(out), corrected, image_text


def merge_sources(ocr: dict[int, Question], layer: dict[int, Question]) -> dict[str, int]:
    """Merge each question's OCR fields with the text layer, in place."""
    stats = {"fields_corrected_from_text_layer": 0, "questions_with_image_text": 0}
    for qid, q in ocr.items():
        ref = layer.get(qid)
        if ref is None or len(ref.options) != len(q.options):
            q.stem_lines = [unwrap([WATERMARK.sub("", ln) for ln in q.stem_lines])]
            for opt in q.options:
                opt[1] = unwrap([WATERMARK.sub("", ln) for ln in opt[1].split("\n")])
            q.warnings.append("no matching text-layer question; OCR text used as is")
            continue
        fields = [(unwrap(q.stem_lines), unwrap(ref.stem_lines))]
        fields += [(unwrap(t.split("\n")), unwrap(r.split("\n"))) for (_, t), (_, r) in zip(q.options, ref.options)]
        merged = []
        image = False
        for ocr_text, layer_text in fields:
            text, corrected, has_image = merge_field(ocr_text, layer_text)
            stats["fields_corrected_from_text_layer"] += corrected
            image |= has_image
            merged.append(text)
        q.stem_lines = [merged[0]]  # already unwrapped; keep as one entry
        for opt, text in zip(q.options, merged[1:]):
            opt[1] = text
        if image:
            stats["questions_with_image_text"] += 1
            q.warnings.append("contains text OCR'd from an image in the PDF; check formatting")
        if not any(r.strip() for _, r in ref.options):
            q.warnings.append("options are images in the PDF; OCR text may be split across options wrongly")
    return stats


# ---------------------------------------------------------------- answers


def locate_answer_blocks(lines: list[str], questions: dict[int, Question]) -> dict[int, tuple[int, int, bool]]:
    """Map question id -> (start line, end line, important) in the answer file.

    Numbers in the answer file are unreliable (typos, numbered lists inside
    explanations), so a header only counts when the text after it matches the
    question's own stem or one of its options ("96.C. Users can ...").
    """
    stems = {qid: q.stem_lines[0][:160] for qid, q in questions.items()}
    candidates = []
    for i, line in enumerate(lines):
        m = ANSWER_HEADER.match(line)
        if m:
            candidates.append((i, int(m.group(2)), bool(m.group(1)), m.group(3).strip()[:160]))

    def fits(num: int, text: str) -> bool:
        if similarity(text, stems[num]) >= 0.5:
            return True
        printed = LETTER_PREFIX.match(text)
        return bool(printed) and match_option(text[printed.end():], questions[num])[1] >= 0.6

    starts: dict[int, tuple[int, bool]] = {}
    leftovers = []
    for i, num, imp, text in candidates:
        if text and num in stems and num not in starts and fits(num, text):
            starts[num] = (i, imp)
        else:
            leftovers.append((i, num, imp, text))

    # Header numbers that are typos (e.g. "215]" for Q315): match on stem alone.
    for i, num, imp, text in leftovers:
        if not text:
            continue
        missing = [qid for qid in stems if qid not in starts]
        best = max(missing, key=lambda qid: similarity(text, stems[qid]), default=None)
        if best is not None and similarity(text, stems[best]) >= 0.85:
            starts[best] = (i, imp)

    # Remaining headers whose text matched nothing ("207]", "273] 273Topic 1",
    # a stem quoted from its second sentence): accept by number when they sit
    # between the neighbouring questions' entries.
    for i, num, imp, text in leftovers:
        if num not in stems or num in starts:
            continue
        before = [pos for qid, (pos, _) in starts.items() if qid < num]
        after = [pos for qid, (pos, _) in starts.items() if qid > num]
        if (not before or max(before) < i) and (not after or i < min(after)):
            starts[num] = (i, imp)

    ordered = sorted((pos, qid, imp) for qid, (pos, imp) in starts.items())
    blocks = {}
    for k, (pos, qid, imp) in enumerate(ordered):
        end = ordered[k + 1][0] if k + 1 < len(ordered) else len(lines)
        blocks[qid] = (pos, end, imp)
    return blocks


def match_option(text: str, q: Question) -> tuple[str | None, float]:
    best_key, best = None, 0.0
    for key, opt in q.options:
        score = similarity(text, opt)
        if score > best:
            best_key, best = key, score
    return best_key, best


@dataclass
class AnswerLine:
    start: int  # first and last block line it covers
    end: int
    keys: list[str]
    note: str | None = None


def read_answer_line(block: list[str], idx: int, q: Question) -> AnswerLine | None:
    """Decide whether block[idx] states an answer, and which option(s)."""
    line = block[idx].strip()
    keys = [k for k, _ in q.options]
    prefixed = ANSWER_PREFIX.match(line)
    body = line[prefixed.end():] if prefixed else line

    # "Answers: C) Create a public ALB + E) Associate a WAF web ACL"
    if prefixed:
        inline = [k for k in re.findall(r"(?:^|[\s+,&])([A-H])\)", body) if k in keys]
        if len(inline) > 1:
            return AnswerLine(idx, idx, list(dict.fromkeys(inline)))
        letters = LETTERS_ONLY.match(body.strip())
        if letters:  # "Ans- C" / "Answer: B, D"
            found = [g for g in letters.groups() if g and g in keys]
            if found:
                return AnswerLine(idx, idx, found)

    printed = LETTER_PREFIX.match(body)
    letter = printed.group(1).upper() if printed else None
    text = body[printed.end():] if printed else body
    if not text.strip() and not letter:
        return None

    # The answer may wrap onto following lines: extend while it gets closer to an option.
    end = idx
    key, score = match_option(text, q)
    while end + 1 < len(block):
        nxt = block[end + 1].strip()
        if not nxt or LETTER_PREFIX.match(nxt) or ANSWER_PREFIX.match(nxt) or SEPARATOR.match(nxt):
            break
        k2, s2 = match_option(text + " " + nxt, q)
        if s2 <= score:
            break
        text, key, score, end = text + " " + nxt, k2, s2, end + 1

    if letter in keys:
        # Options differ by a few words, so the printed letter wins unless the
        # text is a near-verbatim copy of another option (options reordered in
        # the answer file's source). Community fixes reword options, so a
        # moderate match to another option is not enough to override.
        options = dict(q.options)
        own = similarity(text, options[letter])
        last = end if max(score, own) >= 0.5 else idx
        if key != letter and score >= 0.97 and own < 0.9:
            return AnswerLine(idx, last, [key], f"answer file labels it {letter}, text matches option {key}")
        note = None
        if key != letter and score >= 0.6 and score - own >= 0.05:
            note = f"answer file labels it {letter}, but its text is closer to option {key}"
        return AnswerLine(idx, last, [letter], note)
    if score >= 0.85:
        return AnswerLine(idx, end, [key])
    if prefixed and key and score >= 0.6:
        return AnswerLine(idx, end, [key])  # "ans- <option text>" without a letter
    return None


def parse_answer_block(block: list[str], q: Question, choose: int) -> tuple[list[str], str | None, list[str]]:
    """Return (answer letters, explanation, warnings) for one answer-file block."""
    # Collect the first run of answer lines (blank lines allowed in between).
    run: list[AnswerLine] = []
    idx = 0
    while idx < len(block):
        line = block[idx].strip()
        if not line or SEPARATOR.match(line):
            idx += 1
            continue
        ans = read_answer_line(block, idx, q)
        if ans:
            run.append(ans)
            idx = ans.end + 1
            continue
        if run:
            break  # explanation starts
        idx += 1

    warnings = [a.note for a in run if a.note]
    listed = [k for a in run for k in a.keys]
    all_keys = [k for k, _ in q.options]
    if len(run) > choose and listed[: len(all_keys)] == all_keys:
        # Every option is restated. The pick may follow ("D and E") or be
        # annotated on the options ("... -- Correct"); otherwise there is none.
        after = block[run[-1].end + 1 :]
        for line in after:
            body = ANSWER_PREFIX.sub("", line.strip())
            letters = LETTERS_ONLY.match(body)
            if letters:
                picked = [g for g in letters.groups() if g and g in all_keys]
                if picked:
                    return picked, explanation_from(after[after.index(line) + 1 :]), []
        picked = [
            a.keys[0]
            for a in run
            if re.search(r"\bcorrect\b", block[a.start], re.IGNORECASE)
            and not re.search(r"\b(?:in|not)\s*correct\b", block[a.start], re.IGNORECASE)
        ]
        if picked:
            return picked, explanation_from(after), []
        return [], None, ["answer file lists every option without picking one"]

    answers: list[str] = []
    used_lines: set[int] = set()
    for a in run:
        if len(answers) >= choose:
            break
        answers.extend(k for k in a.keys if k not in answers)
        used_lines.update(range(a.start, a.end + 1))
    if len(answers) > choose:
        warnings.append(f"answer file gives {len(answers)} answers for a choose-{choose} question")

    # Multi-answer entries sometimes put an explanation under each answer.
    if run and len(answers) < choose:
        idx = max(used_lines) + 1
        while idx < len(block) and len(answers) < choose:
            line = block[idx].strip()
            printed = LETTER_PREFIX.match(line)
            if printed:
                ans = read_answer_line(block, idx, q)
                own = dict(q.options).get(printed.group(1).upper(), "")
                text = line[printed.end():].rstrip(":")
                fits = similarity(text, own) >= 0.5 or (norm(text) and norm(text) in norm(own))
                if ans and ans.keys[0] not in answers and fits:
                    answers.append(ans.keys[0])
                    used_lines.update(range(ans.start, ans.end + 1))
                    idx = ans.end + 1
                    continue
            idx += 1

    explanation = None
    if used_lines:
        rest = [ln for i, ln in enumerate(block) if i > min(used_lines) and i not in used_lines]
        explanation = explanation_from(rest)
    return answers, explanation, warnings


def explanation_from(lines: list[str]) -> str | None:
    text = "\n".join(ln.strip() for ln in lines if not SEPARATOR.match(ln)).strip()
    text = re.sub(r"^Explanation\s*:\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text or None


def build(questions_path: Path, answers_path: Path, pdf_path: Path) -> tuple[list[dict], dict]:
    ocr = split_questions(questions_path.read_text(encoding="utf-8"))
    layer = split_questions(text_layer(pdf_path))
    merge_stats = merge_sources(ocr, layer)

    lines = answers_path.read_text(encoding="utf-8").splitlines()
    blocks = locate_answer_blocks(lines, ocr)

    records = []
    for qid in sorted(ocr):
        q = ocr[qid]
        stem = q.stem_lines[0]
        m = CHOOSE.search(stem)
        choose = CHOOSE_N[m.group(1).lower()] if m else 1
        warnings = list(q.warnings)

        answers: list[str] = []
        explanation = None
        important = disputed = False
        if qid in blocks:
            start, end, important = blocks[qid]
            block = lines[start:end]
            block[0] = ANSWER_HEADER.match(block[0]).group(3)
            answers, explanation, extra = parse_answer_block(block, q, choose)
            warnings += extra
            disputed = bool(re.search(r"\bdisputed\b", "\n".join(block), re.IGNORECASE))
            if not answers and not extra:
                warnings.append("answer file entry has no answer")
        else:
            warnings.append("no entry in answer file")
        if answers and len(answers) < choose:
            warnings.append(f"only {len(answers)} of {choose} answers found")

        records.append(
            {
                "id": qid,
                "topic": q.topic,
                "question": stem,
                "options": [{"key": k, "text": t} for k, t in q.options],
                "choose": choose,
                "answer": answers,
                "explanation": explanation,
                "important": important,
                "disputed": disputed,
                "warnings": warnings,
                "edited": False,
            }
        )
    stats = {
        "questions": len(records),
        "with_answer": sum(bool(r["answer"]) for r in records),
        **merge_stats,
        "with_warnings": sum(bool(r["warnings"]) for r in records),
    }
    return records, stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    ap.add_argument("--answers", type=Path, default=DEFAULT_ANSWERS)
    ap.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    records, stats = build(args.questions, args.answers, args.pdf)
    if args.out.exists():
        # Keep corrections made in the quiz editor.
        edited = {r["id"]: r for r in json.loads(args.out.read_text(encoding="utf-8")) if r.get("edited")}
        records = [edited.get(r["id"], r) for r in records]
        stats["kept_edited_records"] = len(edited)
    args.out.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    flagged = [r for r in records if r["warnings"]]
    for r in flagged[:40]:
        print(f"  Q{r['id']}: " + "; ".join(r["warnings"]))
    if len(flagged) > 40:
        print(f"  ... {len(flagged) - 40} more (see 'warnings' in the JSON)")


if __name__ == "__main__":
    main()
