"""Publishes datasets to S3.

Layout under the bucket:

    <code>/latest.json                   the manifest readers start from
    <code>/<version>/<code>.tar.zst      an immutable dataset
    <profile>/<code>/...                 the same for a profile other than car

Readers follow `latest.json`, and it is written last, so a reader never sees a
half-uploaded dataset. A few older versions stay behind for a reader that is
still downloading one and for rolling back.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.exceptions import ClientError

from osrm_data.config import DATA_ATTRIBUTION, DATA_LICENSE, dataset_key

KEEP_VERSIONS = 3

# Larger parts than the 8 MiB default: a dataset takes far fewer requests.
TRANSFER = TransferConfig(multipart_chunksize=64 * 2**20, multipart_threshold=64 * 2**20)


@dataclass(frozen=True)
class Manifest:
    country: str
    version: str
    algorithm: str
    osrm_version: str
    archive_key: str
    archive_bytes: int
    archive_sha256: str
    dataset_bytes: int
    source_url: str
    source_md5: str
    built_at: str
    stages: dict[str, dict[str, float]]
    # The dataset's own terms. Defaults, so a manifest published before these existed still loads.
    license: str = DATA_LICENSE
    attribution: str = DATA_ATTRIBUTION
    profile: str = "car"
    # SHA-256 of our own profile file (`pipeline.profile_digest`), empty for a stock profile.
    profile_sha256: str = ""

    @property
    def key(self) -> str:
        return dataset_key(self.country, self.profile)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


class Store:
    def __init__(self, bucket: str, client=None) -> None:
        self.bucket = bucket
        self.s3 = client or boto3.client("s3")

    def latest(self, key: str) -> Manifest | None:
        """The manifest of a dataset, by its key (`kr`, `motorcycle/kr`)."""
        try:
            response = self.s3.get_object(Bucket=self.bucket, Key=f"{key}/latest.json")
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "NoSuchKey":
                return None
            raise
        return Manifest(**json.loads(response["Body"].read()))

    def publish(self, archive: Path, manifest: Manifest) -> Manifest:
        self.s3.upload_file(str(archive), self.bucket, manifest.archive_key, Config=TRANSFER)
        self.s3.put_object(
            Bucket=self.bucket,
            Key=f"{manifest.key}/latest.json",
            Body=json.dumps(asdict(manifest), indent=2).encode(),
            ContentType="application/json",
        )
        self.prune(manifest.key)
        return manifest

    def prune(self, key: str) -> list[str]:
        prefix = f"{key}/"
        pages = self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix)
        # Below the prefix: `latest.json` and `<version>/<code>.tar.zst`.
        archives = [
            item["Key"]
            for page in pages
            for item in page.get("Contents", [])
            if item["Key"].removeprefix(prefix).count("/") == 1
        ]
        # Versions are UTC timestamps, so they sort by age.
        versions = sorted({name.removeprefix(prefix).split("/")[0] for name in archives})
        stale = set(versions[:-KEEP_VERSIONS])
        removed = [name for name in archives if name.removeprefix(prefix).split("/")[0] in stale]
        for key in removed:
            self.s3.delete_object(Bucket=self.bucket, Key=key)
        return removed


def manifest_for(
    *,
    code: str,
    version: str,
    algorithm: str,
    osrm_version: str,
    archive: Path,
    dataset_bytes: int,
    source_url: str,
    source_md5: str,
    built_at: str,
    stages: dict[str, dict[str, float]],
    profile: str = "car",
    profile_sha256: str = "",
) -> Manifest:
    return Manifest(
        country=code,
        version=version,
        algorithm=algorithm,
        osrm_version=osrm_version,
        archive_key=f"{dataset_key(code, profile)}/{version}/{code}.tar.zst",
        archive_bytes=archive.stat().st_size,
        archive_sha256=_sha256(archive),
        dataset_bytes=dataset_bytes,
        source_url=source_url,
        source_md5=source_md5,
        built_at=built_at,
        stages=stages,
        profile=profile,
        profile_sha256=profile_sha256,
    )
