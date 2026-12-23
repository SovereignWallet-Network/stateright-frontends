"""Collect the license files for the two locked host builds into a release ZIP."""

import hashlib
import json
from pathlib import Path
import subprocess


def write_notices(archive):
    details = subprocess.check_output(["rustc", "-vV"], encoding="utf-8")
    target = next(
        row.split()[1] for row in details.splitlines() if row.startswith("host:")
    )
    packages = {}
    for folder in ("engine", "engine-upstream"):
        info = subprocess.check_output(
            [
                "cargo",
                "metadata",
                "--locked",
                "--format-version",
                "1",
                "--manifest-path",
                folder + "/Cargo.toml",
                "--filter-platform",
                target,
            ]
        )
        for pkg in json.loads(info)["packages"]:
            if pkg["source"]:
                packages[pkg["id"]] = pkg

    index = []
    for key, pkg in sorted(packages.items()):
        src = Path(pkg["manifest_path"]).parent
        files = sorted(
            f
            for f in src.iterdir()
            if f.is_file()
            and f.name.lower().startswith(
                ("license", "licence", "copyright", "copying", "notice", "unlicense")
            )
        )
        if (
            not files
            and (pkg["name"], pkg["version"]) in (
                ("tlx-base", "0.3.0"),
                ("tlx-base", "0.3.1"),
                ("tlx-live", "0.3.0"),
            )
            and pkg["license"] == "MIT"
        ):
            # These crate archives omit the license text from their workspace.
            # The workspace LICENSE is identical at these crate revisions:
            # https://github.com/tlaplus-x/tlx/blob/e5efd8880ed34d0f505bab0da7d4a5d16b7166c3/LICENSE
            # https://github.com/tlaplus-x/tlx/blob/6a309fe339c2d1c160bd9d361a008181c413f438/LICENSE
            files = [Path(__file__).with_name("tlx-LICENSE")]
        if not files:
            raise ValueError(f"Missing license files for {key}")
        # The original engine and TL fork share a crate name and version.
        suffix = hashlib.sha256(pkg["source"].encode()).hexdigest()[:10]
        name = f'{pkg["name"]}-{pkg["version"]}-{suffix}'
        index.append(dict(directory=name, license=pkg["license"], source=pkg["source"]))
        for f in files:
            archive.writestr(f"third-party/{name}/{f.name}", f.read_bytes())
    archive.writestr("third-party/index.json", json.dumps(index, indent=2) + "\n")
