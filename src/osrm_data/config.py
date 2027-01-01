"""The list of countries to build, read from countries.yml."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

ALGORITHMS = ("ch", "mld")
# car and foot are OSRM's stock profiles; the others are in profiles/.
PROFILES = ("car", "motorcycle", "foot")
# The routing server puts a code in URLs and S3 keys and accepts only this shape.
CODE = re.compile(r"[a-z0-9]{2,16}")

# A dataset is a database derived from OpenStreetMap, so it carries OpenStreetMap's
# license, not the Apache one this repository's code is under. Every manifest and
# archive says so.
DATA_LICENSE = "ODbL-1.0"
DATA_LICENSE_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
DATA_ATTRIBUTION = "© OpenStreetMap contributors"


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    url: str
    algorithm: str
    profiles: tuple[str, ...] = ("car",)


def dataset_key(code: str, profile: str) -> str:
    """Where a dataset lives in the bucket: `kr` for the car profile, `motorcycle/kr` for another."""
    return code if profile == "car" else f"{profile}/{code}"


@dataclass(frozen=True)
class Dataset:
    """What one build makes: a country's road network for one profile."""

    country: Country
    profile: str

    @property
    def key(self) -> str:
        return dataset_key(self.country.code, self.profile)

    @property
    def directory(self) -> str:
        """Its directory in the workdir: `kr` for the car profile, `kr-motorcycle` for another."""
        return self.country.code if self.profile == "car" else f"{self.country.code}-{self.profile}"


def load_countries(path: Path) -> dict[str, Country]:
    raw = yaml.safe_load(path.read_text())
    source = raw["source"].rstrip("/")
    countries: dict[str, Country] = {}
    for entry in raw["countries"]:
        code = entry["code"]
        if not CODE.fullmatch(code):
            raise ValueError(f"{code!r}: a code is 2 to 16 lowercase letters or digits")
        algorithm = entry.get("algorithm", raw["algorithm"])
        if algorithm not in ALGORITHMS:
            raise ValueError(f"{code}: unknown algorithm {algorithm!r}")
        if code in countries:
            raise ValueError(f"{code}: listed twice")
        # A profile's datasets sit under a top-level prefix named after it.
        if code in PROFILES:
            raise ValueError(f"{code}: a code cannot be a profile name")
        profiles = tuple(entry.get("profiles", raw["profiles"]))
        if unknown := set(profiles) - set(PROFILES):
            raise ValueError(f"{code}: unknown profiles {sorted(unknown)}")
        countries[code] = Country(
            code=code,
            name=entry["name"],
            url=f"{source}/{entry['extract']}-latest.osm.pbf",
            algorithm=algorithm,
            profiles=profiles,
        )
    return countries
