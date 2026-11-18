"""Batch sampler for models whose renderer only installs on Linux (Inkling-2 needs tml-renderers 0.4.x).
Run inside WSL with the WSL venv; the Windows pipeline writes requests and reads responses.

  ~/ttsql_venv/bin/python scripts/wsl_sampler.py requests.jsonl responses.jsonl --model thinkingmachines/Inkling-2-Small
Request line:  {"id": "...", "messages": [{"role": ..., "content": ...}], "n": 4, "temperature": 1.0, "max_tokens": 8192}
Response line: {"id": "...", "texts": [...], "output_tokens": [...], "truncated": [...]}
Resumable: ids already in responses.jsonl are skipped.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.secrets import load_dotenv  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("requests")
    p.add_argument("responses")
    p.add_argument("--model", default="thinkingmachines/Inkling-2-Small")
    p.add_argument("--renderer", default=None, help="default: the cookbook's recommended renderer")
    p.add_argument("--effort", type=float, default=0.9, help="Inkling thinking effort in [0, 1); 0.9 = high")
    p.add_argument("--chunk", type=int, default=256)
    p.add_argument("--timeout", type=float, default=900)
    args = p.parse_args()
    load_dotenv()

    import tinker
    from tinker_cookbook import model_info, renderers
    from tinker_cookbook.tokenizer_utils import get_tokenizer

    name = args.renderer or model_info.get_recommended_renderer_names(args.model)[0]
    renderer = renderers.get_renderer(name, get_tokenizer(args.model), model_name=args.model)
    client = tinker.ServiceClient().create_sampling_client(base_model=args.model)

    reqs = [json.loads(line) for line in Path(args.requests).read_text(encoding="utf-8").splitlines() if line.strip()]
    out_path = Path(args.responses)
    done = set()
    if out_path.exists():
        done = {json.loads(line)["id"] for line in out_path.read_text(encoding="utf-8").splitlines() if line.strip()}
    todo = [r for r in reqs if r["id"] not in done]
    print(f"{args.model} via {name}: {len(done)} done, {len(todo)} to sample", flush=True)

    def build(msgs):
        conv = [renderers.Message(role=m["role"], content=m["content"]) for m in msgs]
        try:
            return renderer.build_generation_prompt(conv, effort=args.effort)
        except TypeError:  # renderers without an effort knob
            return renderer.build_generation_prompt(conv)

    t0 = time.time()
    with out_path.open("a", encoding="utf-8") as f:
        for start in range(0, len(todo), args.chunk):
            chunk = todo[start:start + args.chunk]
            futs = []
            for r in chunk:
                params = tinker.SamplingParams(max_tokens=r.get("max_tokens", 8192), temperature=r.get("temperature", 1.0),
                                               stop=renderer.get_stop_sequences())
                prompt = build(r["messages"])
                futs.append((r, prompt, params, client.sample(prompt=prompt, num_samples=r.get("n", 1), sampling_params=params)))
            for r, prompt, params, fut in futs:
                seqs = None
                for attempt in range(4):
                    try:
                        seqs = fut.result(timeout=args.timeout).sequences
                        break
                    except Exception as e:  # noqa: BLE001
                        print(f"  {r['id']}: {type(e).__name__}, retry {attempt + 1}", flush=True)
                        time.sleep(2 ** attempt)
                        fut = client.sample(prompt=prompt, num_samples=r.get("n", 1), sampling_params=params)
                if seqs is None:
                    continue  # left for a later resume
                texts = [renderers.get_text_content(renderer.parse_response(s.tokens)[0]) for s in seqs]
                f.write(json.dumps({"id": r["id"], "texts": texts, "prompt_tokens": prompt.length,
                                    "output_tokens": [len(s.tokens) for s in seqs],
                                    "truncated": [len(s.tokens) >= params.max_tokens for s in seqs]},
                                   ensure_ascii=False) + "\n")
            f.flush()
            print(f"  sampled {start + len(chunk)}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
