"""Keeps the eval runnable: the rule-based baseline must still score what we report."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("run_eval", Path(__file__).resolve().parents[2] / "eval" / "run_eval.py")
run_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_eval)


def test_baseline_eval():
    res = run_eval.run(run_eval.LLMClient(api_key=""), "baseline")
    assert res["total"] == 20 and res["matched"] == 16
    missed = {r["id"] for r in res["rows"] if not r["ok"]}
    assert missed == {11, 12, 13, 18}  # all free-text cases: the reason an LLM is worth it
