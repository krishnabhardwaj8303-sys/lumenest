import json, os, re, shutil, subprocess, sys, pytest
from helpers import make_service, ROOT
from lumenest.types import DataSource
from lumenest_app import APP_VERSION
from lumenest_app.service import LumenestService

def test_info_and_selfcheck_over_http(web):
    s, c, _ = web
    st, i, _ = c.get("/api/system/info"); assert st == 200 and i["app_version"] == APP_VERSION == "1.0.0" and i["source"] == "SIMULATED" and "/system" in i["extensions"] and "uncalibrated_relative" in i["profiles"]
    st, r, _ = c.get("/api/system/selfcheck"); assert st == 200 and r["status"] == "PASS" and {x["name"] for x in r["checks"]} >= {"data folder writable", "SIMULATED/REAL isolation", "Phase-3 core unchanged"}
    assert c.get("/api/system/nothing")[0] == 404

def test_selfcheck_on_a_real_backend_labels_the_real_source(realweb):
    s, c, _ = realweb
    r = c.get("/api/system/selfcheck")[1]; assert r["status"] in ("PASS", "WARN") and [x for x in r["checks"] if x["name"] == "simulator banner consistent"][0]["detail"].startswith("source=REAL simulated flag=False")

def test_selfcheck_detects_a_modified_phase3_file(tmp_path):
    root = tmp_path / "proj"; (root / "config").mkdir(parents=True); shutil.copytree(os.path.join(ROOT, "config", "profiles"), root / "config" / "profiles")
    (root / "tests" / "regression").mkdir(parents=True); (root / "core_python" / "lumenest").mkdir(parents=True)
    (root / "core_python" / "lumenest" / "types.py").write_text("x = 1\n")
    json.dump({"phase3_files": {"core_python/lumenest/types.py": "0" * 64}}, open(root / "tests" / "regression" / "baseline_manifest.json", "w"))
    s = LumenestService(str(root), DataSource.SIMULATED, "internal", data_root=str(tmp_path / "d"), settings_path=str(tmp_path / "s.json"), seed=1)
    r = [e for e in s.extensions if e.prefix == "/system"][0].selfcheck()
    bad = [x for x in r["checks"] if x["name"] == "Phase-3 core unchanged"][0]
    assert r["status"] == "FAIL" and bad["status"] == "FAIL" and "types.py" in bad["detail"]

def test_selfcheck_without_manifest_only_warns(tmp_path):
    root = tmp_path / "proj"; (root / "config").mkdir(parents=True); shutil.copytree(os.path.join(ROOT, "config", "profiles"), root / "config" / "profiles")
    s = LumenestService(str(root), DataSource.SIMULATED, "internal", data_root=str(tmp_path / "d"), settings_path=str(tmp_path / "s.json"), seed=1)
    r = [e for e in s.extensions if e.prefix == "/system"][0].selfcheck(); assert r["status"] == "WARN"

def run(*a, **k): return subprocess.run(list(a), capture_output=True, text=True, timeout=60, cwd=ROOT, **k)

def test_cli_selfcheck_exit_code_and_output(tmp_path):
    r = run(sys.executable, "run_dashboard.py", "--selfcheck", "--port", "0", "--data-dir", str(tmp_path), "--settings", str(tmp_path / "s.json"))
    assert r.returncode == 0 and "SELF-CHECK: PASS" in r.stdout

@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_shell_launcher_passes_arguments_through(tmp_path):
    r = run("bash", "scripts/start_dashboard.sh", "--selfcheck", "--port", "0", "--data-dir", str(tmp_path), "--settings", str(tmp_path / "s.json"))
    assert r.returncode == 0 and "SELF-CHECK" in r.stdout

def test_launch_scripts_reference_files_that_exist_and_are_marked_honestly():
    for f in sorted(os.listdir(os.path.join(ROOT, "scripts"))):
        if not f.endswith((".ps1", ".sh")): continue
        t = open(os.path.join(ROOT, "scripts", f)).read()
        for ref in re.findall(r"\b(run_dashboard\.py|run_analysis\.py|requirements\.txt)\b", t):
            assert os.path.exists(os.path.join(ROOT, ref)), (f, ref)
    hw = open(os.path.join(ROOT, "scripts", "start_hardware.ps1")).read(); assert "UNTESTED ON HARDWARE" in hw and "--source real" in hw
    assert "UNTESTED on Windows" in open(os.path.join(ROOT, "scripts", "install.ps1")).read()

def test_documentation_mentions_the_current_version_and_key_files():
    rd = open(os.path.join(ROOT, "README.md")).read(); assert APP_VERSION in rd
    for f in ("API_REFERENCE.md", "HARDWARE_CONNECTION.md", "TROUBLESHOOTING.md", "HARDWARE_INTEGRATION_CHECKLIST.md", "INSTALL_WINDOWS.md"):
        assert os.path.exists(os.path.join(ROOT, "docs", f)), f

def _sc(s): return [e for e in s.extensions if e.prefix == "/system"][0].selfcheck()
def _by(r, name): return [x for x in r["checks"] if x["name"] == name][0]

def test_selfcheck_fails_when_source_isolation_is_broken(tmp_path, monkeypatch):
    import lumenest_app.system_api as sa
    s = make_service(tmp_path); monkeypatch.setattr(sa, "read_dataset", lambda p, e: [{"x": 1}])             # a loader that no longer refuses the other source
    r = _sc(s); assert r["status"] == "FAIL" and _by(r, "SIMULATED/REAL isolation")["status"] == "FAIL"

def test_selfcheck_fails_when_a_frozen_file_is_missing(tmp_path):
    root = tmp_path / "proj"; (root / "config").mkdir(parents=True); shutil.copytree(os.path.join(ROOT, "config", "profiles"), root / "config" / "profiles")
    (root / "tests" / "regression").mkdir(parents=True)
    json.dump({"phase3_files": {"core_python/lumenest/gone.py": "0" * 64}}, open(root / "tests" / "regression" / "baseline_manifest.json", "w"))
    s = LumenestService(str(root), DataSource.SIMULATED, "internal", data_root=str(tmp_path / "d"), settings_path=str(tmp_path / "s.json"), seed=1)
    r = _sc(s); assert _by(r, "Phase-3 core unchanged")["status"] == "FAIL" and "gone.py" in _by(r, "Phase-3 core unchanged")["detail"]

def test_selfcheck_fails_on_banner_mismatch_and_missing_profiles(tmp_path, monkeypatch):
    s = make_service(tmp_path); real_state = s.state
    monkeypatch.setattr(s, "state", lambda: dict(real_state(), simulated=False))                             # a SIMULATED backend that claims not to be simulated
    assert _by(_sc(s), "simulator banner consistent")["status"] == "FAIL"
    monkeypatch.undo(); monkeypatch.setattr(s.store, "ids", lambda: [])
    r = _sc(s); assert _by(r, "calibration profiles loaded")["status"] == "FAIL" and r["status"] == "FAIL"

def test_info_reports_the_real_source_of_a_real_backend(tmp_path):
    s = make_service(tmp_path, DataSource.REAL, "external")
    i = [e for e in s.extensions if e.prefix == "/system"][0].info(); assert i["source"] == "REAL" and i["data_folder"] == "data/real" and i["mode"] == "external-feed"
