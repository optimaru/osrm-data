"""The pipeline's steps with the OSRM tools and the network replaced; test_e2e.py runs the real ones."""

import hashlib
import http.server
import resource
import subprocess
import sys
import tarfile
import threading
import urllib.error

import pytest

from osrm_data import pipeline
from osrm_data.config import Country, Dataset
from osrm_data.pipeline import NOTICE_FILE, Extract, download, notice, package, resolve
from tests.conftest import CAR, EXTRACT, MOTORCYCLE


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


def test_an_unknown_profile_is_refused(tmp_path):
    with pytest.raises(ValueError, match="unknown profile"):
        pipeline.profile_path("truck", tmp_path)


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

    base, stages = pipeline.build_dataset(Dataset(country, "car"), pbf, threads=4)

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


def test_package_leaves_out_build_only_files(tmp_path):
    base = tmp_path / "kr.osrm"
    base.with_name("kr.osrm.hsgr").write_bytes(b"12345")
    base.with_name("kr.osrm.ebg").write_bytes(b"x" * 100)
    # Same prefix, different dataset: must not be swept into this archive.
    (tmp_path / "kr.osrm2.hsgr").write_bytes(b"other")
    archive = tmp_path / "out.tar.zst"

    assert package(base, archive, threads=1, notice_text=notice(CAR, EXTRACT)) == 5
    with tarfile.open(archive) as tar:
        assert tar.getnames() == ["kr.osrm.hsgr", NOTICE_FILE]


def test_an_archive_carries_the_data_license_and_credit(tmp_path):
    """The datasets are OpenStreetMap's data under ODbL, not Apache like this repository's code."""
    base = tmp_path / "kr.osrm"
    base.with_name("kr.osrm.hsgr").write_bytes(b"12345")
    archive = tmp_path / "out.tar.zst"

    package(base, archive, threads=1, notice_text=notice(CAR, EXTRACT))
    with tarfile.open(archive) as tar:
        member = tar.extractfile(NOTICE_FILE)
        assert member is not None
        text = member.read().decode()

    assert "© OpenStreetMap contributors" in text
    assert "https://opendatacommons.org/licenses/odbl/1-0/" in text
    assert EXTRACT.url in text


def test_build_downloads_runs_the_tools_and_packages(tmp_path, monkeypatch):
    workdir = tmp_path / "kr"

    def fake_download(extract, target):
        assert extract == EXTRACT
        target.write_bytes(b"extract")

    def fake_build_dataset(dataset, pbf, threads):
        assert (dataset, pbf) == (MOTORCYCLE, workdir / "kr.osm.pbf")
        pbf.unlink()
        base = workdir / "kr.osrm"
        base.with_name("kr.osrm.hsgr").write_bytes(b"123")
        return base, {"extract": {"seconds": 1.0, "peak_rss_mib": 1}}

    monkeypatch.setattr(pipeline, "download", fake_download)
    monkeypatch.setattr(pipeline, "build_dataset", fake_build_dataset)

    result = pipeline.build(MOTORCYCLE, EXTRACT, workdir)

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


class ExtractServer(http.server.BaseHTTPRequestHandler):
    """Serves `-latest` the way the extract server does: as a redirect to a dated file."""

    dated = b"dated extract"
    # While an extract is being published, `-latest.md5` can already describe the next one.
    files = {
        "/kr/kr-261122.osm.pbf": dated,
        "/kr/kr-261122.osm.pbf.md5": f"{hashlib.md5(dated).hexdigest()}  kr-261122.osm.pbf\n".encode(),
        "/kr/kr-latest.osm.pbf.md5": b"0123456789abcdef0123456789abcdef  kr-latest.osm.pbf\n",
    }
    # Paths to answer with 503 this many more times, then normally.
    failures: dict[str, int] = {}

    def do_HEAD(self):
        self.respond(body=False)

    def do_GET(self):
        self.respond(body=True)

    def respond(self, body: bool):
        if self.failures.get(self.path, 0) > 0:
            self.failures[self.path] -= 1
            self.send_error(503)
        elif self.path == "/kr-latest.osm.pbf":
            self.redirect(301, "/kr/kr-latest.osm.pbf")
        elif self.path == "/kr/kr-latest.osm.pbf":
            self.redirect(307, "/kr/kr-261122.osm.pbf")
        elif content := self.files.get(self.path):
            self.send_response(200)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            if body:
                self.wfile.write(content)
        else:
            self.send_error(404)

    def redirect(self, code: int, location: str):
        self.send_response(code)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(pipeline, "RETRY_DELAYS", (0, 0))
    monkeypatch.setattr(ExtractServer, "failures", {})
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ExtractServer)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    thread.join()


def test_resolve_pins_the_dated_file_and_its_own_checksum(server):
    extract = resolve(f"{server}/kr-latest.osm.pbf")
    assert extract == Extract(url=f"{server}/kr/kr-261122.osm.pbf", md5=hashlib.md5(ExtractServer.dated).hexdigest())


def test_a_download_outlasts_passing_server_errors(server, tmp_path):
    ExtractServer.failures.update({"/kr-latest.osm.pbf": 1, "/kr/kr-261122.osm.pbf.md5": 1})
    extract = resolve(f"{server}/kr-latest.osm.pbf")
    ExtractServer.failures["/kr/kr-261122.osm.pbf"] = 2
    download(extract, tmp_path / "kr.osm.pbf")
    assert (tmp_path / "kr.osm.pbf").read_bytes() == ExtractServer.dated


def test_a_download_gives_up_after_the_last_retry(server, tmp_path):
    ExtractServer.failures["/kr/kr-261122.osm.pbf"] = 3
    with pytest.raises(urllib.error.HTTPError):
        download(Extract(url=f"{server}/kr/kr-261122.osm.pbf", md5="x"), tmp_path / "kr.osm.pbf")


def test_a_download_that_keeps_mismatching_fails(server, tmp_path):
    with pytest.raises(pipeline.ChecksumMismatch):
        download(Extract(url=f"{server}/kr/kr-261122.osm.pbf", md5="0" * 32), tmp_path / "kr.osm.pbf")
