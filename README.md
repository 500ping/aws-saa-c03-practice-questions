# AWS SAA-C03 practice questions

684 practice questions for the AWS Certified Solutions Architect – Associate (SAA-C03) exam, with a quiz app you can run locally or deploy. You can take timed mock exams in the app, and fix or fill in answers as you go.

## Quick start

You need Python 3.12 or later. There are no dependencies to install.

```bash
python3 quiz_server.py   # or: uv run quiz_server.py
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

You can change the question, the options, which options are correct, how many answers to pick, the explanation, and the *important* and *disputed* flags. **Save and go to next** saves the change and moves to the next question in the list. Clearing a question's warnings when you save puts it into tests.

Edits are saved in your browser's local storage, not on the server. Only you see them, in that browser, and `questions.json` never changes. **Reset to original** on an edited question brings back the version from `questions.json`, and **Reset all** next to the list undoes every edit at once. Clearing the browser's site data also removes them.

To change the questions for everyone, edit `questions.json` itself and deploy it.

## Files

| File | What it is |
| --- | --- |
| `quiz_server.py` | The server: serves `web/` and the question API. Python standard library only. |
| `web/` | The quiz app (plain HTML, CSS and JavaScript) |
| `questions.json` | The question database |

The PDF, the original solutions and the scripts that built `questions.json` (Textract OCR and the merge) are on the `main` branch.

## Deploying

`quiz_server.py` is a WSGI app (`application`) with no dependencies. The server only reads files, so it is safe to put online. Test progress and question edits are kept in each visitor's own browser, so visitors never see or overwrite each other's work.

### PythonAnywhere

**With the deploy script:** create an API token (**Account** → **API Token**) and put it in `.env`:

```
PYTHONANYWHERE_USERNAME=yourname
PYTHONANYWHERE_API_TOKEN=...
PYTHONANYWHERE_HOST=www.pythonanywhere.com   # or eu.pythonanywhere.com
```

Then run `python3 deploy_pythonanywhere.py`. It uploads the app to `~/saa-quiz`, creates the web app if there isn't one, writes its WSGI file, turns on Force HTTPS and reloads. Run it again after any change to redeploy. It replaces the WSGI file of an existing `yourname.pythonanywhere.com` web app, so don't use it if that domain already runs something else.

**By hand:**

1. **Get the code.** Open a **Bash console** on PythonAnywhere and clone this branch:

   ```bash
   git clone -b feat/quiz-only https://github.com/500ping/aws-saa-c03-practice-questions.git
   ```

   For a private repository, use a GitHub personal access token in the URL, or upload `quiz_server.py`, `questions.json` and `web/` from the **Files** tab into one folder instead.

2. **Create the web app.** On the **Web** tab, choose **Add a new web app** → **Manual configuration** (not Flask or Django) → **Python 3.12** or later.

3. **Point it at the app.** Still on the Web tab, open the **WSGI configuration file** link. Replace everything in it with the following, using your own username:

   ```python
   import sys

   path = "/home/YOUR_USERNAME/aws-saa-c03-practice-questions"
   if path not in sys.path:
       sys.path.insert(0, path)

   from quiz_server import application  # noqa: E402
   ```

4. **Reload.** Press the green **Reload** button and open `https://YOUR_USERNAME.pythonanywhere.com`.

Leave the virtualenv and static files sections empty; nothing needs installing, and the app serves `web/` itself. You can turn on **Force HTTPS** in the Security section of the Web tab.

**Updating:** run `git pull` in the project folder from a Bash console, then press **Reload**. A changed `questions.json` is picked up on the next page load even without a reload.

Free accounts have to click "Run until 3 months from today" on the Web tab every three months, or the site is switched off.

### Anywhere else

Any host that can run Python 3.12 works (a VM, a container, Render, Fly.io, Railway and so on). Either point a WSGI server such as gunicorn at `quiz_server:application`, or run the built-in server:

```bash
python3 quiz_server.py --host 0.0.0.0
```

| Option | Environment variable | Default | Meaning |
| --- | --- | --- | --- |
| `--host` | `HOST` | `127.0.0.1` | Address to listen on. Use `0.0.0.0` on a server or in a container. |
| `--port` | `PORT` | `8000` | Port to listen on. Most hosting platforms set `PORT` for you. |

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
| `important` | Marked important in the original solutions |
| `disputed` | The answer is contested (e.g. Q127) |
| `warnings` | Problems that need a human look; the question stays out of tests until they are cleared |
| `edited` | Changed by hand after the import. The app ignores this field and marks a question *Edited* only when it has a local edit in your browser. |

## Credits and disclaimer

The questions PDF and the original solutions come from Iamrushabhshahh's SAA-C03 repository, including the answer corrections flagged by the community. The answers are personal solutions, not an official AWS answer key, and AWS services change over time. Cross-check anything that looks off, and use this alongside hands-on practice and the official AWS material.
