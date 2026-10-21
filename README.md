# TextToSQL_RL_ENV

A reinforcement-learning environment for text-to-SQL, built on the [BIRD benchmark](https://bird-bench.github.io/).

## Data

Data lives in `data/` and is not tracked by git.

| Split | Source | Zip size | Status |
|---|---|---|---|
| dev (dev_20240627) | https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip | 330 MB (1.4 GB unzipped DBs) | downloaded, verified |
| train | https://bird-bench.oss-cn-beijing.aliyuncs.com/train.zip | 8.5 GB | not downloaded yet |

Re-create the dev set:

```bash
cd data
curl -L -o dev.zip https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip
unzip dev.zip && cd dev_20240627 && unzip dev_databases.zip
python -I ../../scripts/verify_bird_dev.py .
```

Dev set contents: `dev.json` (1,534 questions with `question`, `evidence`, gold `SQL`, `db_id`, `difficulty`), `dev_tables.json` (schemas), `dev_databases/<db>/<db>.sqlite` plus `database_description/*.csv` column notes for 11 databases.

## Python environment

Use the project venv, not the global Python:

```bash
python -m venv .venv
git clone --depth 1 https://github.com/thinking-machines-lab/tinker-cookbook.git third_party/tinker-cookbook
.venv/Scripts/python -m pip install tinker -e third_party/tinker-cookbook gepa
```

Pinned at setup: tinker 0.34.0, tinker-cookbook commit ad3b5c5 (release 2026-10-19). Put `TINKER_API_KEY=...` in `.env` (see `.env.example`).
Run scripts as `.venv/Scripts/python scripts/<script>.py`.

## Progress

See [PROGRESS.md](PROGRESS.md).
