import pytest

from osrm_data.__main__ import COUNTRIES_FILE
from osrm_data.config import Dataset, load_countries
from tests.conftest import KR


def _write(tmp_path, body):
    path = tmp_path / "countries.yml"
    path.write_text(body)
    return path


def test_countries_file_is_valid():
    countries = load_countries(COUNTRIES_FILE)
    assert countries["kr"].url.endswith("/asia/south-korea-latest.osm.pbf")


def test_entries_inherit_the_file_defaults_and_can_override_them(tmp_path):
    path = _write(
        tmp_path,
        "source: https://example.test/\n"
        "algorithm: ch\n"
        "profiles: [car, motorcycle]\n"
        "countries:\n"
        "  - {code: kr, name: South Korea, extract: asia/south-korea}\n"
        "  - {code: jp, name: Japan, extract: asia/japan, algorithm: mld, profiles: [car]}\n",
    )
    countries = load_countries(path)

    assert list(countries) == ["kr", "jp"]
    kr, jp = countries["kr"], countries["jp"]
    # The trailing slash of the source does not double up.
    assert kr.url == "https://example.test/asia/south-korea-latest.osm.pbf"
    assert (kr.name, kr.algorithm, kr.profiles) == ("South Korea", "ch", ("car", "motorcycle"))
    assert (jp.algorithm, jp.profiles) == ("mld", ("car",))


def test_profiles_default_to_car(tmp_path):
    path = _write(tmp_path, "source: s\nalgorithm: mld\ncountries:\n  - {code: kr, name: x, extract: x}\n")
    assert load_countries(path)["kr"].profiles == ("car",)


@pytest.mark.parametrize(
    ("countries", "message"),
    [
        ("  - {code: kr, name: x, extract: x, algorithm: dijkstra}\n", "unknown algorithm 'dijkstra'"),
        ("  - {code: kr, name: x, extract: x}\n  - {code: kr, name: y, extract: y}\n", "kr: listed twice"),
        ("  - {code: motorcycle, name: x, extract: x}\n", "profile name"),
        ("  - {code: kr, name: x, extract: x, profiles: [truck]}\n", "unknown profiles"),
    ],
)
def test_a_bad_entry_is_refused(tmp_path, countries, message):
    path = _write(tmp_path, f"source: s\nalgorithm: ch\ncountries:\n{countries}")
    with pytest.raises(ValueError, match=message):
        load_countries(path)


@pytest.mark.parametrize("code", ["k", "us-west", "KR", "a" * 17])
def test_a_code_osrm_server_would_reject_is_refused(tmp_path, code):
    path = _write(tmp_path, f"source: s\nalgorithm: ch\ncountries:\n  - {{code: {code}, name: x, extract: x}}\n")
    with pytest.raises(ValueError, match="lowercase"):
        load_countries(path)


@pytest.mark.parametrize(
    ("profile", "key", "directory"), [("car", "kr", "kr"), ("motorcycle", "motorcycle/kr", "kr-motorcycle")]
)
def test_each_profile_has_its_own_key_and_directory(profile, key, directory):
    dataset = Dataset(KR, profile)
    assert (dataset.key, dataset.directory) == (key, directory)
