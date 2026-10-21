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

## Progress

See [PROGRESS.md](PROGRESS.md).
