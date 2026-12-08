# AWS SAA-C03 practice questions

684 practice questions for the AWS Certified Solutions Architect – Associate (SAA-C03) exam, turned into a JSON database and a local quiz app. You can take timed mock exams in the app, and fix or fill in answers as you go.

## Quick start

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and the dependencies on first run.

```bash
uv run quiz_server.py
```

Open http://127.0.0.1:8000. The server only listens on your own machine; stop it with Ctrl+C.

## The quiz

| Mode | Questions | Time limit | Scoring |
| --- | --- | --- | --- |
| Exam simulation | 65, like the real exam | 130 minutes, like the real exam | Out of 65: unanswered questions count as wrong |
| 10-question test | 10 | None | Out of the questions you answered |
| Full test | Every ready question | None | Out of the questions you answered |

- **Shuffled:** every test draws its questions in a new random order. Options keep their order, because the explanations refer to them by letter.
- **Answering:** single-answer questions use radio buttons and "Choose two/three" questions use checkboxes. Press **Check answer** to see the correct answer and the explanation.
- **Keyboard:** <kbd>A</kbd>–<kbd>F</kbd> pick an option, <kbd>Enter</kbd> checks or moves on, and <kbd>←</kbd> <kbd>→</kbd> move between questions.
- **Exam timer:** in the exam simulation, the test ends by itself when the clock runs out. A picked answer counts even if you never pressed Check answer.
- **Results:** a score against the roughly 72% pass mark, plus a list of the questions you missed with their explanations. **Retake the same questions** starts the test again with the same set in a new order, with a fresh timer in the exam simulation.

A question only appears in tests when it has no warnings and exactly as many answers as it asks for. Everything else waits in the editor.

### Fixing questions

**Fix questions** (or "Fix this question" during a test) opens the editor. Search by number (`207` or `#207`) or by any words from the question, options or explanation. Filter by *Needs attention*, *No answer*, *Edited by you* or *All questions*.

You can change the question, the options, which options are correct, how many answers to pick, the explanation, and the *important* and *disputed* flags. **Save and go to next** writes straight to `questions.json` and moves to the next question in the list. Clearing a question's warnings when you save puts it into tests.

## Files

| File | What it is |
| --- | --- |
| `AWS Certified Solutions Architect Associate SAA-C03.pdf` | The original questions (249 pages) |
| `AWS SAA-03 Solution.txt` | The original hand-written answers and explanations |
| `questions.txt` | Text of the PDF, read with Amazon Textract |
| `questions.json` | The question database the quiz uses |
| `ocr_questions.py` | PDF → `questions.txt` (Amazon Textract) |
| `build_db.py` | `questions.txt` + answers + PDF → `questions.json` |
| `quiz_server.py`, `web/` | The quiz app |

## Rebuilding the data

You only need this when `questions.json` doesn't exist yet or the source files change.

### 1. Read the PDF with Textract

Put AWS credentials allowed to call `textract:DetectDocumentText` in a `.env` file. It is git-ignored.

```
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=us-east-1
```

```bash
uv run ocr_questions.py              # all pages, 5 at a time
uv run ocr_questions.py --pages 1-5  # try a few pages first
```

Textract charges about $1.50 per 1,000 pages, so the whole PDF costs about $0.40. Each page's result is cached in `textract_cache/`, so a re-run only sends pages that aren't cached yet (`--force` sends them all again).

### 2. Build the database

```bash
uv run build_db.py
```

It runs in a few seconds and prints a summary of anything it wasn't sure about. Questions you have saved in the editor (`"edited": true`) are kept as they are, so a rebuild never undoes your fixes.

How it combines the sources:

- **Question text** is merged word by word from two sources. The PDF's own text layer has every printed word spelled correctly, but misses text inside images. Textract reads the images, such as IAM policy JSON, but misreads some words and loses the words hidden under the page watermark. Where both cover the same words the PDF text wins, and image-only lines come from Textract.
- **Answers** come from the hand-written solutions file. Its format varies a lot: `12]`, `12.` and `IMP>>>12.` headers, some with wrong numbers, and answers written as `D. <text>`, `ans- <text>`, `Answer: B) <summary>` or "D and E". Each entry is matched to its question by text rather than by number. The letter written in the file decides the answer.

## Data format

`questions.json` is a list of records:

```json
{
  "id": 2,
  "topic": 1,
  "question": "A company needs the ability to analyze the log files ...",
  "options": [{"key": "A", "text": "Use Amazon Redshift ..."}, ...],
  "choose": 1,
  "answer": ["C"],
  "explanation": "..." ,
  "important": false,
  "disputed": false,
  "warnings": [],
  "edited": false
}
```

| Field | Meaning |
| --- | --- |
| `choose` | How many answers the question asks for |
| `answer` | Correct option keys; empty when no answer is known yet |
| `explanation` | Text, or `null` when there is none |
| `important` | Marked `IMP>>>` in the original solutions |
| `disputed` | The answer is contested (e.g. Q127) |
| `warnings` | Import problems that need a human look; the question stays out of tests until they are cleared |
| `edited` | Saved from the quiz editor; kept on rebuild |

## Known gaps in the source

- **No answers at all:** questions 191–200 aren't in the solutions file.
- **Answer missing:** in the original file, about 40 more entries leave the answer blank or list every option without picking one.
- **Images:** a handful of questions show their IAM policy as an image. The Textract version of that text can contain small misreads, such as `"iam:List"` instead of `"iam:List*"`.

Questions like these start with warnings and only appear in tests once you've fixed them in the editor.

## Credits and disclaimer

The questions PDF and the original solutions come from Iamrushabhshahh's SAA-C03 repository, including the answer corrections flagged by the community. The answers are personal solutions, not an official AWS answer key, and AWS services change over time. Cross-check anything that looks off, and use this alongside hands-on practice and the official AWS material.
