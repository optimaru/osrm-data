from osrm_data.config import Country, Dataset, dataset_key
from osrm_data.pipeline import OSRM_VERSION, Extract
from osrm_data.store import Manifest

KR = Country(
    code="kr",
    name="South Korea",
    url="https://example.test/kr-latest.osm.pbf",
    algorithm="ch",
    profiles=("car", "motorcycle"),
)
CAR = Dataset(KR, "car")
MOTORCYCLE = Dataset(KR, "motorcycle")
EXTRACT = Extract(url="https://example.test/kr-261122.osm.pbf", md5="abc")


def make_manifest(version: str = "20261031T180000Z", profile: str = "car", **overrides) -> Manifest:
    values = {
        "country": "kr",
        "version": version,
        "algorithm": "ch",
        "osrm_version": OSRM_VERSION,
        "archive_key": f"{dataset_key('kr', profile)}/{version}/kr.tar.zst",
        "archive_bytes": 1,
        "archive_sha256": "x",
        "dataset_bytes": 1,
        "source_url": EXTRACT.url,
        "source_md5": EXTRACT.md5,
        "built_at": "2026-10-31T18:00:00+00:00",
        "stages": {},
        "profile": profile,
    }
    return Manifest(**(values | overrides))
