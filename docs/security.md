# NEXORA security and privacy review

Static review of the code at commit `deb8f31` (2026-12-20), made for the
PS2/PS4 requirements "no paid third-party APIs", "no student PII leaves the
local environment" and the PS4 data-handling rules (anonymized export, never
copied outside the environment or uploaded, deleted at the end). Nothing was
run against a live server for this review; findings that need a test run say
so.

Severity: **High** learner data can leave the machine or be read by someone
who should not · **Medium** a weakness that needs another condition to be
exploited, or a data-handling rule without tooling · **Low** defence in depth
· **Info** confirmed as safe.

Status: **Fixed** (in this phase, files named) · **Mitigated** (by the
deployment files) · **Open** (change requested from the file's owner, see the
end) · **Accepted** (by design, documented).

## Summary

| # | Finding | Severity | Status |
|---|---|---|---|
| S1 | Outbound network calls: only the local Ollama server | Info | Confirmed |
| S2 | No paid or hosted AI/API anywhere; front-end libraries vendored | Info | Confirmed |
| S3 | transformers could try the Hugging Face Hub if the model folder were wrong | Low | Fixed in Docker (`Dockerfile`); documented for native runs |
| S4 | Flask `CORS(app)` allows every origin, so any web page open in the learner's browser can read `GET /api/v1/*` answers for imported (dataset) learners | **High** when official data is loaded | Fixed 2026-12-21: `CORS(app, origins=...)` with the same list as FastAPI (`NEXORA_CORS_ORIGINS`); test `tests/test_phase53_integration_fixes.py` |
| S5 | Imported / demo learners are readable and writable by any caller that reaches the server | Medium | Mitigated (loopback binding); Open (request R2, opt-in guard) |
| S6 | Docker published port 5000 on all host interfaces | Medium | Fixed (`docker-compose.yml`: `127.0.0.1:8000:8000`) |
| S7 | Admin routes trust loopback; a cross-site form POST from the learner's own browser counts as loopback | Medium | Open (request R3) |
| S8 | No tool to delete an imported dataset at the end (PS4 rule) | Medium | Fixed 2026-12-21: `python tools/ingest_learning_data.py --purge SOURCE` (`learner_store.purge_source`, then VACUUM; 'app' refused); tested |
| S9 | No account deletion; `DELETE /learning` leaves `learners.db` records | Low | Open (request R5) |
| S10 | Logs: error messages and access logs (paths with student ids, client addresses) go to stdout | Low | Accepted, documented |
| S11 | Session secret | Info | Confirmed |
| S12 | Code sandbox: Linux limits memory only; container runs as root | Medium | Mitigated (`pids_limit`, `no-new-privileges`, 4 GB cap); non-root user not yet done |
| S13 | CSP has no `connect-src` / `default-src` | Low | Open (request R6) |
| S14 | No Host-header allow-list (DNS rebinding against 127.0.0.1) | Low | Open (request R6) |
| S15 | Per-learner guard for app learners | Info | Confirmed (tests) |

## Findings

### S1. Outbound network calls (Info, confirmed)

`grep` over `backend/` for `requests`, `urllib`, `http.client`, `httpx` and
`socket`:

| Location | Call | Destination | Classification |
|---|---|---|---|
| `backend/llm/ollama_backend.py:92` | `requests.get(f"{self.host}/api/tags")` | `NEXORA_OLLAMA_HOST` (default `http://127.0.0.1:11434`; `http://ollama:11434` in Docker, the compose network) | local |
| `backend/llm/ollama_backend.py:239` | `requests.post(f"{self.host}/api/chat")` (streamed) | same | local |
| `backend/accounts.py:41` | `urllib.parse.urlparse` | none (parsing the Origin header) | no network |
| `backend/code_guard.py`, `backend/code_check.py` | `socket`, `urllib`, `http` appear only in **block lists** for generated code | none | blocks network |
| `backend/evidence/wikipedia.py:117` | `https://simple.wikipedia.org/wiki/` | none: a string used to build each article's source link from a dump on disk | no network |

No other module opens a connection. `NEXORA_OLLAMA_HOST` is the only
configurable destination: pointing it at a remote host would send prompts
(which contain learners' questions) there, so it must stay local; the
default and the compose file keep it local.

The tools in `tools/` that use `urllib` (`check_fastapi.py`, `ui_test/*`)
call `http://127.0.0.1:<port>` only. Model downloads (`ollama pull`, the NLI
files from Hugging Face, the optional Wikipedia dump) are setup steps the
operator runs once, never made by the server.

### S2. No paid or hosted APIs (Info, confirmed)

No API key, no cloud SDK, no hosted model. The answer model is Ollama on the
same machine; the verifier is a local PyTorch model; retrieval is SQLite.
The front end loads only `frontend/static/vendor/*` (marked, DOMPurify,
highlight.js, served by NEXORA itself); a search of `frontend/` and
`backend/` for `http(s)://` found no CDN, font or analytics URL.

### S3. Hugging Face Hub access (Low, fixed in Docker)

`nli.py` calls `from_pretrained(<local folder>)`, which does not use the
network when the folder holds the files. A wrong `NEXORA_NLI_MODEL_DIR`
that looks like a Hub id could make transformers try to download. The
`Dockerfile` now sets `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` and
`HF_HUB_DISABLE_TELEMETRY=1`. For native runs, set the same variables
(`docs/deployment.md`).

### S4. Flask CORS allows every origin (High with official data, open)

`backend/app.py:84` calls `CORS(app)`: Flask-CORS's defaults are every
path, every origin, no credentials. The FastAPI layer has a correct
allow-list (`fastapi_app.CORS_ORIGINS`), but the Flask app is mounted
under it and adds `Access-Control-Allow-Origin: *` to its own responses.
Starlette's middleware rejects disallowed **preflights**, but it does not
remove a header the inner app set on a **simple GET**. (Found by reading
the code of both middlewares; not yet confirmed with a request. The test
under R1 confirms it before and after the fix.)

Effect: while NEXORA runs, any web page the learner opens in the same
browser can `fetch("http://127.0.0.1:8000/api/v1/students")` and
`/api/v1/students/<id>/mastery` and read the answer. Without cookies
the caller is a new guest, so accounts and guests are safe; the exposed
learners are the **imported ones**, which is exactly where an official
PS4 dataset goes. On the Flask port (5000) preflights are allowed too.

Fix: request R1 (one line in `app.py`). Until it is applied: do not
browse other sites in the same browser while a real dataset is loaded,
and delete the dataset after the evaluation (S8).

### S5. Imported learners are open to the API (Medium, mitigated)

`api_v1.guard_student` protects ids that belong to people using the app
(`user-*`, `guest-*`, the local learner); synthetic and imported learners
"stay open to the API" by design, so that `POST /api/v1/recommend
{"student_id": "S001"}` works as the PS4 contract shows. Any client that
reaches the server can read and change their profile, record assessments
and engagement, and list up to 500 of their ids (`GET /api/v1/students`).

Mitigation in place: the server binds `127.0.0.1` by default
(`NEXORA_HOST`), and the compose file now publishes the port on the host's
loopback only (S6). Request R2 adds an opt-in guard
(`NEXORA_PROTECT_IMPORTED=1`) that requires the admin check for imported
learners.

### S6. Docker port exposure (Medium, fixed)

The previous `docker-compose.yml` published `"5000:5000"`, i.e. on every
interface of the host, while the container binds `0.0.0.0`: anyone on the
same network could use the API, including S5. Now `"127.0.0.1:8000:8000"`.
Expose it further only behind HTTPS with `NEXORA_HTTPS=1`,
`NEXORA_CODE_EXECUTION=0` and R1/R2 applied.

### S7. Admin routes and cross-site requests (Medium, open)

`api_v1.is_admin` accepts a request from `127.0.0.1`/`::1`, or with
`X-Nexora-Admin` equal to `NEXORA_ADMIN_TOKEN` (compared with
`hmac.compare_digest`; a wrong token is refused even from loopback).
Good. But a web page in the operator's browser sends its requests from
loopback too: `POST /api/v1/admin/course-prep/<id>` needs no body, so a
cross-site HTML form can queue course preparation (hours of model time).
The session-cookie Origin check in `accounts._before_request` does not
apply because a cross-site form POST carries no `SameSite=Lax` cookie.
`GET /api/v1/admin/metrics` is readable cross-origin through S4.

In Docker the host's requests arrive from the Docker network, not
loopback, so admin routes are refused unless `NEXORA_ADMIN_TOKEN` is set
(compose passes it through). Fix: request R3.

### S8. Deleting an imported dataset (Medium, open)

PS4: the anonymized export must not be copied outside the environment or
uploaded, and must be deleted at the end. What exists:

* rows are labelled with `source` (`tools/ingest_learning_data.py --source`)
  in `students`, `assessments` and `engagement`;
* `learner_store.delete_student_data(student_id)` deletes assessments,
  engagement, mastery and the recommendation log of one learner, but not
  the `students` row, learning paths or path lessons, and nothing calls it;
* migrations (added in this phase) copy `learners.db` into `data/backups/`
  before changing the schema, so those copies hold the dataset too.

Nothing removes a whole dataset. Request R4 adds
`learner_store.purge_source(source)` and
`tools/ingest_learning_data.py --purge <source>`. Until then, the manual
procedure (server stopped):

```bash
# 1. the raw files: delete the CSVs you were given (never commit or upload them;
#    .gitignore and .dockerignore exclude *.db, and .dockerignore excludes *.csv)
# 2. the rows (replace amypo with the --source label used at import)
python - <<'EOF'
import sqlite3
db = sqlite3.connect("data/learners.db")
ids = [r[0] for r in db.execute("SELECT student_id FROM students WHERE source = ?", ("amypo",))]
for table in ("assessments", "engagement", "mastery", "recommendation_log", "learning_paths"):
    db.executemany(f"DELETE FROM {table} WHERE student_id = ?", [(i,) for i in ids])
db.execute("DELETE FROM students WHERE source = ?", ("amypo",))
db.commit(); db.execute("VACUUM"); db.close()
print("deleted", len(ids), "learners")
EOF
# 3. the copies: delete data/backups/ and any evaluation output written from the data (data/eval/)
```

Deleting `data/learners.db` altogether also works but removes the app's
accounts, progress and certificates.

### S9. Account deletion (Low, open)

Learners can delete their answers (`DELETE /history/<id>`,
`DELETE /history` with `{"confirm": true}`), their quiz history
(`DELETE /learning`, which clears `quiz_attempts`, `quizzes` and
`study_events` in `history.db`) and content checks
(`DELETE /api/v1/content-checks/<id>`); all are scoped to the current
learner. There is no endpoint that deletes an account with its
`learners.db` records (assessments, mastery, enrollments, progress,
certificates). Request R5.

### S10. Logs (Low, accepted)

The server prints error messages (`print("... ERROR:", str(error))` in
`app.py`, `course_prep.py`, `quiz_prep.py`), counts of dropped quiz
questions with short excerpts of generated questions, and uvicorn /
werkzeug access logs, which contain request paths (for example
`/api/v1/students/<id>/mastery`) and client addresses. All go to stdout of
the local process (or `docker logs`, which stays on the machine); nothing
is written to a remote collector, and no password, token or answer text
is logged. Do not attach server logs to bug reports when a real dataset
was loaded.

### S11. Session secret (Info, confirmed)

`accounts.secret_key()` uses `NEXORA_SECRET_KEY`, else a 32-byte random key
kept in `data/secret.key` (created once, `chmod 600` where supported; on
Windows the file inherits the folder's ACL). Cookies: `nexora_session`,
HttpOnly, SameSite=Lax, Secure with `NEXORA_HTTPS=1`. Session tokens are
random and stored as hashes; passwords use scrypt. In Docker the key lives
in the mounted `./data`, so restarts keep sessions; it is excluded from the
image and from git.

### S12. Generated-code sandbox (Medium, mitigated)

Code in answers runs in a temporary folder (`code_check.py`): run limit
10 s, compile limit 60 s, output cut at 1,200 characters, a minimal
environment, `NEXORA_CODE_EXECUTION=0` for syntax checks only.

| Language | Guard |
|---|---|
| Python | `code_guard.py` audit hook (PEP 578): reads/writes only its folder (reads the Python installation and fonts), no processes, sockets, ctypes or registry |
| Java | compiled class files are inspected before a run; not run if they use files, network, reflection, method handles, native code, threads, class loaders or the environment |
| JavaScript | Node `--permission`: reads only its folder, no writes, no child processes |
| All | `code_limits.py`: one process per run with a memory cap (512 MB, `NEXORA_CODE_MEMORY_MB`): a Windows job object (one active process), on Linux `RLIMIT_AS` only (not for Java: `-Xmx`) |

Tested in `tests/test_phase37_security_audit.py` (file reads and writes,
processes, sockets, native code, Java reflection and screen dodges, memory
bombs, per language).

In Docker (Linux) nothing limits the **number** of processes a run can
start, and the container runs as root. Mitigations added in
`docker-compose.yml`: `pids_limit: 1024` (a fork bomb stops at the
container), `security_opt: no-new-privileges:true`, and `mem_limit: 4g`
for the whole container. Not done: a non-root user in the `Dockerfile`,
because the mounted `./data` must stay writable and on a Linux host its
owner is the host user; this needs a test run (`user: "${UID}:${GID}"`
in compose is the likely route). On a server other people can reach, keep
`NEXORA_CODE_EXECUTION=0`.

### S13. Content-Security-Policy (Low, open)

`app.py` sets `frame-ancestors 'none'; object-src 'none'; base-uri 'self';
form-action 'self'` plus `nosniff`, `X-Frame-Options: DENY` and
`Referrer-Policy: same-origin`. Answers are rendered through DOMPurify. A
`connect-src 'self'` would stop an injected script from sending data
elsewhere. Request R6 (needs a browser test run of every page, because
inline styles and scripts may need `'unsafe-inline'`).

### S14. Host header (Low, open)

With the server on 127.0.0.1 a DNS-rebinding page can become "same
origin" with it. A Host allow-list (`127.0.0.1`, `localhost`,
`NEXORA_PUBLIC_URL`'s host) closes this. Request R6.

### S15. Per-learner guard (Info, confirmed)

Answers, quizzes, assessments, learning paths, course progress, content
checks and certificate PDFs are filtered by owner; another learner's
records are "not found" (`tests/test_phase32_security.py`, route by route).
Scores of app learners come only from server-graded quizzes:
`POST /api/v1/students/<app learner>/assessments` is refused (403). State
changes carrying the session cookie from another origin are refused
(`accounts._before_request`).

## Requests to other owners

**R1 — `backend/app.py` (no owner in the audit table: orchestrator).** Replace
line 84 `CORS(app)` so the Flask app uses the same allow-list as FastAPI:

```python
# Browsers on these addresses may call the API cross-origin; the app itself
# is served by this server and needs none. Same list as fastapi_app.py.
CORS(app, origins=[o.strip() for o in os.environ.get(
    "NEXORA_CORS_ORIGINS",
    "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5000,http://localhost:5000").split(",")
    if o.strip()])
```

Test: a GET to `/api/v1/students` with `Origin: https://evil.example` has no
`Access-Control-Allow-Origin` header; with `Origin: http://127.0.0.1:8000`
it has that origin.

**R2 — `backend/api_v1.py` (Agent 4).** Opt-in protection of imported
learners:

```python
def guard_student(student_id):
    """..."""
    if identity.is_account_learner(student_id) and student_id != identity.current():
        raise Forbidden()
    # NEXORA_PROTECT_IMPORTED=1: imported (non-demo) learners only for the
    # operator (this machine or the admin token), e.g. while an official
    # dataset is loaded
    if (os.environ.get("NEXORA_PROTECT_IMPORTED") == "1" and not identity.is_account_learner(student_id)
            and not str(student_id).startswith("demo-") and not is_admin()):
        raise Forbidden()
    return student_id
```

and in `students()` skip those ids under the same condition.

**R3 — `backend/api_v1.py` (Agent 4).** Admin requests from another site are
refused even from loopback:

```python
def _admin_only():
    origin = request.headers.get("Origin")
    if origin and urlparse(origin).netloc != request.host:     # from urllib.parse import urlparse
        return error("Requests from other sites are not accepted.", 403)
    if not is_admin():
        return error("Administrators only.", 403)
    return None
```

(`Sec-Fetch-Site: cross-site` can be refused the same way for browsers that
send no Origin on GET.)

**R4 — `backend/learner_store.py`, `tools/ingest_learning_data.py` (Agent 3).**

```python
def purge_source(source):
    """Deletes every learner imported with this source label, with all their rows."""
    with connect() as db:
        ids = [r[0] for r in db.execute("SELECT student_id FROM students WHERE source = ?", (source,))]
        for table in ("assessments", "engagement", "mastery", "recommendation_log", "learning_paths"):
            db.executemany(f"DELETE FROM {table} WHERE student_id = ?", [(i,) for i in ids])
        db.execute("DELETE FROM assessments WHERE source = ?", (source,))
        db.execute("DELETE FROM engagement WHERE source = ?", (source,))
        db.execute("DELETE FROM students WHERE source = ?", (source,))
    with connect() as db:
        db.execute("VACUUM")
    return len(ids)
```

`tools/ingest_learning_data.py --purge SOURCE` calls it and prints the count
and a reminder to delete the CSV files and `data/backups/`. Refuse
`source == "app"` (the app's own learners).

**R5 — `backend/accounts.py` (orchestrator).** `DELETE /api/v1/auth/account`
with `{"password", "confirm": true}`: deletes the user, its sessions and
recovery codes, and the learner's rows in `learners.db` (as the import
merge already does for a guest, `accounts.py` around line 388-425) and in
`history.db` (`history.delete_all`, `learning.reset`).

**R6 — `backend/app.py` (orchestrator).** After a browser test run: add
`connect-src 'self'` to the CSP; and refuse requests whose `Host` is not
`127.0.0.1`, `localhost`, the container's service name, or
`NEXORA_PUBLIC_URL`'s host (`NEXORA_ALLOWED_HOSTS` to extend).
