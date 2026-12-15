"""The pipeline's steps with the OSRM tools and the network replaced; test_build.py runs the real ones."""

import resource
import subprocess
import sys
import tarfile

import pytest

from osrm_data import pipeline
from osrm_data.config import Country
from osrm_data.pipeline import NOTICE_FILE, Extract

KR = Country(code="kr", name="South Korea", url="https://example.test/kr-latest.osm.pbf", algorithm="ch")
EXTRACT = Extract(url="https://example.test/kr-261122.osm.pbf", md5="abc")


def test_the_car_profile_is_osrms_own(tmp_path):
    assert pipeline.profile_path("car", tmp_path) == pipeline.STOCK_PROFILES / "car.lua"
    assert not (tmp_path / "profiles").exists()


def test_an_own_profile_sits_next_to_the_stock_profiles_it_requires(tmp_path):
    path = pipeline.profile_path("motorcycle", tmp_path)

    assert path == tmp_path / "profiles" / "motorcycle.lua"
    assert path.read_text() == (pipeline.OWN_PROFILES / "motorcycle.lua").read_text()
    assert (tmp_path / "profiles" / "car.lua").exists()
    # A second build in the same directory overwrites the copy instead of failing.
    assert pipeline.profile_path("motorcycle", tmp_path) == path


@pytest.mark.parametrize(("algorithm", "after_extract"), [("ch", ["contract"]), ("mld", ["partition", "customize"])])
def test_build_dataset_runs_the_stages_of_its_algorithm(tmp_path, monkeypatch, algorithm, after_extract):
    runs = []

    def fake_stage(name, *args, stages):
        runs.append((name, args))
        stages[name] = {"seconds": 1.0, "peak_rss_mib": 1}

    monkeypatch.setattr(pipeline, "_run_stage", fake_stage)
    pbf = tmp_path / "kr.osm.pbf"
    pbf.write_bytes(b"extract")
    country = Country(code="kr", name="x", url="u", algorithm=algorithm)

    base, stages = pipeline.build_dataset(country, pbf, threads=4)

    assert base == tmp_path / "kr.osrm"
    assert [name for name, _ in runs] == ["extract", *after_extract]
    assert runs[0][1] == ("-p", pipeline.STOCK_PROFILES / "car.lua", "-t", 4, pbf)
    assert all(args == ("-t", 4, base) for _, args in runs[1:])
    assert list(stages) == ["extract", *after_extract]
    # The extract is the largest file of a build and nothing reads it after the first stage.
    assert not pbf.exists()


def test_a_stage_runs_the_osrm_tool_and_records_time_and_memory(monkeypatch):
    commands = []
    monkeypatch.setattr(subprocess, "run", lambda command, check: commands.append((command, check)))
    monkeypatch.setattr(pipeline, "_peak_child_rss_mib", lambda: 123.4)
    stages = {}

    pipeline._run_stage("contract", "-t", 2, pipeline.Path("/w/kr.osrm"), stages=stages)

    assert commands == [([sys.executable, "-m", "osrm", "contract", "-t", "2", "/w/kr.osrm"], True)]
    assert stages["contract"]["peak_rss_mib"] == 123
    assert stages["contract"]["seconds"] >= 0


@pytest.mark.parametrize(("platform", "mib"), [("darwin", 2.0), ("linux", 2048.0)])
def test_peak_child_rss_reads_each_platforms_unit(monkeypatch, platform, mib):
    class Usage:
        ru_maxrss = 2 * 2**20

    monkeypatch.setattr(resource, "getrusage", lambda who: Usage())
    monkeypatch.setattr(sys, "platform", platform)
    assert pipeline._peak_child_rss_mib() == mib


def test_build_downloads_runs_the_tools_and_packages(tmp_path, monkeypatch):
    workdir = tmp_path / "kr"

    def fake_download(extract, target):
        assert extract == EXTRACT
        target.write_bytes(b"extract")

    def fake_build_dataset(country, pbf, threads, profile):
        assert (pbf, profile) == (workdir / "kr.osm.pbf", "motorcycle")
        pbf.unlink()
        base = workdir / "kr.osrm"
        base.with_name("kr.osrm.hsgr").write_bytes(b"123")
        return base, {"extract": {"seconds": 1.0, "peak_rss_mib": 1}}

    monkeypatch.setattr(pipeline, "download", fake_download)
    monkeypatch.setattr(pipeline, "build_dataset", fake_build_dataset)

    result = pipeline.build(KR, EXTRACT, workdir, "motorcycle")

    assert result.archive == workdir / "kr.tar.zst"
    assert result.dataset_bytes == 3
    assert result.stages == {"extract": {"seconds": 1.0, "peak_rss_mib": 1}}
    with tarfile.open(result.archive) as tar:
        assert tar.getnames() == ["kr.osrm.hsgr", NOTICE_FILE]
        member = tar.extractfile(NOTICE_FILE)
        assert member is not None
        assert "South Korea, motorcycle profile." in member.read().decode()


def test_retrying_gives_the_last_attempts_result(monkeypatch):
    monkeypatch.setattr(pipeline, "RETRY_DELAYS", (0, 0))
    outcomes = iter([OSError("reset"), pipeline.ChecksumMismatch("bad"), "ok"])

    def attempt():
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    assert pipeline._retrying("x", attempt) == "ok"


def test_retrying_does_not_swallow_other_errors(monkeypatch):
    monkeypatch.setattr(pipeline, "RETRY_DELAYS", (0, 0))
    calls = []

    def attempt():
        calls.append(1)
        raise KeyError("bug")

    with pytest.raises(KeyError):
        pipeline._retrying("x", attempt)
    assert len(calls) == 1
