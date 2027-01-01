import json

import boto3
import pytest
from moto import mock_aws

from osrm_data.store import KEEP_VERSIONS, Store
from tests.conftest import make_manifest

BUCKET = "test-bucket"


@pytest.fixture
def store():
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield Store(BUCKET, client=client)


def _publish(store, tmp_path, version):
    archive = tmp_path / "kr.tar.zst"
    archive.write_bytes(version.encode())
    return store.publish(archive, make_manifest(version))


def test_latest_is_none_before_the_first_build(store):
    assert store.latest("kr") is None


def test_publish_round_trips_the_manifest(store, tmp_path):
    manifest = _publish(store, tmp_path, "20261031T180000Z")
    assert store.latest("kr") == manifest
    body = store.s3.get_object(Bucket=BUCKET, Key=manifest.archive_key)["Body"].read()
    assert body == b"20261031T180000Z"


def test_prune_keeps_recent_versions_and_the_manifest(store, tmp_path):
    versions = [f"2026103{day}T180000Z" for day in range(KEEP_VERSIONS + 2)]
    for version in versions:
        _publish(store, tmp_path, version)

    keys = {item["Key"] for item in store.s3.list_objects_v2(Bucket=BUCKET)["Contents"]}
    assert keys == {"kr/latest.json"} | {f"kr/{v}/kr.tar.zst" for v in versions[-KEEP_VERSIONS:]}
    assert (
        json.loads(store.s3.get_object(Bucket=BUCKET, Key="kr/latest.json")["Body"].read())["version"] == versions[-1]
    )


def test_a_profile_has_its_own_versions(store, tmp_path):
    archive = tmp_path / "kr.tar.zst"
    archive.write_bytes(b"x")
    car = store.publish(archive, make_manifest("20261031T180000Z"))
    for day in range(KEEP_VERSIONS + 1):
        store.publish(archive, make_manifest(f"2026110{day}T180000Z", "motorcycle"))
    assert store.latest("kr") == car
    assert store.latest("motorcycle/kr").version == f"2026110{KEEP_VERSIONS}T180000Z"
    keys = {item["Key"] for item in store.s3.list_objects_v2(Bucket=BUCKET)["Contents"]}
    assert sum(key.startswith("motorcycle/kr/2026") for key in keys) == KEEP_VERSIONS
    assert car.archive_key in keys


def test_prune_leaves_other_countries_alone(store):
    store.s3.put_object(Bucket=BUCKET, Key="kr2/20260101T000000Z/kr2.tar.zst", Body=b"x")
    assert store.prune("kr") == []
    assert store.s3.get_object(Bucket=BUCKET, Key="kr2/20260101T000000Z/kr2.tar.zst")


def test_latest_passes_on_errors_other_than_a_missing_manifest(store):
    from botocore.exceptions import ClientError

    with pytest.raises(ClientError, match="NoSuchBucket"):
        Store("no-such-bucket", client=store.s3).latest("kr")


def test_a_manifest_published_before_profiles_existed_still_loads(store):
    """Older manifests have no license, attribution or profile fields."""
    old = {
        "country": "kr",
        "version": "20261001T000000Z",
        "algorithm": "ch",
        "osrm_version": "26.10.0",
        "archive_key": "kr/20261001T000000Z/kr.tar.zst",
        "archive_bytes": 1,
        "archive_sha256": "x",
        "dataset_bytes": 1,
        "source_url": "u",
        "source_md5": "abc",
        "built_at": "t",
        "stages": {},
    }
    store.s3.put_object(Bucket=BUCKET, Key="kr/latest.json", Body=json.dumps(old).encode())
    manifest = store.latest("kr")
    assert manifest is not None
    assert (manifest.profile, manifest.key) == ("car", "kr")
    assert (manifest.license, manifest.attribution) == ("ODbL-1.0", "© OpenStreetMap contributors")
