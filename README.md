# AI Test Investigation Agent

[![Tests](https://github.com/theraghavraman/ai-test-investigation-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/theraghavraman/ai-test-investigation-agent/actions/workflows/ci.yml)

You give it a few source files and a spec, and say what you're worried about. A model reads them, writes Pytest tests, and runs those tests in a locked-down Docker container. You get a report back. The report keeps what actually happened in the test runs apart from what the model *thinks* is wrong.

It's a FastAPI service with a Celery worker, PostgreSQL and Redis. It works with the OpenAI Responses API, or with a local model through LM Studio or Ollama.

```text
client → FastAPI → Postgres / Redis → Celery worker → model (read_file / write_test / run_tests)
                                                     → Docker runner: no network, read-only, non-root, CPU/memory/time limits
```

## How it stays contained

- **The model only sees approved files.** You upload a ZIP and list the exact files the model may read. Anything else in the archive is rejected, including symlinks and path tricks. The files are hashed when uploaded.
- **The model has three tools:** `read_file`, `write_test` and `run_tests`. It can add new test files, but it can't edit your code or rewrite earlier tests.
- **Tests run in a throwaway container.** No network, a read-only filesystem, user 65534, all capabilities dropped, and limits on CPU, memory, PIDs and time.
- **Reports are split in two.** Test outcomes, logs and file hashes go under `test_evidence`. The model's guesses go under `model_analysis`. Passing tests don't prove the code is correct, and the generated tests can be wrong too.

The Docker daemon itself is still privileged. For anything beyond your own laptop, put the runner on a separate machine with rootless Docker. Never mount the host's Docker socket into something public.

It's single-tenant: one API key and no per-customer isolation.

## Running it

You need Docker with Compose, plus an OpenAI key or a local model server.

```bash
cp .env.example .env              # and replace every example secret
export HOST_DATA_DIR="$(pwd)/runtime-data"
mkdir -p "$HOST_DATA_DIR"
sudo chown 10001:10001 "$HOST_DATA_DIR"
docker build -f docker/Dockerfile.runner -t ai-test-runner:local .
docker compose -f compose.yaml -f compose.dev.yaml up -d --build
```

`compose.dev.yaml` mounts the Docker socket. That's only OK on a machine you don't mind losing.

**Local model:** leave `OPENAI_API_KEY` empty and set `LLM_BASE_URL=http://host.docker.internal:1234/v1` (LM Studio) or `:11434/v1` (Ollama), along with `OPENAI_MODEL`. The model has to be good at tool calls. Tiny 1–2B models get through the loop but write tests that don't work.

## Trying it

```bash
python scripts/make_example_zip.py
export TOKEN='the API_KEY from .env'

curl -fsS -X POST http://127.0.0.1:8000/v1/projects \
  -H "Authorization: Bearer $TOKEN" \
  -F 'approved_paths=["calculator.py","spec.md"]' \
  -F 'archive=@examples/calculator_project.zip'

curl -fsS -X POST http://127.0.0.1:8000/v1/investigations \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"project_id":"PROJECT_ID","goal":"Test divide-by-zero behaviour against spec.md"}'

curl -fsS -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/v1/investigations/JOB_ID/report.md
```

Jobs go into a queue. Poll `GET /v1/investigations/JOB_ID` until the job finishes. The API docs at `/docs` are off unless you set `ENABLE_DOCS=true`.

## Default limits

All of these can be changed with environment variables.

| Setting | Default |
| --- | ---: |
| approved files per project | 30 |
| file size | 128 KB |
| tool rounds / calls | 12 / 32 |
| generated tests / test runs | 8 / 4 |
| per test run | 45 s, 256 MB, 1 CPU, 64 PIDs |
| whole investigation | 300 s |
| requests per client | 60 a minute |
| reports kept | 30 days |

## Tests

```bash
python -m pip install --require-hashes -r requirements-dev.lock
python -m pip install --no-deps -e .
API_KEY='replace_this_with_40_or_more_random_characters' pytest -q
ruff check app tests
```

The tests fake the model and the Docker runner, so you don't need a key, a database or Docker to run them.

Dependencies are pinned: base images by digest, Python packages by hash. They don't update themselves, so refresh them now and then:

```bash
uv pip compile pyproject.toml --universal --python-version 3.12 --generate-hashes -o requirements.lock
uv pip compile pyproject.toml --extra dev --universal --python-version 3.12 --generate-hashes -o requirements-dev.lock
uv pip compile docker/runner-requirements.in --universal --python-version 3.12 --generate-hashes -o docker/runner-requirements.lock
docker pull python:3.12-slim && docker inspect --format '{{index .RepoDigests 0}}' python:3.12-slim
```

## What it won't do

It only tests code that's in the snapshot. It won't install dependencies, check out other repos or call live services. If your tests need third-party packages, build a runner image that has them. Cancelling a job takes effect between steps; a test run that's already going ends at its time limit.

MIT.
