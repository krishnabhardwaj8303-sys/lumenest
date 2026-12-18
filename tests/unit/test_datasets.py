import os
import pytest
from lumenest.types import DataSource
from lumenest.datasets import DatasetWriter, read_dataset, DatasetSourceError


def test_sim_roundtrip_and_header(tmp_path):
    p = tmp_path / "simulated" / "sim_run1.csv"
    with DatasetWriter(str(p), DataSource.SIMULATED) as w:
        w.write({"t_ms": 0, "value": 1.5})
        w.write({"t_ms": 1000, "value": 2.5, "source": "SIMULATED"})
    assert open(p).readline().strip() == "# source=SIMULATED"
    rows = read_dataset(str(p), expect=DataSource.SIMULATED)
    assert [r["source"] for r in rows] == ["SIMULATED", "SIMULATED"]


def test_writer_refuses_wrong_folder_or_name(tmp_path):
    with pytest.raises(DatasetSourceError): DatasetWriter(str(tmp_path / "real" / "sim_x.csv"), DataSource.SIMULATED)
    with pytest.raises(DatasetSourceError): DatasetWriter(str(tmp_path / "simulated" / "real_x.csv"), DataSource.REAL)
    with pytest.raises(DatasetSourceError): DatasetWriter(str(tmp_path / "simulated" / "other.csv"), DataSource.SIMULATED)


def test_writer_refuses_mixed_row_sources(tmp_path):
    w = DatasetWriter(str(tmp_path / "simulated" / "sim_a.csv"), DataSource.SIMULATED)
    with pytest.raises(DatasetSourceError): w.write({"t_ms": 0, "source": "REAL"})
    w.close()


def test_reader_refuses_wrong_expectation(tmp_path):
    p = tmp_path / "real" / "real_a.csv"
    with DatasetWriter(str(p), DataSource.REAL) as w: w.write({"t_ms": 0})
    assert len(read_dataset(str(p), expect=DataSource.REAL)) == 1
    with pytest.raises(DatasetSourceError): read_dataset(str(p), expect=DataSource.SIMULATED)


def test_reader_detects_tampered_header_and_mixed_rows(tmp_path):
    d = tmp_path / "simulated"; d.mkdir()
    p = d / "sim_b.csv"
    with DatasetWriter(str(p), DataSource.SIMULATED) as w: w.write({"t_ms": 0})
    text = open(p).read()
    open(p, "w").write(text.replace("# source=SIMULATED", "# source=REAL"))      # lying header
    with pytest.raises(DatasetSourceError): read_dataset(str(p), expect=DataSource.SIMULATED)
    open(p, "w").write(text.replace("# source=SIMULATED\n", ""))               # no header
    with pytest.raises(DatasetSourceError): read_dataset(str(p), expect=DataSource.SIMULATED)
    lines = text.splitlines(); lines.append(lines[-1].replace("SIMULATED", "REAL"))
    open(p, "w").write("\n".join(lines) + "\n")                                 # mixed row
    with pytest.raises(DatasetSourceError): read_dataset(str(p), expect=DataSource.SIMULATED)
