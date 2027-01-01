import hashlib
import json

import boto3
import pytest
from moto import mock_aws

from osrm_data import __main__ as cli
from osrm_data.config import Country, Dataset
from osrm_data.pipeline import Build, profile_digest
from osrm_data.store import Store
from tests.conftest import CAR, EXTRACT, KR, MOTORCYCLE, make_manifest

MC = Country(code="mc", name="Monaco", url="https://example.test/mc-latest.osm.pbf", algorithm="mld")


@pytest.fixture
def builds(monkeypatch):
    """Replaces the extract server and the OSRM toolchain; records each build."""
    calls = []

    def fake_build(dataset, extract, workdir):
        calls.append((dataset, workdir))
        workdir.mkdir(parents=True)
        archive = workdir / f"{dataset.country.code}.tar.zst"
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


@pytest.mark.parametrize(
    ("manifest", "md5", "expected"),
    [
        (None, "abc", False),
        (make_manifest(), "abc", True),
        (make_manifest(), "changed", False),
        (make_manifest(algorithm="mld"), "abc", False),
        # A new OSRM release must rebuild data even when the map did not change.
        (make_manifest(osrm_version="0.0.0"), "abc", False),
    ],
)
def test_is_current(manifest, md5, expected):
    assert cli.is_current(manifest, CAR, md5) is expected


def test_a_change_to_our_own_profile_rebuilds_its_datasets():
    built = make_manifest(profile="motorcycle", profile_sha256=profile_digest("motorcycle"))
    assert cli.is_current(built, MOTORCYCLE, "abc")
    # Published before the profile was hashed, or with an older profile.
    assert not cli.is_current(make_manifest(profile="motorcycle"), MOTORCYCLE, "abc")
    assert not cli.is_current(make_manifest(profile="motorcycle", profile_sha256="old"), MOTORCYCLE, "abc")
    # The stock car profile has no digest: it changes with the OSRM version.
    assert profile_digest("car") == ""


def test_summarize_appends_a_stage_table_to_the_job_summary(tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    summary.write_text("before\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    cli.summarize(MOTORCYCLE, "built", {"extract": {"seconds": 1.5, "peak_rss_mib": 20}})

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
    cli.summarize(CAR, "unchanged, skipped")
    assert capsys.readouterr().out.strip() == "### South Korea (kr): unchanged, skipped"


def test_a_local_build_writes_the_manifest_and_needs_no_bucket(builds, tmp_path, monkeypatch):
    def no_store(bucket):
        raise AssertionError("a build without a bucket must not reach S3")

    monkeypatch.setattr(cli, "Store", no_store)
    stale = tmp_path / "kr" / "left-over"
    stale.parent.mkdir()
    stale.write_text("from a previous build")

    assert cli.run_build(CAR, None, tmp_path, force=False) == "built"

    assert not stale.exists()
    manifest = json.loads((tmp_path / "kr" / cli.MANIFEST_FILE).read_text())
    assert manifest["country"] == "kr"
    assert manifest["source_url"] == EXTRACT.url and manifest["source_md5"] == "abc"
    assert manifest["archive_key"] == f"kr/{manifest['version']}/kr.tar.zst"
    assert manifest["archive_bytes"] == 7
    assert manifest["archive_sha256"] == hashlib.sha256(b"dataset").hexdigest()
    assert manifest["stages"] == {"extract": {"seconds": 1.5, "peak_rss_mib": 20}}


def test_build_touches_nothing_until_publish(builds, bucket, tmp_path):
    assert cli.run_build(CAR, bucket, tmp_path, force=False) == "built"
    assert Store(bucket).latest("kr") is None

    assert cli.run_publish(CAR, bucket, tmp_path) == "published"
    published = Store(bucket).latest("kr")
    assert published is not None and (published.source_url, published.source_md5) == (EXTRACT.url, "abc")
    assert Store(bucket).s3.get_object(Bucket=bucket, Key=published.archive_key)["Body"].read() == b"dataset"


def test_a_skipped_build_leaves_nothing_to_publish(builds, bucket, tmp_path):
    cli.run_build(CAR, bucket, tmp_path, force=False)
    cli.run_publish(CAR, bucket, tmp_path)

    assert cli.run_build(CAR, bucket, tmp_path, force=False) == "skipped"
    assert cli.run_publish(CAR, bucket, tmp_path) == "skipped"


def test_force_rebuilds_an_unchanged_extract(builds, bucket, tmp_path):
    cli.run_build(CAR, bucket, tmp_path, force=False)
    cli.run_publish(CAR, bucket, tmp_path)

    assert cli.run_build(CAR, bucket, tmp_path, force=False) == "skipped"
    assert cli.run_build(CAR, bucket, tmp_path, force=True) == "built"
    assert len(builds) == 2


def test_each_profile_is_built_and_published_on_its_own(builds, bucket, tmp_path):
    assert cli.run_build(MOTORCYCLE, bucket, tmp_path, force=False) == "built"
    # The car dataset was not built, so there is nothing for it to publish.
    assert cli.run_publish(CAR, bucket, tmp_path) == "skipped"
    assert cli.run_publish(MOTORCYCLE, bucket, tmp_path) == "published"

    store = Store(bucket)
    assert store.latest("kr") is None
    motorcycle = store.latest("motorcycle/kr")
    assert motorcycle is not None and motorcycle.profile == "motorcycle"
    assert motorcycle.archive_key.startswith("motorcycle/kr/")
    # Its manifest does not make the car build look current.
    assert cli.run_build(CAR, bucket, tmp_path, force=False) == "built"


def _main(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["osrm_data", *argv])
    monkeypatch.setattr(cli, "load_countries", lambda path: {"kr": KR, "mc": MC})
    cli.main()


def test_the_matrix_lists_every_profile_of_a_country(monkeypatch, capsys):
    _main(monkeypatch, "matrix")
    assert json.loads(capsys.readouterr().out) == [
        {"country": "kr", "profile": "car"},
        {"country": "kr", "profile": "motorcycle"},
        {"country": "mc", "profile": "car"},
    ]
    _main(monkeypatch, "matrix", "--only", "mc")
    assert json.loads(capsys.readouterr().out) == [{"country": "mc", "profile": "car"}]


def test_the_matrix_refuses_unknown_codes(monkeypatch, capsys):
    with pytest.raises(SystemExit) as exit_info:
        _main(monkeypatch, "matrix", "--only", "kr xx yy")
    assert exit_info.value.code == 2
    assert "unknown countries: ['xx', 'yy']" in capsys.readouterr().err


def test_main_builds_and_publishes_the_named_country(builds, bucket, tmp_path, monkeypatch):
    _main(monkeypatch, "build", "mc", "--workdir", str(tmp_path), "--profile", "motorcycle")
    assert builds == [(Dataset(MC, "motorcycle"), tmp_path / "mc-motorcycle")]

    _main(monkeypatch, "publish", "mc", "--bucket", bucket, "--workdir", str(tmp_path), "--profile", "motorcycle")
    published = Store(bucket).latest("motorcycle/mc")
    assert published is not None and published.algorithm == "mld"


def test_main_refuses_an_unknown_profile(monkeypatch):
    with pytest.raises(SystemExit):
        _main(monkeypatch, "build", "kr", "--profile", "truck")
