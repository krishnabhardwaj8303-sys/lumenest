"""Real vs simulated isolation, report export, CLI."""
import csv, json, os, subprocess, sys, pytest
from lumenest_analysis import e1, e2, e3, report, synth
from lumenest_analysis.studyio import StudyError, load_study, write_study, parse_source
from helpers import ROOT

def sim_e1(tmp_path):
    return synth.make_e1(str(tmp_path / "simulated" / "sim_e1_a.csv"), 1)

def test_loading_a_simulated_file_as_real_is_refused(tmp_path):
    p = sim_e1(tmp_path)
    with pytest.raises(StudyError): load_study(p, "REAL")

def test_real_named_file_in_simulated_folder_is_refused(tmp_path):
    p = sim_e1(tmp_path); bad = str(tmp_path / "simulated" / "real_e1_a.csv"); open(bad, "w").write(open(p).read())
    with pytest.raises(StudyError): load_study(bad, "SIMULATED")
    with pytest.raises(StudyError): load_study(bad, "REAL")                  # lives in a 'simulated' folder

def test_row_with_other_source_inside_a_file_is_refused(tmp_path):
    p = sim_e1(tmp_path); lines = open(p).read().splitlines(); lines[3] = lines[3].replace("SIMULATED", "REAL", 1)
    open(p, "w").write("\n".join(lines) + "\n")
    with pytest.raises(StudyError, match="mixed"): load_study(p, "SIMULATED")

def test_missing_source_header_is_refused(tmp_path):
    p = sim_e1(tmp_path); open(p, "w").write("".join(open(p).readlines()[1:]))
    with pytest.raises(StudyError, match="missing source header"): load_study(p, "SIMULATED")

def test_meta_sidecar_source_must_match(tmp_path):
    p = sim_e1(tmp_path); mp = p[:-4] + ".meta.json"; m = json.load(open(mp)); m["source"] = "REAL"; json.dump(m, open(mp, "w"))
    with pytest.raises(StudyError, match="meta file says"): load_study(p, "SIMULATED")

def test_source_argument_is_mandatory_and_validated(tmp_path):
    p = sim_e1(tmp_path)
    with pytest.raises(TypeError): load_study(p)
    with pytest.raises(StudyError): parse_source("hardware")

def test_generator_refuses_to_write_real(tmp_path):
    with pytest.raises(StudyError): synth._guard("REAL")
    synth._guard("SIMULATED")
    # every generator writes through write_study(SIM, ...): a REAL-named target is refused by the dataset layer
    with pytest.raises(Exception): synth.make_e1(str(tmp_path / "real" / "real_e1_x.csv"), 1)
    assert not os.path.exists(tmp_path / "real")

def test_simulated_files_cannot_be_written_into_the_real_folder(tmp_path):
    with pytest.raises(Exception): write_study(str(tmp_path / "real" / "sim_e1_x.csv"), "SIMULATED", ["source"], [])
    with pytest.raises(Exception): write_study(str(tmp_path / "simulated" / "real_e1_x.csv"), "REAL", ["source"], [])

def test_report_source_must_match_result_source(tmp_path):
    rows, meta = load_study(sim_e1(tmp_path), "SIMULATED"); res = e1.run_e1(rows, meta, "SIMULATED")
    with pytest.raises(StudyError): report.envelope("E1", "REAL", res, {}, {})

def test_report_save_load_and_cross_source_refusal(tmp_path):
    rows, meta = load_study(sim_e1(tmp_path), "SIMULATED"); res = e1.run_e1(rows, meta, "SIMULATED")
    rep = report.envelope("E1", "SIMULATED", res, {"x.csv": "ab" * 32}, res["config"]); paths = report.save_report(rep, str(tmp_path))
    assert all(os.path.exists(p) for p in paths.values()) and "simulated" in paths["json"] and os.path.basename(paths["json"]).startswith("sim_e1_")
    assert report.load_report(str(tmp_path), rep["report_id"], "SIMULATED")["source"] == "SIMULATED"
    with pytest.raises(StudyError): report.load_report(str(tmp_path), rep["report_id"], "REAL")
    assert report.list_reports(str(tmp_path), "REAL") == []
    assert [r["report_id"] for r in report.list_reports(str(tmp_path), "SIMULATED")] == [rep["report_id"]]

def test_report_ids_and_paths_resist_traversal(tmp_path):
    for bad in ("../../etc/passwd", "sim_e1_x", "sim_e1_20260101_000000_zzzzzzzz", "real_e1_20260101_000000_abcdef01/../x"):
        with pytest.raises(StudyError): report.load_report(str(tmp_path), bad, "SIMULATED")

def test_csv_export_has_source_header_and_one_row_per_level(tmp_path):
    rows, meta = load_study(sim_e1(tmp_path), "SIMULATED"); res = e1.run_e1(rows, meta, "SIMULATED")
    paths = report.save_report(report.envelope("E1", "SIMULATED", res, {}, {}), str(tmp_path))
    lines = open(paths["csv"]).read().splitlines(); assert lines[0] == "# source=SIMULATED"
    body = list(csv.DictReader(lines[1:])); assert len(body) == res["n_levels"] and {r["source"] for r in body} == {"SIMULATED"}

def test_markdown_states_source_verdict_and_disclaimer(tmp_path):
    rows, meta = load_study(sim_e1(tmp_path), "SIMULATED"); res = e1.run_e1(rows, meta, "SIMULATED")
    md = report.to_markdown(report.envelope("E1", "SIMULATED", res, {}, {}))
    assert "SIMULATED" in md and "NOT a measurement" in md and res["verdict"] in md

def test_all_three_kinds_export(tmp_path):
    d = str(tmp_path / "simulated"); files = synth.make_demo_studies(d, 2)
    r1 = e1.run_e1(*load_study(files["e1"], "SIMULATED"), "SIMULATED"); r2 = e2.run_e2(*load_study(files["e2"], "SIMULATED"), "SIMULATED")
    r3 = e3.run_e3(files["e3_device"], files["e3_reference"], "SIMULATED", e3.E3Config(threshold=60))
    for k, r in (("E1", r1), ("E2", r2), ("E3", r3)):
        p = report.save_report(report.envelope(k, "SIMULATED", r, {}, {}), str(tmp_path)); assert os.path.getsize(p["csv"]) > 50 and "json" in p

def test_cli_demo_then_runs_all_pipelines(tmp_path):
    env = dict(os.environ); run = lambda *a: subprocess.run([sys.executable, os.path.join(ROOT, "run_analysis.py"), "--data-dir", str(tmp_path)] + list(a), capture_output=True, text=True, env=env)
    r = run("demo"); assert r.returncode == 0, r.stderr
    st = str(tmp_path / "simulated" / "studies")
    assert run("e1", st + "/sim_e1_demo.csv", "--source", "simulated").returncode == 0
    assert run("e2", st + "/sim_e2_demo.csv", "--source", "simulated").returncode == 0
    r = run("e3", st + "/sim_e3_device_demo.csv", st + "/sim_e3_reference_demo.csv", "--source", "simulated", "--threshold", "60"); assert r.returncode == 0 and "AGREEMENT" in r.stdout
    bad = run("e1", st + "/sim_e1_demo.csv", "--source", "real"); assert bad.returncode == 2 and "ERROR" in bad.stderr

def _planted(tmp_path, file_id, body_source):
    d = tmp_path / "simulated" / "reports"; d.mkdir(parents=True, exist_ok=True)
    json.dump({"report_id": file_id, "kind": "E1", "source": body_source, "created_utc": "x", "result": {}}, open(d / (file_id + ".json"), "w"))

def test_report_with_real_id_inside_simulated_folder_is_refused(tmp_path):
    _planted(tmp_path, "real_e1_20260101_000000_abcdef01", "SIMULATED")          # consistent body, wrong id/folder
    with pytest.raises(StudyError): report.load_report(str(tmp_path), "real_e1_20260101_000000_abcdef01", "SIMULATED")

def test_report_whose_body_disagrees_with_its_folder_is_refused_and_not_listed(tmp_path):
    _planted(tmp_path, "sim_e1_20260101_000000_abcdef02", "REAL")                # a REAL report smuggled into the simulated folder
    with pytest.raises(StudyError): report.load_report(str(tmp_path), "sim_e1_20260101_000000_abcdef02", "SIMULATED")
    assert report.list_reports(str(tmp_path), "SIMULATED") == []
