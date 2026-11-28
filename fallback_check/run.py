"""Replay an agent's test set on its model and on the fallback, then recommend a limit behavior.

  python3 -m fallback_check.run agents/hr-urlaub agents/contract-renewal \
      --base-url http://127.0.0.1:8823/v1 --primary gpt-oss-120b --fallback gpt-oss-20b \
      --judge llama-3.3-70b --out results/run.json

Against Langdock's Completion API: --base-url https://api.langdock.com/openai/eu/v1
--key-env LANGDOCK_API_KEY --primary gpt-6.2-sol --fallback gpt-6-luna (ids from /v1/models).
"""
import argparse
import csv
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import graders
from .backends import BackendError, Cache, LangdockAgentBackend, NeuronBudget, OpenAICompatBackend
from .decide import decide

REQUIRED_COLUMNS = {"prompt"}


def load_agent(folder):
    folder = Path(folder)
    cfg_path = folder / "agent.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {"name": folder.name}
    system = cfg.get("instructions", "")
    if cfg.get("knowledge"):
        system += "\n\n" + (folder / cfg["knowledge"]).read_text(encoding="utf-8")
    cases = load_cases(folder / "cases.csv")
    return {"slug": folder.name, "config": cfg, "system": system, "cases": cases}


def load_cases(path):
    """Read a Langdock Agent Evals style CSV. Extra columns id, critical and source are optional."""
    if not path.exists():
        raise SystemExit(f"{path} not found. Export the test set from the agent's Evals tab as CSV.")
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise SystemExit(f"{path} has no cases.")
    missing = REQUIRED_COLUMNS - set(rows[0].keys())
    if missing:
        raise SystemExit(f"{path} lacks column(s): {', '.join(sorted(missing))}")
    cases = []
    for i, r in enumerate(rows, 1):
        if not (r.get("prompt") or "").strip():
            raise SystemExit(f"{path}, row {i + 1}: empty prompt")
        cases.append({
            "id": (r.get("id") or f"case-{i:02d}").strip(),
            "prompt": r["prompt"].strip(),
            "reference_answer": (r.get("reference_answer") or "").strip(),
            "must_contain": r.get("must_contain", ""),
            "must_not_contain": r.get("must_not_contain", ""),
            "expected_tools": r.get("expected_tools", ""),
            "critical": (r.get("critical") or "").strip().lower() in ("true", "1", "yes", "ja"),
            "source": (r.get("source") or "").strip(),
        })
    if len(cases) > 50:
        print(f"note: {path} has {len(cases)} cases; Langdock allows 50 per test set", file=sys.stderr)
    return cases


class Runner:
    def __init__(self, backend, judge_backend, judge_model, temperature=0.3):
        self.backend = backend
        self.judge_backend = judge_backend
        self.judge_model = judge_model
        self.temperature = temperature

    def attempt(self, agent, case, model, repeat):
        reply = self.backend.complete(model, agent["system"], case["prompt"],
                                      temperature=self.temperature, repeat=repeat)
        checks = [
            graders.keyword_check(reply.text, case["must_contain"], case["must_not_contain"]),
            graders.tool_check(reply.tools, case["expected_tools"]),
        ]
        if case["reference_answer"]:
            raw = self.judge_backend.complete(
                self.judge_model, graders.JUDGE_SYSTEM,
                graders.judge_prompt(case["prompt"], case["reference_answer"], reply.text),
                temperature=0.0, max_tokens=400)
            checks.append(graders.parse_judge(raw.text))
        checks = [c for c in checks if c]
        return {"repeat": repeat, "verdict": graders.combine(checks), "answer": reply.text,
                "checks": checks, "input_tokens": reply.input_tokens, "output_tokens": reply.output_tokens}


def strict(attempts):
    """A user gets one answer, not a vote. So a model fails a case if any of its answers fails.

    The first version took the majority of three runs. That hid a fallback that gave a
    misleading answer one time in three. Grader noise is handled by the owner's audit of
    the few disagreeing answers instead (see apply_audit).
    """
    votes = {a["verdict"] for a in attempts}
    if "fail" in votes:
        return "fail"
    if "unsure" in votes:
        return "unsure"
    return "pass"


def load_audit(folder):
    """Owner's confirmed verdicts: audit.csv with case_id, side, repeat, verdict, note."""
    path = Path(folder) / "audit.csv"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {(r["case_id"], r["side"], int(r["repeat"])): r for r in csv.DictReader(f)}


def apply_audit(details, audit):
    for d in details:
        for side in ("primary", "fallback"):
            for a in d[side]["attempts"]:
                row = audit.get((d["id"], side, a["repeat"]))
                if row:
                    a["machine_verdict"] = a["verdict"]
                    a["verdict"] = row["verdict"].strip().lower()
                    a["audit_note"] = row.get("note", "")
            d[side]["verdict"] = strict(d[side]["attempts"])


def run_agent(runner, agent, primary, fallback, repeats, workers, rerun="all"):
    cases = agent["cases"]
    jobs = [(c, m, 0) for c in cases for m in (primary, fallback)]
    results = {c["id"]: {primary: [], fallback: []} for c in cases}

    def go(job):
        case, model, rep = job
        return case["id"], model, runner.attempt(agent, case, model, rep)

    def execute(batch):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for cid, model, att in pool.map(go, batch):
                results[cid][model].append(att)

    execute(jobs)
    # rerun="all" (default) runs every case 1 + repeats times on both models. The first
    # version re-ran only cases where the first answers disagreed. That cannot see a
    # fallback that is wrong one time in three on a case whose first answer happened to be
    # right, which is exactly the error the tool exists to catch (independent review, 28 Nov).
    # rerun="disagreements" keeps the cheap mode for quick checks.
    for rep in range(1, repeats + 1):
        if rerun == "all":
            batch = cases
        else:
            batch = [c for c in cases
                     if strict(results[c["id"]][primary]) != strict(results[c["id"]][fallback])
                     or "unsure" in (strict(results[c["id"]][primary]), strict(results[c["id"]][fallback]))
                     or len(results[c["id"]][primary]) > 1]
        if not batch:
            break
        execute([(c, m, rep) for c in batch for m in (primary, fallback)])

    details = []
    for c in cases:
        p_att, f_att = results[c["id"]][primary], results[c["id"]][fallback]
        details.append({**c, "primary": {"verdict": strict(p_att), "attempts": p_att},
                        "fallback": {"verdict": strict(f_att), "attempts": f_att},
                        "flaky": len({a["verdict"] for a in p_att}) > 1 or len({a["verdict"] for a in f_att}) > 1})
    return details


def to_pairs(details):
    return [{"id": d["id"], "primary": d["primary"]["verdict"], "fallback": d["fallback"]["verdict"],
             "critical": d["critical"]} for d in details]


def needs_review(d):
    """Answers the owner should read: every attempt on a case where the two models disagree."""
    return d["primary"]["verdict"] != d["fallback"]["verdict"]


def token_totals(details, side):
    first = [d[side]["attempts"][0] for d in details]
    n = len(first) or 1
    return {"input_per_case": sum(a["input_tokens"] for a in first) / n,
            "output_per_case": sum(a["output_tokens"] for a in first) / n}


def cost_per_1000(tokens, price):
    if not price:
        return None
    return 1000 * (tokens["input_per_case"] * price[0] + tokens["output_per_case"] * price[1]) / 1e6


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("agents", nargs="+", help="agent folders with cases.csv (and agent.json for the completion backend)")
    ap.add_argument("--backend", choices=["completion", "langdock-agent"], default="completion")
    ap.add_argument("--base-url", default="http://127.0.0.1:8823/v1")
    ap.add_argument("--key-env", default=None, help="environment variable that holds the API key")
    ap.add_argument("--agent-id", default=None, help="Langdock agent id (langdock-agent backend, one folder)")
    ap.add_argument("--primary", default=None)
    ap.add_argument("--fallback", required=True)
    ap.add_argument("--judge", required=True)
    ap.add_argument("--tolerance", type=float, default=0.10)
    ap.add_argument("--repeats", type=int, default=2, help="extra runs per case on both models")
    ap.add_argument("--rerun", choices=["all", "disagreements"], default="all",
                    help="repeat every case (default) or only cases where the first answers disagree (cheap, misses rare errors)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--neuron-budget", type=float, default=0, help="stop local Workers AI runs after this many neurons")
    ap.add_argument("--prices", default=None, help="JSON {model: [input, output] per 1M tokens, '_currency': 'EUR'}")
    ap.add_argument("--cache", default=".cache/calls")
    ap.add_argument("--out", default="results/run.json")
    args = ap.parse_args(argv)

    key = os.environ.get(args.key_env) if args.key_env else None
    if args.key_env and not key:
        raise SystemExit(f"set {args.key_env} first")
    cache = Cache(args.cache)
    budget = NeuronBudget(args.neuron_budget) if args.neuron_budget else None
    completion = OpenAICompatBackend(args.base_url, key, cache, budget)
    if args.backend == "langdock-agent":
        if len(args.agents) != 1 or not args.agent_id:
            raise SystemExit("langdock-agent needs exactly one folder and --agent-id")
        backend = LangdockAgentBackend(key, args.agent_id, cache=cache)
        primary = args.primary or backend.primary_model
    else:
        backend = completion
        primary = args.primary
        if not primary:
            raise SystemExit("--primary is required for the completion backend")
    if primary == args.fallback:
        raise SystemExit("primary and fallback are the same model")
    prices = json.loads(Path(args.prices).read_text()) if args.prices else {}

    runner = Runner(backend, completion, args.judge)
    report = {"created": time.strftime("%Y-%m-%d %H:%M"), "primary": primary, "fallback": args.fallback,
              "judge": args.judge, "tolerance": args.tolerance, "repeats": args.repeats, "rerun": args.rerun,
              "backend": args.backend, "base_url": args.base_url, "currency": prices.get("_currency"),
              "agents": []}
    for folder in args.agents:
        agent = load_agent(folder)
        t0 = time.time()
        try:
            details = run_agent(runner, agent, primary, args.fallback, args.repeats, args.workers, args.rerun)
        except BackendError as e:
            raise SystemExit(f"{agent['slug']}: {e}")
        audit = load_audit(folder)
        apply_audit(details, audit)
        for d in details:
            d["needs_review"] = needs_review(d)
            d["reviewed"] = all((d["id"], side, a["repeat"]) in audit
                                for side in ("primary", "fallback") for a in d[side]["attempts"])
        decision = decide(to_pairs(details), args.tolerance)
        unreviewed = [d["id"] for d in details if d["needs_review"] and not d["reviewed"]]
        if unreviewed:
            decision["notes"].append("not yet confirmed by the owner: " + ", ".join(unreviewed))
        tp, tf = token_totals(details, "primary"), token_totals(details, "fallback")
        report["agents"].append({
            "slug": agent["slug"], "name": agent["config"].get("name", agent["slug"]),
            "description": agent["config"].get("description", ""),
            "decision": decision, "cases": details,
            "tokens": {"primary": tp, "fallback": tf},
            "cost_per_1000": {"primary": cost_per_1000(tp, prices.get(primary)),
                              "fallback": cost_per_1000(tf, prices.get(args.fallback))},
            "seconds": round(time.time() - t0, 1),
        })
        d = decision
        print(f"{agent['slug']:<20} {d['verdict'].upper():<8} primary {d['primary_pass_rate']:.0%}  "
              f"fallback {d['fallback_pass_rate']:.0%}  breaks {len(d['regressions'])}/{d['n_graded']}  "
              + (f"(add cases: {d['cases_needed']})" if d.get("cases_needed") else ""))
    if budget:
        report["neurons_used"] = round(budget.used, 1)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
