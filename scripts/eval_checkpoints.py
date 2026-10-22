"""Greedy BIRD-dev eval of an RL run's saved checkpoints (monitoring only; report the final checkpoint).

.venv/Scripts/python -u scripts/eval_checkpoints.py runs/rl/pilot-drgrpo --steps 100 150 200
.venv/Scripts/python -u scripts/eval_checkpoints.py runs/rl/pilot-drgrpo --every 50 --watch   # follow a live run
Appends {step, ex, ...} to <run>/dev_evals.jsonl, which scripts/dashboard.py plots.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def checkpoints(run_dir: Path) -> dict[int, str]:
    out = {}
    path = run_dir / "checkpoints.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        r = json.loads(line)
        if r.get("sampler_path"):
            out[int(r["batch"])] = r["sampler_path"]  # later lines (e.g. after a resume) win
    return out


def evaluated(run_dir: Path) -> set[int]:
    path = run_dir / "dev_evals.jsonl"
    return {json.loads(line)["step"] for line in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()


def eval_one(run_dir: Path, step: int, sampler: str, variant: str):
    name = f"{run_dir.name}_dev_step{step}"
    cmd = [sys.executable, "-u", str(ROOT / "scripts" / "compare_prompts.py"), "--split", "dev", "--variants", variant,
           "--model-path", sampler, "--name", name]
    print(f"step {step}: evaluating {sampler}", flush=True)
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    res = json.loads((ROOT / "runs" / name / "summary.json").read_text(encoding="utf-8"))["variants"][variant]
    rec = {"step": step, "ex": res["ex"], "pred_errors": res["pred_errors"], "mean_output_tokens": res["mean_output_tokens"],
           "variant": variant, "sampler_path": sampler}
    with (run_dir / "dev_evals.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(f"step {step}: dev EX {res['ex']}", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run_dir")
    p.add_argument("--steps", type=int, nargs="*", default=None)
    p.add_argument("--every", type=int, default=50)
    p.add_argument("--variant", default="cot:list_v2")
    p.add_argument("--watch", action="store_true", help="keep polling for new checkpoints")
    args = p.parse_args()
    run_dir = Path(args.run_dir)
    while True:
        ck, done = checkpoints(run_dir), evaluated(run_dir)
        want = args.steps if args.steps else [s for s in ck if s % args.every == 0 or s == max(ck, default=0)]
        for s in sorted(set(want) - done):
            if s in ck:
                eval_one(run_dir, s, ck[s], args.variant)
        if not args.watch:
            break
        time.sleep(120)


if __name__ == "__main__":
    main()
