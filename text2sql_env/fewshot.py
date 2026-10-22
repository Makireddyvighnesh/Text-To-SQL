"""DAIL-SQL-style few-shot selection: retrieve similar question -> SQL pairs from the clean train set by TF-IDF
cosine over masked question tokens, preferring other databases (cross-domain, like BIRD dev)."""
import json
import math
import re
from collections import Counter
from pathlib import Path

_TOK = re.compile(r"[a-z]+")
_STOP = set("the a an of in on at to for from by with and or is are was were be what which who how many much list give "
            "name names please their its it as that this these those all each any".split())


def _tokens(text: str) -> list[str]:
    text = re.sub(r"'[^']*'|\"[^\"]*\"|\d+(\.\d+)?", " value ", text.lower())  # mask literals like DAIL-SQL
    return [t for t in _TOK.findall(text) if t not in _STOP]


class FewShotIndex:
    def __init__(self, pool: list[dict]):
        self.pool = pool
        docs = [Counter(_tokens(d["question"] + " " + (d.get("evidence") or ""))) for d in pool]
        df = Counter(t for doc in docs for t in doc)
        n = len(docs)
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}
        self.vecs = [self._vec(doc) for doc in docs]

    def _vec(self, counts: Counter) -> dict[str, float]:
        v = {t: c * self.idf.get(t, 1.0) for t, c in counts.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def top_k(self, question: str, evidence: str, k: int = 3, exclude_db: str | None = None, exclude_qid=None) -> list[dict]:
        q = self._vec(Counter(_tokens(question + " " + (evidence or ""))))
        scored = []
        for d, v in zip(self.pool, self.vecs):
            if d["db_id"] == exclude_db or d.get("qid") == exclude_qid:
                continue
            scored.append((sum(w * v.get(t, 0.0) for t, w in q.items()), d))
        scored.sort(key=lambda x: -x[0])
        return [d for _, d in scored[:k]]


def format_examples(examples: list[dict]) -> str:
    out = []
    for i, d in enumerate(examples, 1):
        out.append(f"### Example {i} (database: {d['db_id']})\nEvidence: {d.get('evidence') or 'None'}\n"
                   f"Question: {d['question']}\n```sql\n{d['SQL']}\n```")
    return "\n\n".join(out)


def load_pool(root: Path) -> list[dict]:
    return json.loads((root / "labels" / "train_clean.json").read_text(encoding="utf-8"))
