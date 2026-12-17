# osrm-data

This repository builds and publishes [OSRM](https://project-osrm.org) road-network datasets for car and
motorcycle routing, one of each per country or region in [countries.yml](countries.yml) (see "Profiles"). When the [optimaru](https://optimaru.com) API is set up to use optimaru's routing server, that
server loads these datasets to give road-network travel-time and distance matrices and route geometry for
vehicle routing and delivery planning.
A nightly workflow checks each country and profile in countries.yml. It rebuilds the dataset and
publishes it to S3 when the [OpenStreetMap](https://www.openstreetmap.org) extract, OSRM version,
routing algorithm or one of our own profiles (by its SHA-256, `profile_sha256` in the manifest) changes.

Geofabrik's `-latest` link redirects to a dated file such as `south-korea-261122.osm.pbf`.
The job resolves the link once, then downloads that file and its matching `.md5` checksum.
Both downloads refer to the same version even if Geofabrik publishes a new extract during the build.
The job retries a failed request up to four times, 30 seconds to 4 minutes apart.

## Published layout

```
<code>/latest.json                 manifest, written last
<code>/<version>/<code>.tar.zst    immutable dataset (the three most recent versions are retained)
<profile>/<code>/...               the same for a profile other than car, such as motorcycle/kr/latest.json
```

Versions are UTC build timestamps. `latest.json` records the archive's key, SHA-256 and sizes, the OSRM
version, the algorithm, the profile, the dated source extract's URL and MD5, the build time, the time and peak memory of each
stage, and the dataset's license and attribution. The data format can change between releases. To load a dataset, use the
`osrm-bindings` version recorded in `osrm_version`.

Omitting files used only during preprocessing reduces the archive size by about a quarter. Every archive also contains a `NOTICE.txt` with the dataset's license, attribution and source extract.

## Build locally

```sh
uv sync
uv run python -m osrm_data build kr --workdir /tmp/osrm   # build locally without uploading
uv run python -m osrm_data build kr --profile motorcycle --workdir /tmp/osrm   # another profile, see below
uv run pytest -m "not e2e"                                # -m e2e runs the real toolchain on Monaco
uv run pytest -m "not e2e" --cov --cov-report=term-missing   # line coverage per file, misses listed
uv run --group precommit pre-commit run --all-files       # what CI runs: ruff, codespell, ty and all tests
```

CI's pytest hook writes `coverage/lcov.info`, and the workflow's last step puts line and function coverage in the
job summary. It fails when either falls below the minimum set there (`min-lines`, `min-functions`): raise those
when coverage goes up. Only the `if __name__ == "__main__":` line is left out of the measurement.

## Profiles

A profile decides which ways a vehicle may use and how fast. The published datasets use OSRM's stock
`car` profile. [profiles/motorcycle.lua](profiles/motorcycle.lua) is a motorcycle profile for delivery
motorcycles: it loads the stock car profile of the pinned OSRM version and changes only what differs.

- It reads `motorcycle`, then `motor_vehicle`, `vehicle` and `access` tags, and turn restrictions that name motorcycles.
- It keeps off `motorway`, `motorway_link` and `motorroad=yes` ways unless they allow motorcycles
  (`motorcycle` or `motor_vehicle` is `yes`, `designated` or `permissive`). Many countries keep small motorcycles off them.
- It takes a 1.5 m high, 0.9 m wide, 2.2 m long, 300 kg vehicle through size and weight limits, caps speeds at 80 km/h
  and halves the U-turn penalty.
- It routes like a delivery motorcycle in town, which goes little faster on a main road than down a side street: main
  roads get lower speeds than the car's (primary 40 km/h, secondary 35, tertiary 32) and keep to them whatever the
  speed limit, side streets higher ones (residential and unclassified 28, service 20, living street 18), each traffic
  light costs 15 seconds instead of 2, and alleys are not penalized. On a test map with a lit primary road and a
  residential street alongside it, the car keeps to the primary road and the motorcycle takes the side street.

Each profile is a dataset of its own, built by a job of its own and published under its own prefix. A country
gets the profiles in its `profiles` entry, or the top-level `profiles` (`[car, motorcycle]`), so every country gets both.
The nightly build has a job per country and profile, about twice as many as with car alone, and osrm-server holds each
profile's dataset in memory only while it is used.
Locally, `build --profile motorcycle` builds in `<workdir>/<code>-motorcycle` and `publish --profile motorcycle`
uploads it.

## Add a country

Add an entry to [countries.yml](countries.yml), then run the `nightly build` workflow manually
for the new code with `upload` disabled. Use the time and peak memory in the job summary to check
whether each stage fits within the runner's limits.

Use a code of 2 to 16 lowercase letters or digits, as required by osrm-server. Use the ISO country
code, then the subdivision for a region (`usca`, `deby`), or a word where the subdivision has no code
(`usnortheast`, `insouth`). The dataset also has to be smaller than the memory budget of the osrm-server
that serves it.

## Capacity

Builds run on GitHub-hosted runners with 16 GB of memory and four cores, plus 16 GB of swap. Measured
with OSRM 26.10.0 and the `ch` algorithm in October 2026:

| Country | Extract | Dataset | Archive | Peak memory | Job time |
| --- | --- | --- | --- | --- | --- |
| Mongolia | 59 MiB | 0.1 GiB | 0.1 GiB | 0.7 GiB | 1 min |
| Laos | 51 MiB | 0.2 GiB | 0.1 GiB | 1.1 GiB | 1 min |
| Hawaii | 26 MiB | 0.1 GiB | 0.0 GiB | 0.4 GiB | 1 min |
| Slovakia | 331 MiB | 0.3 GiB | 0.1 GiB | 1.7 GiB | 2 min |
| Cambodia | 39 MiB | 0.3 GiB | 0.1 GiB | 1.0 GiB | 3 min |
| New Zealand | 386 MiB | 0.5 GiB | 0.2 GiB | 2.5 GiB | 4 min |
| Germany, Hesse | 331 MiB | 0.3 GiB | 0.2 GiB | 1.8 GiB | 4 min |
| Nevada | 118 MiB | 0.3 GiB | 0.1 GiB | 1.3 GiB | 4 min |
| Romania | 317 MiB | 0.7 GiB | 0.3 GiB | 3.2 GiB | 6 min |
| Kentucky | 147 MiB | 0.8 GiB | 0.3 GiB | 3.3 GiB | 6 min |
| Uzbekistan | 119 MiB | 0.6 GiB | 0.3 GiB | 2.2 GiB | 7 min |
| Bangladesh | 339 MiB | 0.7 GiB | 0.3 GiB | 2.8 GiB | 7 min |
| Hungary | 312 MiB | 0.4 GiB | 0.2 GiB | 1.9 GiB | 7 min |
| British Columbia | 1190 MiB | 0.4 GiB | 0.2 GiB | 6.1 GiB | 7 min |
| Alabama | 144 MiB | 0.8 GiB | 0.3 GiB | 3.0 GiB | 7 min |
| Alberta | 335 MiB | 0.4 GiB | 0.2 GiB | 1.9 GiB | 8 min |
| South Carolina | 157 MiB | 0.7 GiB | 0.3 GiB | 3.0 GiB | 8 min |
| Maryland | 206 MiB | 0.6 GiB | 0.3 GiB | 2.8 GiB | 8 min |
| Germany, Baden-Wuerttemberg | 621 MiB | 0.7 GiB | 0.3 GiB | 3.4 GiB | 9 min |
| Chile | 334 MiB | 0.9 GiB | 0.4 GiB | 3.9 GiB | 9 min |
| Malaysia, Singapore and Brunei | 241 MiB | 1.4 GiB | 0.6 GiB | 6.4 GiB | 10 min |
| Kazakhstan | 214 MiB | 0.6 GiB | 0.3 GiB | 2.2 GiB | 10 min |
| Czech Republic | 907 MiB | 0.7 GiB | 0.3 GiB | 4.0 GiB | 11 min |
| Tennessee | 182 MiB | 1.0 GiB | 0.4 GiB | 3.9 GiB | 11 min |
| Virginia | 409 MiB | 1.4 GiB | 0.6 GiB | 5.9 GiB | 11 min |
| Philippines | 584 MiB | 1.5 GiB | 0.6 GiB | 6.2 GiB | 12 min |
| Germany, Bavaria | 816 MiB | 1.1 GiB | 0.5 GiB | 5.0 GiB | 12 min |
| Arizona | 290 MiB | 0.8 GiB | 0.3 GiB | 3.2 GiB | 12 min |
| Taiwan | 313 MiB | 0.6 GiB | 0.3 GiB | 2.4 GiB | 13 min |
| Quebec | 1106 MiB | 0.6 GiB | 0.3 GiB | 6.1 GiB | 13 min |
| Germany, North Rhine-Westphalia | 873 MiB | 0.9 GiB | 0.5 GiB | 4.3 GiB | 14 min |
| Georgia | 341 MiB | 1.3 GiB | 0.6 GiB | 5.2 GiB | 14 min |
| North Carolina | 410 MiB | 1.7 GiB | 0.8 GiB | 6.9 GiB | 15 min |
| Washington | 348 MiB | 1.0 GiB | 0.4 GiB | 4.1 GiB | 15 min |
| Gulf Cooperation Council | 244 MiB | 1.7 GiB | 0.7 GiB | 6.2 GiB | 16 min |
| Netherlands | 1343 MiB | 0.9 GiB | 0.4 GiB | 6.4 GiB | 16 min |
| South Korea | 277 MiB | 1.3 GiB | 0.6 GiB | 4.7 GiB | 17 min |
| Ontario | 978 MiB | 0.8 GiB | 0.4 GiB | 6.2 GiB | 17 min |
| India, western zone | 211 MiB | 1.8 GiB | 0.8 GiB | 6.7 GiB | 18 min |
| Thailand | 314 MiB | 2.5 GiB | 1.1 GiB | 9.4 GiB | 20 min |
| India, eastern zone | 236 MiB | 2.3 GiB | 0.9 GiB | 8.3 GiB | 21 min |
| Poland | 2016 MiB | 2.4 GiB | 1.1 GiB | 10.2 GiB | 22 min |
| Indiana | 191 MiB | 1.0 GiB | 0.5 GiB | 4.0 GiB | 24 min |
| Vietnam | 316 MiB | 3.1 GiB | 1.3 GiB | 12.0 GiB | 25 min |
| Ohio | 311 MiB | 1.6 GiB | 0.7 GiB | 6.2 GiB | 25 min |
| Australia | 927 MiB | 1.9 GiB | 0.8 GiB | 8.0 GiB | 26 min |
| Brazil, South | 409 MiB | 1.7 GiB | 0.7 GiB | 6.4 GiB | 26 min |
| Michigan | 301 MiB | 1.3 GiB | 0.6 GiB | 5.3 GiB | 26 min |
| Florida | 629 MiB | 1.8 GiB | 0.8 GiB | 7.3 GiB | 29 min |
| Illinois | 345 MiB | 1.3 GiB | 0.6 GiB | 4.9 GiB | 29 min |
| India, central zone | 335 MiB | 2.9 GiB | 1.2 GiB | 10.4 GiB | 32 min |
| Spain | 1427 MiB | 2.5 GiB | 1.1 GiB | 10.9 GiB | 33 min |
| Egypt | 170 MiB | 1.7 GiB | 0.8 GiB | 5.9 GiB | 35 min |
| India, northern zone | 214 MiB | 2.4 GiB | 1.0 GiB | 8.7 GiB | 39 min |
| Turkey | 621 MiB | 2.8 GiB | 1.2 GiB | 9.9 GiB | 40 min |
| Great Britain | 2092 MiB | 3.6 GiB | 1.7 GiB | 14.7 GiB | 40 min |
| California | 1272 MiB | 2.8 GiB | 1.3 GiB | 11.3 GiB | 49 min |
| Brazil, Southeast | 822 MiB | 3.5 GiB | 1.5 GiB | 13.5 GiB | 51 min |
| Texas | 692 MiB | 3.3 GiB | 1.5 GiB | 12.7 GiB | 53 min |
| India, southern zone | 533 MiB | 4.0 GiB | 1.7 GiB | 14.3 GiB | 56 min |
| France | 4870 MiB | 6.4 GiB | 2.9 GiB | 15.0 GiB | 81 min |
| Indonesia | 1660 MiB | 5.9 GiB | 2.5 GiB | 15.0 GiB | 83 min |
| United States, Northeast | 1724 MiB | 5.3 GiB | 2.4 GiB | 14.7 GiB | 91 min |
| Mexico | 617 MiB | 5.0 GiB | 2.2 GiB | 14.7 GiB | 114 min |
| Japan | 2446 MiB | 7.6 GiB | 3.4 GiB | 14.9 GiB | 258 min |
| Italy, Centre (`itcentro`) | — | — | — | — | — |

The October measurements predate the addition of central Italy. The `itcentro` dataset covers
Tuscany, Umbria, Marche and Lazio, including Florence, where the web routing demos are set.

`extract` uses the most memory. Usage depends on the road network: Vietnam needs more
memory than Australia even though its extract is about a third of the size. Run a test build to measure memory usage for each new country.
Indonesia, Japan, France, Great Britain, Mexico and the US Northeast are at the limit of what these
runners can hold: all reach about 15 GiB in `extract`, and Japan's `contract` takes over two and a half
hours, which leaves about 90 minutes of the job's 350 minute timeout. If a build exceeds the runner’s limits,
it fails and readers continue using the most recent published version.

The whole of India and Brazil and the US Midwest and South lost their runner, which is how running out of
memory shows up. The US West built in 187 minutes, but its 8.01 GiB dataset is over osrm-server's default
`OSRM_MAX_LOADED_GB` of 8, so it could not be served. These are built as smaller Geofabrik regions instead.

A region is its own dataset, so **a route cannot cross its border**, and a reader has to pick the code for
the coordinates it has. Prefer the largest region that fits, so that a metropolitan area stays in one
dataset: that is why the US Northeast is whole. Washington D.C. is the known gap, split between Virginia
and Maryland, with the district itself not built. Only the regions in [countries.yml](countries.yml) are
built: most US states and India's north-eastern zone, for example, are not.

Geofabrik publishes no `.md5` for the whole of Germany and sends its extract to a mirror, so Germany is built
by state.

## License

The code in this repository is under the [Apache License 2.0](LICENSE). That license does not cover the
datasets.

The datasets are databases derived from [OpenStreetMap](https://www.openstreetmap.org/copyright) data,
© OpenStreetMap contributors, and are made available under the
[Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Anyone who uses them, or
shows routes, distances or anything else produced from them, must give that attribution, and a database
derived from them stays under the ODbL. Each `latest.json` and each archive's `NOTICE.txt` carries the license
and attribution.

The extracts come from [Geofabrik](https://download.geofabrik.de)'s download server. A dataset is rebuilt from
its extract with the unmodified car profile that ships with `osrm-bindings`, or for a motorcycle dataset with
[profiles/motorcycle.lua](profiles/motorcycle.lua) on top of it, so the manifest's `source_url`, `source_md5`,
`osrm_version`, `algorithm` and `profile_sha256` together with this repository are enough to reproduce it.
[OSRM](https://github.com/Project-OSRM/osrm-backend) and its profiles are under the BSD 2-Clause License.
