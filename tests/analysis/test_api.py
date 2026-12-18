"""Dashboard REST endpoints for the analysis pipelines."""
import os, pytest
from lumenest_analysis.studyio import write_study

def demo(c): return c.post("/api/analysis/demo", {"seed": 1})

def test_demo_datasets_and_run_all_three(web):
    s, c, _ = web
    st, b, _ = demo(c); assert st == 200 and b["source"] == "SIMULATED" and len(b["created"]) == 4
    st, b, _ = c.get("/api/analysis/datasets"); assert st == 200 and {x["kind"] for x in b["studies"]} == {"e1", "e2", "e3_device", "e3_reference"}
    st, r1, _ = c.post("/api/analysis/run", {"kind": "e1", "dataset": "sim_e1_demo.csv"}); assert st == 200 and r1["report"]["source"] == "SIMULATED"
    assert r1["report"]["result"]["verdict_scope"] == "SIMULATED_ONLY" and r1["report"]["result"]["claim"]["physical_units_allowed"] is False
    st, r2, _ = c.post("/api/analysis/run", {"kind": "e2", "dataset": "sim_e2_demo.csv"}); assert st == 200 and r2["report"]["result"]["verdict"] == "COMPLETE"
    st, r3, _ = c.post("/api/analysis/run", {"kind": "e3", "dataset": "sim_e3_device_demo.csv", "reference": "sim_e3_reference_demo.csv", "params": {"threshold": 60}})
    assert st == 200 and r3["report"]["result"]["confusion_matrix"]["labels"] == ["PASS", "FAIL", "NO_DECISION"]
    st, b, _ = c.get("/api/analysis/reports"); assert len(b["reports"]) == 3 and b["source"] == "SIMULATED"

def test_exports_json_csv_md(web):
    s, c, _ = web; demo(c)
    rid = c.post("/api/analysis/run", {"kind": "e1", "dataset": "sim_e1_demo.csv"})[1]["report_id"]
    st, body, r = c.get("/api/analysis/reports/%s/export.csv" % rid); assert st == 200 and body.startswith(b"# source=SIMULATED") and "attachment" in r.getheader("Content-Disposition")
    st, body, r = c.get("/api/analysis/reports/%s/export.json" % rid); assert st == 200 and body["report_id"] == rid
    st, body, r = c.get("/api/analysis/reports/%s/export.md" % rid); assert st == 200 and b"SIMULATED" in body
    st, body, _ = c.get("/api/analysis/reports/%s" % rid); assert st == 200 and body["kind"] == "E1"

def test_bad_requests(web):
    s, c, _ = web; demo(c)
    assert c.post("/api/analysis/run", {"kind": "e9", "dataset": "x.csv"})[0] == 400
    assert c.post("/api/analysis/run", {"kind": "e1", "dataset": "../../etc/passwd"})[0] == 400
    assert c.post("/api/analysis/run", {"kind": "e1", "dataset": "sim_e1_nothere.csv"})[0] == 404
    st, b, _ = c.post("/api/analysis/run", {"kind": "e1", "dataset": "sim_e2_demo.csv"}); assert st == 400 and b["error"]["code"] == "bad_request"
    assert c.post("/api/analysis/run", {"kind": "e3", "dataset": "sim_e3_device_demo.csv", "reference": "sim_e3_reference_demo.csv", "params": {"threshold": 0}})[0] == 400
    assert c.post("/api/analysis/run", {"kind": "e3", "dataset": "sim_e3_device_demo.csv", "reference": "sim_e1_demo.csv", "params": {"threshold": 5}})[0] == 400
    assert c.post("/api/analysis/run", {"kind": "e1", "dataset": "sim_e1_demo.csv", "params": {"degree": "two"}})[0] == 400
    assert c.get("/api/analysis/reports/sim_e1_20260101_000000_abcdef01")[0] == 400 or c.get("/api/analysis/reports/sim_e1_20260101_000000_abcdef01")[0] == 404
    assert c.get("/api/analysis/nothing")[0] == 404 and c.call("DELETE", "/api/analysis/datasets")[0] in (405, 501)
    assert c.get("/api/analysis/reports/../../../etc/passwd")[0] in (400, 404)

def test_corrupt_study_file_gives_clean_error(web):
    s, c, _ = web; demo(c)
    p = os.path.join(s.recorder.dir, "studies", "sim_e1_demo.csv"); open(p, "w").write("# source=SIMULATED\nsource,level_id,x\nSIMULATED,1,2\n")
    st, b, _ = c.post("/api/analysis/run", {"kind": "e1", "dataset": "sim_e1_demo.csv"}); assert st == 400 and "missing column" in b["error"]["message"]
    open(p, "w").write("# source=SIMULATED\nlevel_id,x\n1,2\n")
    st, b, _ = c.post("/api/analysis/run", {"kind": "e1", "dataset": "sim_e1_demo.csv"}); assert st == 400 and str(s.recorder.dir) not in b["error"]["message"]

def test_commit_endpoint(web):
    s, c, _ = web; demo(c)
    st, b, _ = c.post("/api/analysis/commit", {"dataset": "sim_e3_device_demo.csv"}); assert st == 200 and len(b["sha256"]) == 64
    assert c.post("/api/analysis/commit", {"dataset": "sim_e1_demo.csv"})[0] == 400
    ds = c.get("/api/analysis/datasets")[1]["studies"]; assert [x for x in ds if x["kind"] == "e3_device"][0]["committed"] is True

def test_real_backend_cannot_create_demo_data_and_never_sees_simulated_files(realweb, tmp_path):
    s, c, _ = realweb
    st, b, _ = demo(c); assert st == 409 and b["error"]["code"] == "source_mismatch"
    assert c.get("/api/analysis/datasets")[1] == {"source": "REAL", "studies": [], "folder": "real/studies"}
    sim_dir = os.path.join(os.path.dirname(s.recorder.dir), "simulated", "studies"); os.makedirs(sim_dir)
    from lumenest_analysis import synth; synth.make_e1(os.path.join(sim_dir, "sim_e1_x.csv"))
    assert c.get("/api/analysis/datasets")[1]["studies"] == []
    assert c.post("/api/analysis/run", {"kind": "e1", "dataset": "sim_e1_x.csv"})[0] == 404       # not reachable at all
    assert c.get("/api/analysis/reports")[1] == {"source": "REAL", "reports": []}

def test_real_backend_real_file_with_no_reference_metadata_is_relative_only(realweb):
    s, c, _ = realweb
    d = os.path.join(s.recorder.dir, "studies"); p = os.path.join(d, "real_e1_fixture.csv")
    rows = [dict(source="REAL", level_id="L%d" % i, rel_response=i * 2.0, reference=i, valid=1) for i in range(1, 9) for _ in range(3)]
    write_study(p, "REAL", ["source", "level_id", "rel_response", "reference", "valid"], rows, {"note": "unit-test fixture, not a measurement"})
    st, b, _ = c.post("/api/analysis/run", {"kind": "e1", "dataset": "real_e1_fixture.csv"})
    res = b["report"]["result"]; assert st == 200 and b["report"]["source"] == "REAL" and res["verdict"] == "NO_REFERENCE" and not res["claim"]["physical_units_allowed"]
    assert b["report_id"].startswith("real_e1_") and "/real/reports" in os.path.join(s.recorder.dir, "reports").replace(os.sep, "/")

def test_phase4_endpoints_unaffected(web):
    s, c, _ = web; s.step(3)
    assert c.get("/api/state")[0] == 200 and c.get("/api/profiles")[0] == 200 and c.get("/api/nothing")[0] == 404
