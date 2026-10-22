"""Live RL dashboard on localhost (stdlib only; reads the run's metrics.jsonl, never touches training).

.venv/Scripts/python scripts/dashboard.py runs/rl/pilot-drgrpo --port 8765   ->  http://localhost:8765
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Tinker list prices, USD per 1M tokens (docs/tinker_pricing.md): prefill, sample, train
PRICES = {
    "Qwen/Qwen3-8B": (0.195, 0.60, 0.44),
    "Qwen/Qwen3.5-4B": (0.33, 1.005, 0.737),
    "Qwen/Qwen3.5-9B": (0.30, 0.807, 1.463),
}

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RL Training Dashboard</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<style>
:root{--bg:#0f1115;--card:#171a21;--fg:#e6e8ee;--muted:#9aa3b2;--grid:#2a2f3a;--a:#4f9cff;--b:#ff9f43;--c:#2ecc71;--d:#e056fd;--e:#ff6b6b}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,Segoe UI,Arial,sans-serif}
header{padding:16px 20px;border-bottom:1px solid var(--grid);display:flex;flex-wrap:wrap;gap:12px;align-items:baseline}
h1{font-size:18px;margin:0 12px 0 0}.muted{color:var(--muted)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;padding:16px 20px}
.kpi{background:var(--card);border-radius:10px;padding:12px}.kpi b{display:block;font-size:22px;margin-top:4px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px;padding:0 20px 24px}
.card{background:var(--card);border-radius:10px;padding:12px}.card h2{font-size:14px;margin:0 0 8px;color:var(--muted);font-weight:600}
canvas{width:100%!important;height:240px!important}
@media(max-width:520px){.grid{grid-template-columns:1fr;padding:0 12px 16px}.kpis{padding:12px}}
</style></head><body>
<header><h1>RL Training Dashboard</h1><span class="muted" id="run"></span><span class="muted" id="updated"></span></header>
<div class="kpis" id="kpis"></div>
<div class="grid">
 <div class="card"><h2>BIRD dev EX, greedy (1,534 questions; checkpoints)</h2><canvas id="c_dev"></canvas></div>
 <div class="card"><h2>Holdout accuracy (198 train questions, T=1, every 10 steps)</h2><canvas id="c_hold"></canvas></div>
 <div class="card"><h2>Train reward and accuracy (from step 50: kept/mixed groups only)</h2><canvas id="c_acc"></canvas></div>
 <div class="card"><h2>Cumulative cost (USD, estimated from tokens x list price)</h2><canvas id="c_cost"></canvas></div>
 <div class="card"><h2>Cost per step (USD)</h2><canvas id="c_cps"></canvas></div>
 <div class="card"><h2>SQL execution errors (fraction)</h2><canvas id="c_err"></canvas></div>
 <div class="card"><h2>Entropy</h2><canvas id="c_ent"></canvas></div>
 <div class="card"><h2>Sampler-learner KL</h2><canvas id="c_kl"></canvas></div>
 <div class="card"><h2>Group outcomes (fraction of groups)</h2><canvas id="c_grp"></canvas></div>
 <div class="card"><h2>Output tokens per rollout</h2><canvas id="c_tok"></canvas></div>
 <div class="card"><h2>Seconds per step</h2><canvas id="c_sec"></canvas></div>
</div>
<script>
const css=k=>getComputedStyle(document.documentElement).getPropertyValue(k).trim();
Chart.defaults.color=css('--muted');Chart.defaults.borderColor=css('--grid');
const charts={};
function line(id,labels,sets,opts={}){
  const ds=sets.map(([label,data,color])=>({label,data,borderColor:css(color),backgroundColor:css(color),pointRadius:labels.length>60?0:2,tension:.2,spanGaps:true}));
  if(charts[id]){charts[id].data.labels=labels;charts[id].data.datasets=ds;charts[id].update('none');return}
  charts[id]=new Chart(document.getElementById(id),{type:'line',data:{labels,datasets:ds},
    options:{animation:false,responsive:true,maintainAspectRatio:false,interaction:{mode:'index',intersect:false},
      plugins:{legend:{display:sets.length>1}},scales:{x:{title:{display:true,text:'step'}},y:opts.y||{}}}});
}
async function refresh(){
  const r=await fetch('/api/metrics');const m=await r.json();
  document.getElementById('run').textContent=m.run+' · '+m.model;
  document.getElementById('updated').textContent='updated '+new Date().toLocaleTimeString();
  const s=m.steps.map(x=>x.step),g=k=>m.steps.map(x=>x[k]);
  const last=m.steps[m.steps.length-1]||{},h=m.holdout[m.holdout.length-1]||{};
  const dv=m.dev[m.dev.length-1]||{};
  const k=[['Step',`${last.step??'-'} / ${m.max_steps??'?'}`],['Dev EX (latest ckpt)',dv.ex!=null?dv.ex.toFixed(1)+'% @ step '+dv.step:'-'],['Holdout (relaxed)',h.relaxed!=null?(100*h.relaxed).toFixed(1)+'%':'-'],
    ['Holdout (strict)',h.strict!=null?(100*h.strict).toFixed(1)+'%':'-'],['Cost so far','$'+m.total_cost.toFixed(2)],
    ['Cost / step (last 10)','$'+m.recent_cost_per_step.toFixed(3)],['Sec / step (last 10)',m.recent_sec.toFixed(0)+' s'],
    ['ETA',m.eta_min!=null?m.eta_min.toFixed(0)+' min':'-'],['Trained episodes / step',(last.episodes??'-')]];
  document.getElementById('kpis').innerHTML=k.map(([a,b])=>`<div class="kpi"><span class="muted">${a}</span><b>${b}</b></div>`).join('');
  line('c_dev',m.dev.map(x=>x.step),[['dev EX %',m.dev.map(x=>x.ex),'--c']]);
  line('c_hold',m.holdout.map(x=>x.step),[['relaxed',m.holdout.map(x=>x.relaxed),'--a'],['strict',m.holdout.map(x=>x.strict),'--b']]);
  line('c_acc',s,[['reward',g('reward'),'--c'],['acc relaxed',g('acc_rel'),'--a'],['acc strict',g('acc_str'),'--b']]);
  line('c_cost',s,[['cumulative $',g('cum_cost'),'--d']]);
  line('c_cps',s,[['$/step',g('cost'),'--d']]);
  line('c_err',s,[['exec error',g('exec_err'),'--e']]);
  line('c_ent',s,[['entropy',g('entropy'),'--a']]);
  line('c_kl',s,[['KL',g('kl'),'--b']]);
  line('c_grp',s,[['mixed',g('mixed'),'--c'],['all wrong',g('all_bad'),'--e'],['all right',g('all_good'),'--a']]);
  line('c_tok',s,[['output tokens',g('out_tok'),'--b']]);
  line('c_sec',s,[['sec/step',g('sec'),'--muted']]);
}
refresh();setInterval(refresh,15000);
</script></body></html>"""


def load(run_dir: Path):
    cfg = {}
    cfg_path = run_dir / "config.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cfg = {}
    model = cfg.get("model_name", "Qwen/Qwen3-8B")
    pre_p, samp_p, train_p = PRICES.get(model, PRICES["Qwen/Qwen3-8B"])
    ds = cfg.get("dataset_builder", {}) if isinstance(cfg.get("dataset_builder"), dict) else {}
    groups = ds.get("batch_size", 32)
    gsize = ds.get("group_size", 8)
    by_step, holdout = {}, {}
    path = run_dir / "metrics.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        st = r.get("step")
        if "env/all/reward/total" in r:
            by_step[st] = r
        rel = next((v for k, v in r.items() if k.startswith("test/") and k.endswith("correct_relaxed")), None)
        strict = next((v for k, v in r.items() if k.startswith("test/") and k.endswith("correct_strict")), None)
        if rel is not None:
            holdout[st] = {"step": st, "relaxed": rel, "strict": strict}
    steps, cum = [], 0.0
    for st in sorted(k for k in by_step if k is not None):
        r = by_step[st]
        ob, ac, ep = r.get("env/all/total_ob_tokens", 0), r.get("env/all/total_ac_tokens", 0), r.get("env/all/total_episodes", 0) or 1
        prompt_tok = ob / ep  # per rollout
        out_tok = ac / ep
        # sampling covers every rollout (groups x group_size), prefill is shared within a group; training only kept episodes
        cost = (groups * prompt_tok * pre_p + groups * gsize * out_tok * samp_p + (ob + ac) * train_p) / 1e6
        cum += cost
        steps.append({"step": st, "reward": r.get("env/all/reward/total"), "acc_rel": r.get("env/all/correct_relaxed"),
                      "acc_str": r.get("env/all/correct_strict"), "exec_err": r.get("env/all/exec_error"),
                      "out_tok": r.get("env/all/output_tokens"), "entropy": r.get("optim/entropy"),
                      "kl": r.get("optim/kl_sample_train_v2"), "mixed": r.get("env/all/by_group/frac_mixed"),
                      "all_bad": r.get("env/all/by_group/frac_all_bad"), "all_good": r.get("env/all/by_group/frac_all_good"),
                      "sec": r.get("time/total"), "episodes": r.get("env/all/total_episodes"),
                      "cost": round(cost, 4), "cum_cost": round(cum, 3)})
    recent = steps[-10:]
    rc = sum(x["cost"] for x in recent) / len(recent) if recent else 0.0
    rs = sum(x["sec"] or 0 for x in recent) / len(recent) if recent else 0.0
    max_steps = cfg.get("max_steps")
    eta = (max_steps - 1 - steps[-1]["step"]) * rs / 60 if steps and max_steps else None
    dev = []
    dev_path = run_dir / "dev_evals.jsonl"
    for line in dev_path.read_text(encoding="utf-8").splitlines() if dev_path.exists() else []:
        try:
            dev.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    dev.sort(key=lambda r: r["step"])
    return {"dev": dev, "run": run_dir.name, "model": model, "max_steps": max_steps, "steps": steps,
            "holdout": [holdout[k] for k in sorted(k for k in holdout if k is not None)],
            "total_cost": cum, "recent_cost_per_step": rc, "recent_sec": rs, "eta_min": eta}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run_dir")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args()
    run_dir = Path(args.run_dir)

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/api/metrics"):
                body, ctype = json.dumps(load(run_dir)).encode(), "application/json"
            else:
                body, ctype = PAGE.encode(), "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    print(f"dashboard for {run_dir} on http://localhost:{args.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), H).serve_forever()


if __name__ == "__main__":
    main()
