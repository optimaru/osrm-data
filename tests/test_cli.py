import json

import boto3
import pytest
from moto import mock_aws

from osrm_data import __main__ as cli
from osrm_data.config import Country
from osrm_data.pipeline import Build, Extract
from osrm_data.store import Store

KR = Country(code="kr", name="South Korea", url="https://example.test/kr-latest.osm.pbf", algorithm="ch")
MC = Country(code="mc", name="Monaco", url="https://example.test/mc-latest.osm.pbf", algorithm="mld")
EXTRACT = Extract(url="https://example.test/kr-261122.osm.pbf", md5="abc")


@pytest.fixture
def builds(monkeypatch):
    """Replaces the extract server and the OSRM toolchain; records each build."""
    calls = []

    def fake_build(country, extract, workdir, profile):
        calls.append((country.code, profile, workdir))
        workdir.mkdir(parents=True)
        archive = workdir / f"{country.code}.tar.zst"
        archive.write_bytes(b"dataset")
        return Build(archive=archive, dataset_bytes=7, stages={"extract": {"seconds": 1.5, "peak_rss_mib": 20}})

    monkeypatch.setattr(cli, "build", fake_build)
    monkeypatch.setattr(cli, "resolve", lambda url: EXTRACT)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return calls


@pytest.fixture
def bucket():
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="test-bucket")
        yield "test-bucket"


def test_workdir_for_keeps_profiles_apart(tmp_path):
    assert cli.workdir_for(tmp_path, KR, "car") == tmp_path / "kr"
    assert cli.workdir_for(tmp_path, KR, "motorcycle") == tmp_path / "kr-motorcycle"


def test_summarize_appends_a_stage_table_to_the_job_summary(tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    summary.write_text("before\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    cli.summarize(KR, "built", {"extract": {"seconds": 1.5, "peak_rss_mib": 20}}, profile="motorcycle")

    expected = (
        "### South Korea (motorcycle/kr): built\n"
        "\n"
        "| stage | seconds | peak RSS so far (MiB) |\n"
        "| --- | --- | --- |\n"
        "| extract | 1.5 | 20 |\n"
    )
    assert summary.read_text() == "before\n" + expected
    assert expected in capsys.readouterr().out


def test_summarize_without_stages_or_a_job_summary_only_prints(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    cli.summarize(KR, "unchanged, skipped")
    assert capsys.readouterr().out.strip() == "### South Korea (kr): unchanged, skipped"


def test_a_local_build_writes_the_manifest_and_needs_no_bucket(builds, tmp_path, monkeypatch):
    def no_store(bucket):
        raise AssertionError("a build without a bucket must not reach S3")

    monkeypatch.setattr(cli, "Store", no_store)
    stale = tmp_path / "kr" / "left-over"
    stale.parent.mkdir()
    stale.write_text("from a previous build")

    assert cli.run_build(KR, None, tmp_path, force=False) == "built"

    assert not stale.exists()
    manifest = json.loads((tmp_path / "kr" / cli.MANIFEST_FILE).read_text())
    assert manifest["country"] == "kr"
    assert manifest["source_url"] == EXTRACT.url and manifest["source_md5"] == "abc"
    assert manifest["archive_key"] == f"kr/{manifest['version']}/kr.tar.zst"
    assert manifest["stages"] == {"extract": {"seconds": 1.5, "peak_rss_mib": 20}}


def test_force_rebuilds_an_unchanged_extract(builds, bucket, tmp_path):
    cli.run_build(KR, bucket, tmp_path, force=False)
    cli.run_publish(KR, bucket, tmp_path)

    assert cli.run_build(KR, bucket, tmp_path, force=False) == "skipped"
    assert cli.run_build(KR, bucket, tmp_path, force=True) == "built"
    assert len(builds) == 2


def test_publish_without_a_build_uploads_nothing(bucket, tmp_path):
    assert cli.run_publish(KR, bucket, tmp_path) == "skipped"
    assert "Contents" not in Store(bucket).s3.list_objects_v2(Bucket=bucket)


def _main(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["osrm_data", *argv])
    monkeypatch.setattr(cli, "load_countries", lambda path: {"kr": KR, "mc": MC})
    cli.main()


def test_the_matrix_lists_every_country_by_code(monkeypatch, capsys):
    _main(monkeypatch, "matrix")
    assert json.loads(capsys.readouterr().out) == [
        {"country": "kr", "profile": "car"},
        {"country": "mc", "profile": "car"},
    ]


def test_the_matrix_refuses_unknown_codes(monkeypatch, capsys):
    with pytest.raises(SystemExit) as exit_info:
        _main(monkeypatch, "matrix", "--only", "kr xx yy")
    assert exit_info.value.code == 2
    assert "unknown countries: ['xx', 'yy']" in capsys.readouterr().err


def test_main_builds_and_publishes_the_named_country(builds, bucket, tmp_path, monkeypatch):
    _main(monkeypatch, "build", "mc", "--workdir", str(tmp_path), "--profile", "motorcycle")
    assert builds == [("mc", "motorcycle", tmp_path / "mc-motorcycle")]

    _main(monkeypatch, "publish", "mc", "--bucket", bucket, "--workdir", str(tmp_path), "--profile", "motorcycle")
    published = Store(bucket).latest("motorcycle/mc")
    assert published is not None and published.algorithm == "mld"


def test_main_refuses_an_unknown_profile(monkeypatch):
    with pytest.raises(SystemExit):
        _main(monkeypatch, "build", "kr", "--profile", "truck")
