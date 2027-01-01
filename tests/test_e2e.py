"""Runs the real OSRM toolchain."""

import tarfile

import osrm
import pytest

from osrm_data.config import Country, Dataset
from osrm_data.pipeline import BUILD_ONLY_SUFFIXES, build, build_dataset, resolve


@pytest.mark.e2e
@pytest.mark.parametrize("algorithm", ["ch", "mld"])
def test_built_archive_answers_queries(tmp_path, algorithm):
    url = "https://download.geofabrik.de/europe/monaco-latest.osm.pbf"
    country = Country(code="mc", name="Monaco", url=url, algorithm=algorithm)
    result = build(Dataset(country, "car"), resolve(url), tmp_path / "build")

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


def _drive(workdir, profile, osm, start, end):
    """Builds a map with one profile and returns the route between two points on it."""
    workdir.mkdir(parents=True)
    (workdir / "toy.osm").write_text(osm)
    country = Country(code="toy", name="Toy", url="https://example.test/toy.osm.pbf", algorithm="ch")
    base, _ = build_dataset(Dataset(country, profile), workdir / "toy.osm", threads=1)
    engine = osrm.OSRM(storage_config=str(base), algorithm="CH", use_shared_memory=False)
    return engine.Route(osrm.RouteParameters(coordinates=[start, end]))["routes"][0]


def _toy_route_meters(tmp_path, profile, motorway_tags=""):
    osm = TOY_MAP.format(motorway_tags=motorway_tags)
    return _drive(tmp_path / profile, profile, osm, (127.0005, 37.5), (127.0195, 37.5))["distance"]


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
    osm = SIDE_STREET_MAP.format(nodes="\n".join(nodes), primary="".join(primary), side="".join(side), last=last)
    return _drive(tmp_path / profile, profile, osm, (127.0, 37.5), (127 + (lights + 1) * step, 37.5))


@pytest.mark.e2e
def test_a_motorcycle_takes_the_side_street_a_car_drives_past(tmp_path):
    car = _side_street_route(tmp_path, "car")
    motorcycle = _side_street_route(tmp_path, "motorcycle")
    assert motorcycle["distance"] > car["distance"] * 1.04
    # Slower than a car on the open road, and through town no faster than about 30 km/h.
    assert motorcycle["duration"] > car["duration"]
    assert motorcycle["distance"] / motorcycle["duration"] * 3.6 < 30
