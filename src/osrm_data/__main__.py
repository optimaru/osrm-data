"""Command line entry point used by the nightly workflow.

python -m osrm_data matrix                    print every (country, profile) as a JSON array
python -m osrm_data matrix --only "kr jp"     the same for a subset, rejecting unknown codes
python -m osrm_data build kr --bucket NAME    build kr in the workdir if its extract changed
python -m osrm_data build kr                  build without touching S3
python -m osrm_data build kr --profile motorcycle
                                              build another profile (car by default)
python -m osrm_data publish kr --bucket NAME  upload what build left in the workdir
"""

import argparse
import json
import os
import shutil
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from osrm_data.config import PROFILES, Country, dataset_key, load_countries
from osrm_data.pipeline import OSRM_VERSION, build, profile_digest, resolve
from osrm_data.store import Manifest, Store, manifest_for

COUNTRIES_FILE = Path(__file__).parents[2] / "countries.yml"
MANIFEST_FILE = "manifest.json"


def is_current(manifest: Manifest | None, country: Country, md5: str, profile: str = "car") -> bool:
    return (
        manifest is not None
        and manifest.source_md5 == md5
        and manifest.algorithm == country.algorithm
        and manifest.osrm_version == OSRM_VERSION
        and manifest.profile_sha256 == profile_digest(profile)
    )


def workdir_for(workdir: Path, country: Country, profile: str) -> Path:
    return workdir / (country.code if profile == "car" else f"{country.code}-{profile}")


def summarize(
    country: Country, status: str, stages: dict[str, dict[str, float]] | None = None, profile: str = "car"
) -> None:
    lines = [f"### {country.name} ({dataset_key(country.code, profile)}): {status}", ""]
    if stages:
        lines += ["| stage | seconds | peak RSS so far (MiB) |", "| --- | --- | --- |"]
        lines += [f"| {name} | {s['seconds']} | {s['peak_rss_mib']} |" for name, s in stages.items()]
    text = "\n".join(lines) + "\n"
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as file:
            file.write(text)


def run_build(country: Country, bucket: str | None, workdir: Path, force: bool, profile: str = "car") -> str:
    target = workdir_for(workdir, country, profile)
    shutil.rmtree(target, ignore_errors=True)
    extract = resolve(country.url)
    latest = Store(bucket).latest(dataset_key(country.code, profile)) if bucket else None
    if bucket and not force and is_current(latest, country, extract.md5, profile):
        summarize(country, "unchanged, skipped", profile=profile)
        return "skipped"

    result = build(country, extract, target, profile)
    now = datetime.now(UTC)
    manifest = manifest_for(
        code=country.code,
        version=now.strftime("%Y%m%dT%H%M%SZ"),
        algorithm=country.algorithm,
        osrm_version=OSRM_VERSION,
        archive=result.archive,
        dataset_bytes=result.dataset_bytes,
        source_url=extract.url,
        source_md5=extract.md5,
        built_at=now.isoformat(),
        stages=result.stages,
        profile=profile,
        profile_sha256=profile_digest(profile),
    )
    text = json.dumps(asdict(manifest), indent=2)
    print(text)
    (target / MANIFEST_FILE).write_text(text)
    summarize(country, "built", result.stages, profile)
    return "built"


def run_publish(country: Country, bucket: str, workdir: Path, profile: str = "car") -> str:
    """Uploads what build left behind.

    A separate command so the job can take new credentials first: they last an
    hour, and a large country takes longer than that to build.
    """
    target = workdir_for(workdir, country, profile)
    manifest_file = target / MANIFEST_FILE
    if not manifest_file.exists():
        return "skipped"
    manifest = Manifest(**json.loads(manifest_file.read_text()))
    Store(bucket).publish(target / f"{country.code}.tar.zst", manifest)
    summarize(country, "published", profile=profile)
    return "published"


def main() -> None:
    parser = argparse.ArgumentParser(prog="osrm_data")
    commands = parser.add_subparsers(dest="command", required=True)
    matrix_command = commands.add_parser("matrix")
    matrix_command.add_argument("--only", default="", help="space-separated country codes")
    build_command = commands.add_parser("build")
    build_command.add_argument("code")
    build_command.add_argument("--bucket", help="skip the build if this bucket holds the current extract")
    build_command.add_argument("--workdir", type=Path, default=Path("work"))
    build_command.add_argument("--force", action="store_true", help="rebuild even if the extract is unchanged")
    build_command.add_argument("--profile", choices=PROFILES, default="car")
    publish_command = commands.add_parser("publish")
    publish_command.add_argument("code")
    publish_command.add_argument("--bucket", required=True)
    publish_command.add_argument("--workdir", type=Path, default=Path("work"))
    publish_command.add_argument("--profile", choices=PROFILES, default="car")
    args = parser.parse_args()

    countries = load_countries(COUNTRIES_FILE)
    if args.command == "matrix":
        only = args.only.split()
        if unknown := set(only) - set(countries):
            parser.error(f"unknown countries: {sorted(unknown)}")
        codes = only or sorted(countries)
        print(json.dumps([{"country": code, "profile": p} for code in codes for p in countries[code].profiles]))
    elif args.command == "build":
        run_build(countries[args.code], args.bucket, args.workdir, args.force, args.profile)
    else:
        run_publish(countries[args.code], args.bucket, args.workdir, args.profile)


if __name__ == "__main__":
    main()
