import subprocess
import sys


def test_pages_beside_the_valuation_models_do_not_load_them():
    """Graham, the ratios and the Graham comparison share helpers through their own small modules, never through
    a valuation model's file: loading them loads no model (and the new model can use their helpers without a cycle)."""
    code = ("import sys\n"
            "import draupnir.services.graham, draupnir.services.ratios, draupnir.services.financial_summary\n"
            "print(sorted(m for m in sys.modules if m.startswith('draupnir.services.valuation')))")
    loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert loaded == "[]"
