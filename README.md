# osrm-data

This repository builds [OSRM](https://project-osrm.org) road-network datasets for car and motorcycle routing, one of
each per country or region in [countries.yml](countries.yml), and for walking in Korea, and publishes them to S3. optimaru's routing server loads
them for the travel-time and distance matrices and route geometry of the [optimaru](https://optimaru.com) API.

A nightly workflow, for each country and profile:

1. resolves Geofabrik's `-latest` link to a dated extract such as `south-korea-261122.osm.pbf` and its `.md5`;
2. stops when nothing changed: the extract, the OSRM version, the algorithm or our own profile (`profile_sha256`);
3. downloads, builds and publishes the dataset. A failed request is retried up to four times.

## Published layout

```
<code>/latest.json                 manifest, written last
<code>/<version>/<code>.tar.zst    immutable dataset (the three most recent versions are retained)
<profile>/<code>/...               the same for a profile other than car, such as motorcycle/kr/latest.json
```

- Versions are UTC build timestamps.
- `latest.json` records the archive's key, SHA-256 and sizes, the OSRM version, the algorithm, the profile, the source
  extract's URL and MD5, the build time, the time and peak memory of each stage, and the license and attribution.
- Load a dataset with the `osrm-bindings` version in `osrm_version`; the data format can change between releases.
- Files only preprocessing needs are left out. Every archive has a `NOTICE.txt` with the license and attribution.

## Build locally

```sh
uv sync
uv run python -m osrm_data build kr --workdir /tmp/osrm   # build locally without uploading
uv run python -m osrm_data build kr --profile motorcycle --workdir /tmp/osrm   # another profile, see below
uv run pytest -m "not e2e"                                # -m e2e runs the real toolchain on Monaco
uv run pytest -m "not e2e" --cov --cov-report=term-missing   # line coverage per file, misses listed
uv run --group precommit pre-commit run --all-files       # what CI runs: ruff, codespell, ty and all tests
```

CI fails when line or function coverage falls below `min-lines` / `min-functions` in the workflow; raise them when
coverage goes up.

## Profiles

A profile decides which ways a vehicle may use and how fast. `car` and `foot` are OSRM's stock profiles.
[profiles/motorcycle.lua](profiles/motorcycle.lua) is for delivery motorcycles: it loads the stock car profile and changes
only what differs.

| | Motorcycle profile |
| --- | --- |
| Access tags | `motorcycle`, then `motor_vehicle`, `vehicle`, `access`, and turn restrictions that name motorcycles |
| Motorways, `motorroad=yes` | avoided unless `motorcycle` or `motor_vehicle` is `yes`, `designated` or `permissive` |
| Vehicle | 1.5 m high, 0.9 m wide, 2.2 m long, 300 kg; at most 80 km/h; half the U-turn penalty |
| Main roads | at most 40 km/h on primary, 35 on secondary and 32 on tertiary roads, even where the speed limit is higher |
| Side streets | residential and unclassified 28 km/h, service 20, living street 18; alleys are not penalized |
| Traffic lights | 15 seconds instead of 2 |

- Every profile is a dataset of its own, with its own build job and prefix.
- A country gets the profiles in its `profiles` entry, or the top-level `profiles` (`[car, motorcycle]`).
  Korea also gets `foot`: delivery planning uses it to find doors a driver can walk between.
- Locally, `build kr --profile motorcycle` builds in `<workdir>/kr-motorcycle`, and
  `publish kr --profile motorcycle --bucket NAME` with the same `--workdir` uploads it.

## Add a country

1. Add an entry to [countries.yml](countries.yml). The code is 2 to 16 lowercase letters or digits (the routing server
   requires it): the ISO country code, then the subdivision for a region (`usca`, `deby`), or a word where the
   subdivision has no code (`usnortheast`, `insouth`).
2. Run the `nightly build` workflow by hand for the new code with `upload` disabled.
3. Check the time and peak memory in the job summary against the runner's limits, and the dataset size against the memory
   budget of the routing server that serves it.
4. Add the country to the table below.

## Capacity

Builds run on GitHub-hosted runners with 16 GB of memory and four cores, plus 16 GB of swap. Measured for
the car profile with OSRM 26.10.0 and the `ch` algorithm in October 2026:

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

`itcentro` covers Tuscany, Umbria, Marche and Lazio, with Florence, where the web routing demos are set. It was added
after the measurements.

- `extract` uses the most memory, and the need depends on the road network more than on the extract's size: always run a
  test build.
- Indonesia, Japan, France, Great Britain, Mexico and the US Northeast are at the limit: about 15 GiB in `extract`.
  Japan's car build leaves about 90 minutes of the job's 350 minute timeout. When a build fails, readers keep the last
  published version.
- Too large for one build, so split into Geofabrik regions: India, Brazil, the US Midwest and South (out of memory) and
  the US West (its 8.01 GiB is over the routing server's default memory budget of 8 GB). Germany is built by state
  because Geofabrik publishes no `.md5` for the whole.
- **A route cannot cross a region's border**, and a reader picks the code for its coordinates. Prefer the largest region
  that fits, so a metropolitan area stays in one dataset.
- Not built: Washington D.C. (its area is split between Virginia and Maryland), most US states, India's north-eastern
  zone.

## License

The code in this repository is under the [Apache License 2.0](LICENSE). That license does not cover the
datasets.

The datasets are derived from [OpenStreetMap](https://www.openstreetmap.org/copyright) data, © OpenStreetMap
contributors, and are available under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
Anyone who uses them, or shows routes, distances or anything else produced from them, must give that attribution, and a
database derived from them stays under the ODbL.

The extracts come from [Geofabrik](https://download.geofabrik.de). The manifest's `source_url`, `source_md5`,
`osrm_version`, `algorithm` and `profile_sha256` together with this repository are enough to reproduce a dataset.
[OSRM](https://github.com/Project-OSRM/osrm-backend) and its profiles are under the BSD 2-Clause License.
