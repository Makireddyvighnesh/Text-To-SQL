"""Print the key RL metrics per step from a run's metrics.jsonl, plus a learning verdict.

.venv/Scripts/python scripts/monitor_rl.py runs/rl/<run_name> [--last 60]
"""
import argparse
import json
from pathlib import Path

COLS = [
    ("step", "step", "{:>4.0f}"),
    ("reward", "env/all/reward/total", "{:>6.3f}"),
    ("acc_rel", "env/all/correct_relaxed", "{:>7.3f}"),
    ("acc_str", "env/all/correct_strict", "{:>7.3f}"),
    ("format", "env/all/format", "{:>6.3f}"),
    ("exec_err", "env/all/exec_error", "{:>8.3f}"),
    ("out_tok", "env/all/output_tokens", "{:>7.0f}"),
    ("mixed", "env/all/by_group/frac_mixed", "{:>5.2f}"),
    ("all_bad", "env/all/by_group/frac_all_bad", "{:>7.2f}"),
    ("all_good", "env/all/by_group/frac_all_good", "{:>8.2f}"),
    ("entropy", "optim/entropy", "{:>7.3f}"),
    ("kl", "optim/kl_sample_train_v2", "{:>8.5f}"),
    ("sec", "time/total", "{:>5.0f}"),
]


def find_test_keys(rows):
    keys = set()
    for r in rows:
        keys |= {k for k in r if k.startswith("test/") and ("correct" in k or "reward/total" in k)}
    return sorted(keys)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else float("nan")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run_dir")
    p.add_argument("--last", type=int, default=60)
    args = p.parse_args()
    path = Path(args.run_dir) / "metrics.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    # a resumed run re-logs the steps after its checkpoint; keep the latest row per step
    by_step = {}
    for r in rows:
        if "env/all/reward/total" in r:
            by_step[r.get("step")] = r
    train = [by_step[s] for s in sorted(by_step, key=lambda s: (s is None, s))]
    print("  ".join(name for name, _, _ in COLS))
    for r in train[-args.last:]:
        print("  ".join(fmt.format(r[k]) if isinstance(r.get(k), (int, float)) else f"{'-':>{len(name)}}"
                        for name, k, fmt in COLS))
    test_keys = find_test_keys(rows)
    if test_keys:
        print("\nholdout evals:")
        for r in rows:
            if any(k in r for k in test_keys):
                print(f"  step {r.get('step', '?'):>4}: " + ", ".join(f"{k.split('/', 1)[1]}={r[k]:.3f}" for k in test_keys if k in r))
    if len(train) >= 10:
        w = max(5, len(train) // 4)
        first, last = train[:w], train[-w:]
        d_acc = mean(r.get("env/all/correct_relaxed") for r in last) - mean(r.get("env/all/correct_relaxed") for r in first)
        d_err = mean(r.get("env/all/exec_error") for r in last) - mean(r.get("env/all/exec_error") for r in first)
        kl = mean(r.get("optim/kl_sample_train_v2") for r in last)
        ent0, ent1 = mean(r.get("optim/entropy") for r in first), mean(r.get("optim/entropy") for r in last)
        print(f"\nfirst {w} vs last {w} steps: train accuracy {d_acc:+.3f}, exec errors {d_err:+.3f}, "
              f"entropy {ent0:.3f} -> {ent1:.3f}, mean KL {kl:.5f}")
        if ent1 < 0.3 * ent0:
            print("warning: entropy collapsed (exploration may be gone)")
        if kl > 0.01:
            print("warning: sampler/learner KL is high (updates may be too large; lower the LR)")


if __name__ == "__main__":
    main()
