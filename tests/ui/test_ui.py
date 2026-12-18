"""Real-browser UI tests (optional: needs Node.js + a Chromium; skipped otherwise).

Setup (Linux):    cd ui_tests && npm install
Setup (Windows):  cd ui_tests ; npm install --omit=optional ; $env:CHROME_PATH="C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
Any machine:      set LUMENEST_UI_NODE_MODULES to a folder containing puppeteer-core (and @sparticuz/chromium unless CHROME_PATH is set)
"""
import json, os, shutil, subprocess
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NM = os.environ.get("LUMENEST_UI_NODE_MODULES") or os.path.join(ROOT, "ui_tests", "node_modules")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
@pytest.mark.skipif(not os.path.isdir(os.path.join(NM, "puppeteer-core")), reason="puppeteer-core not installed (cd ui_tests && npm install)")
def test_dashboard_in_a_real_browser(tmp_path):
    env = dict(os.environ, LUMENEST_UI_NODE_MODULES=NM, RESULTS_JSON=str(tmp_path / "r.json"), SCREENSHOT_DIR=str(tmp_path / "shots"))
    r = subprocess.run(["node", os.path.join(ROOT, "ui_tests", "run_ui_tests.mjs")], env=env, capture_output=True, text=True, timeout=400)
    res = json.load(open(tmp_path / "r.json")) if (tmp_path / "r.json").exists() else {}
    assert r.returncode == 0 and res.get("failed") == 0, r.stdout[-3000:] + r.stderr[-1000:]
    assert res["total"] >= 16 and len(os.listdir(tmp_path / "shots")) >= 8
