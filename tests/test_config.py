import pytest

from osrm_data.config import dataset_key, load_countries


def _write(tmp_path, body):
    path = tmp_path / "countries.yml"
    path.write_text(body)
    return path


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
    ],
)
def test_a_bad_entry_is_refused(tmp_path, countries, message):
    path = _write(tmp_path, f"source: s\nalgorithm: ch\ncountries:\n{countries}")
    with pytest.raises(ValueError, match=message):
        load_countries(path)


def test_an_unknown_default_algorithm_is_refused(tmp_path):
    path = _write(tmp_path, "source: s\nalgorithm: astar\ncountries:\n  - {code: kr, name: x, extract: x}\n")
    with pytest.raises(ValueError, match="unknown algorithm"):
        load_countries(path)


@pytest.mark.parametrize(("profile", "key"), [("car", "kr"), ("motorcycle", "motorcycle/kr")])
def test_dataset_key(profile, key):
    assert dataset_key("kr", profile) == key
