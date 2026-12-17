import hashlib
import http.server
import json
import tarfile
import threading
import urllib.error

import boto3
import pytest
from moto import mock_aws

from osrm_data import __main__ as cli
from osrm_data import pipeline
from osrm_data.__main__ import COUNTRIES_FILE, is_current, run_build, run_publish
from osrm_data.config import Country, load_countries
from osrm_data.pipeline import (
    BUILD_ONLY_SUFFIXES,
    NOTICE_FILE,
    OSRM_VERSION,
    Build,
    Extract,
    build,
    download,
    notice,
    package,
    resolve,
)
from osrm_data.store import Manifest, Store

COUNTRY = Country(code="kr", name="South Korea", url="https://example.test/kr-latest.osm.pbf", algorithm="ch")
EXTRACT = Extract(url="https://example.test/kr-261122.osm.pbf", md5="abc")


def _manifest(**overrides):
    values = {
        "country": "kr",
        "version": "20261031T180000Z",
        "algorithm": "ch",
        "osrm_version": OSRM_VERSION,
        "archive_key": "kr/20261031T180000Z/kr.tar.zst",
        "archive_bytes": 1,
        "archive_sha256": "x",
        "dataset_bytes": 1,
        "source_url": COUNTRY.url,
        "source_md5": "abc",
        "built_at": "2026-10-31T18:00:00+00:00",
        "stages": {},
    }
    return Manifest(**(values | overrides))


def test_countries_file_is_valid():
    countries = load_countries(COUNTRIES_FILE)
    assert countries["kr"].url.endswith("/asia/south-korea-latest.osm.pbf")


@pytest.mark.parametrize("code", ["k", "us-west", "KR", "a" * 17])
def test_a_code_osrm_server_would_reject_is_refused(tmp_path, code):
    path = tmp_path / "countries.yml"
    path.write_text(
        f"source: https://example.test\nalgorithm: ch\ncountries:\n  - {{code: {code}, name: x, extract: x}}\n"
    )
    with pytest.raises(ValueError, match="lowercase"):
        load_countries(path)


@pytest.mark.parametrize(
    ("manifest", "md5", "expected"),
    [
        (None, "abc", False),
        (_manifest(), "abc", True),
        (_manifest(), "changed", False),
        (_manifest(algorithm="mld"), "abc", False),
        # A new OSRM release must rebuild data even when the map did not change.
        (_manifest(osrm_version="0.0.0"), "abc", False),
    ],
)
def test_is_current(manifest, md5, expected):
    assert is_current(manifest, COUNTRY, md5) is expected


def test_a_change_to_our_own_profile_rebuilds_its_datasets():
    built = _manifest(profile="motorcycle", profile_sha256=pipeline.profile_digest("motorcycle"))
    assert is_current(built, COUNTRY, "abc", "motorcycle")
    # Published before the profile was hashed, or with an older profile.
    assert not is_current(_manifest(profile="motorcycle"), COUNTRY, "abc", "motorcycle")
    assert not is_current(_manifest(profile="motorcycle", profile_sha256="old"), COUNTRY, "abc", "motorcycle")
    # The stock car profile has no digest: it changes with the OSRM version.
    assert pipeline.profile_digest("car") == ""


@pytest.fixture
def bucket(monkeypatch):
    def fake_build(country, extract, workdir, profile):
        workdir.mkdir(parents=True)
        archive = workdir / f"{country.code}.tar.zst"
        archive.write_bytes(b"dataset")
        return Build(archive=archive, dataset_bytes=7)

    monkeypatch.setattr(cli, "build", fake_build)
    monkeypatch.setattr(cli, "resolve", lambda url: EXTRACT)
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="test-bucket")
        yield "test-bucket"


def test_build_touches_nothing_until_publish(bucket, tmp_path):
    assert run_build(COUNTRY, bucket, tmp_path, force=False) == "built"
    assert Store(bucket).latest("kr") is None

    assert run_publish(COUNTRY, bucket, tmp_path) == "published"
    published = Store(bucket).latest("kr")
    assert published is not None and (published.source_url, published.source_md5) == (EXTRACT.url, "abc")
    assert Store(bucket).s3.get_object(Bucket=bucket, Key=published.archive_key)["Body"].read() == b"dataset"


def test_a_skipped_build_leaves_nothing_to_publish(bucket, tmp_path):
    run_build(COUNTRY, bucket, tmp_path, force=False)
    run_publish(COUNTRY, bucket, tmp_path)

    assert run_build(COUNTRY, bucket, tmp_path, force=False) == "skipped"
    assert run_publish(COUNTRY, bucket, tmp_path) == "skipped"


def test_package_leaves_out_build_only_files(tmp_path):
    base = tmp_path / "kr.osrm"
    base.with_name("kr.osrm.hsgr").write_bytes(b"12345")
    base.with_name("kr.osrm.ebg").write_bytes(b"x" * 100)
    # Same prefix, different dataset: must not be swept into this archive.
    (tmp_path / "kr.osrm2.hsgr").write_bytes(b"other")
    archive = tmp_path / "out.tar.zst"

    assert package(base, archive, threads=1, notice_text=notice(COUNTRY, EXTRACT)) == 5
    with tarfile.open(archive) as tar:
        assert tar.getnames() == ["kr.osrm.hsgr", NOTICE_FILE]


def test_an_archive_carries_the_data_license_and_credit(tmp_path):
    """The datasets are OpenStreetMap's data under ODbL, not Apache like this repository's code."""
    base = tmp_path / "kr.osrm"
    base.with_name("kr.osrm.hsgr").write_bytes(b"12345")
    archive = tmp_path / "out.tar.zst"

    package(base, archive, threads=1, notice_text=notice(COUNTRY, EXTRACT))
    with tarfile.open(archive) as tar:
        member = tar.extractfile(NOTICE_FILE)
        assert member is not None
        text = member.read().decode()

    assert "© OpenStreetMap contributors" in text
    assert "https://opendatacommons.org/licenses/odbl/1-0/" in text
    assert EXTRACT.url in text


def test_a_manifest_names_the_data_license():
    assert (_manifest().license, _manifest().attribution) == ("ODbL-1.0", "© OpenStreetMap contributors")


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


@pytest.mark.e2e
@pytest.mark.parametrize("algorithm", ["ch", "mld"])
def test_built_archive_answers_queries(tmp_path, algorithm):
    import osrm

    url = "https://download.geofabrik.de/europe/monaco-latest.osm.pbf"
    country = Country(code="mc", name="Monaco", url=url, algorithm=algorithm)
    result = build(country, resolve(url), tmp_path / "build")

    served = tmp_path / "served"
    with tarfile.open(result.archive) as tar:
        tar.extractall(served, filter="data")
    assert not [p for p in served.iterdir() if p.name.removeprefix("mc.osrm") in BUILD_ONLY_SUFFIXES]

    engine = osrm.OSRM(
        storage_config=str(served / "mc.osrm"),
        algorithm=algorithm.upper(),
        use_shared_memory=False,
        use_mmap=True,
    )
    coordinates = [(7.41337, 43.72956), (7.41546, 43.73077)]
    assert engine.Table(osrm.TableParameters(coordinates=coordinates))["code"] == "Ok"
    assert engine.Route(osrm.RouteParameters(coordinates=coordinates))["code"] == "Ok"


# A motorway straight from west to east, and a residential detour around it.
TOY_MAP = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6">
  <node id="1" lat="37.5000" lon="127.0000"/>
  <node id="2" lat="37.5000" lon="127.0200"/>
  <node id="3" lat="37.5100" lon="127.0000"/>
  <node id="4" lat="37.5100" lon="127.0200"/>
  <way id="10"><nd ref="1"/><nd ref="2"/><tag k="highway" v="motorway"/>{motorway_tags}</way>
  <way id="11"><nd ref="1"/><nd ref="3"/><nd ref="4"/><nd ref="2"/><tag k="highway" v="residential"/></way>
</osm>
"""


def _toy_route_meters(tmp_path, profile, motorway_tags=""):
    import osrm

    workdir = tmp_path / profile
    workdir.mkdir(parents=True)
    (workdir / "toy.osm").write_text(TOY_MAP.format(motorway_tags=motorway_tags))
    country = Country(code="toy", name="Toy", url="https://example.test/toy.osm.pbf", algorithm="ch")
    base, _ = pipeline.build_dataset(country, workdir / "toy.osm", threads=1, profile=profile)
    engine = osrm.OSRM(storage_config=str(base), algorithm="CH", use_shared_memory=False)
    route = engine.Route(osrm.RouteParameters(coordinates=[(127.0005, 37.5), (127.0195, 37.5)]))
    return route["routes"][0]["distance"]


@pytest.mark.e2e
def test_a_motorcycle_keeps_off_motorways_unless_allowed(tmp_path):
    car = _toy_route_meters(tmp_path, "car")
    assert car < 2000
    assert _toy_route_meters(tmp_path, "motorcycle") > 2 * car
    allowed = _toy_route_meters(tmp_path / "allowed", "motorcycle", '<tag k="motorcycle" v="yes"/>')
    assert allowed < 2000


# A primary road with a traffic light every 250 m, and a residential street 55 m north of it that
# runs alongside and joins it at both ends: 6% longer, no lights.
SIDE_STREET_MAP = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6">
{nodes}
  <way id="10">{primary}<tag k="highway" v="primary"/><tag k="maxspeed" v="60"/></way>
  <way id="11"><nd ref="1"/>{side}<nd ref="{last}"/><tag k="highway" v="residential"/></way>
</osm>
"""


def _side_street_route(tmp_path, profile):
    import osrm

    lights = 7
    step = 0.0028  # about 250 m of longitude here
    nodes, primary, side = [], [], []
    for index in range(lights + 2):
        lng = 127 + index * step
        signal = '<tag k="highway" v="traffic_signals"/>' if 0 < index <= lights else ""
        nodes.append(f'  <node id="{index + 1}" lat="37.5" lon="{lng}">{signal}</node>')
        nodes.append(f'  <node id="{index + 101}" lat="37.5005" lon="{lng}"/>')
        primary.append(f'<nd ref="{index + 1}"/>')
        side.append(f'<nd ref="{index + 101}"/>')
    last = lights + 2
    workdir = tmp_path / profile
    workdir.mkdir(parents=True)
    osm = SIDE_STREET_MAP.format(nodes="\n".join(nodes), primary="".join(primary), side="".join(side), last=last)
    (workdir / "toy.osm").write_text(osm)
    country = Country(code="toy", name="Toy", url="https://example.test/toy.osm.pbf", algorithm="ch")
    base, _ = pipeline.build_dataset(country, workdir / "toy.osm", threads=1, profile=profile)
    engine = osrm.OSRM(storage_config=str(base), algorithm="CH", use_shared_memory=False)
    end = 127 + (lights + 1) * step
    route = engine.Route(osrm.RouteParameters(coordinates=[(127.0, 37.5), (end, 37.5)]))
    return route["routes"][0]


@pytest.mark.e2e
def test_a_motorcycle_takes_the_side_street_a_car_drives_past(tmp_path):
    car = _side_street_route(tmp_path, "car")
    motorcycle = _side_street_route(tmp_path, "motorcycle")
    assert motorcycle["distance"] > car["distance"] * 1.04
    # Slower than a car on the open road, and through town no faster than about 30 km/h.
    assert motorcycle["duration"] > car["duration"]
    assert motorcycle["distance"] / motorcycle["duration"] * 3.6 < 30


def test_an_unknown_profile_is_refused(tmp_path):
    with pytest.raises(ValueError, match="unknown profile"):
        pipeline.profile_path("truck", tmp_path)


def test_each_profile_is_built_and_published_on_its_own(bucket, tmp_path):
    assert run_build(COUNTRY, bucket, tmp_path, force=False, profile="motorcycle") == "built"
    # The car dataset was not built, so there is nothing for it to publish.
    assert run_publish(COUNTRY, bucket, tmp_path) == "skipped"
    assert run_publish(COUNTRY, bucket, tmp_path, profile="motorcycle") == "published"

    store = Store(bucket)
    assert store.latest("kr") is None
    motorcycle = store.latest("motorcycle/kr")
    assert motorcycle is not None and motorcycle.profile == "motorcycle"
    assert motorcycle.archive_key.startswith("motorcycle/kr/")
    # Its manifest does not make the car build look current.
    assert run_build(COUNTRY, bucket, tmp_path, force=False) == "built"


def test_the_matrix_lists_every_profile_of_a_country(capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["osrm_data", "matrix", "--only", "kr mc"])
    countries = {
        "kr": Country(code="kr", name="x", url="u", algorithm="ch", profiles=("car", "motorcycle")),
        "mc": Country(code="mc", name="x", url="u", algorithm="ch"),
    }
    monkeypatch.setattr(cli, "load_countries", lambda path: countries)
    cli.main()
    assert json.loads(capsys.readouterr().out) == [
        {"country": "kr", "profile": "car"},
        {"country": "kr", "profile": "motorcycle"},
        {"country": "mc", "profile": "car"},
    ]


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("{code: motorcycle, name: x, extract: x}", "profile name"),
        ("{code: kr, name: x, extract: x, profiles: [truck]}", "unknown profiles"),
    ],
)
def test_a_bad_profile_entry_is_refused(tmp_path, entry, message):
    path = tmp_path / "countries.yml"
    path.write_text(f"source: https://example.test\nalgorithm: ch\ncountries:\n  - {entry}\n")
    with pytest.raises(ValueError, match=message):
        load_countries(path)
