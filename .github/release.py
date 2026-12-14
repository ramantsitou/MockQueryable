import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

PACKAGES = {"MockQueryable." + name for name in
            ("Core", "EntityFrameworkCore", "FakeItEasy", "Moq", "NSubstitute")}


def version_from_tag(tag):
    number = r"(?:0|[1-9][0-9]*)"
    identifier = rf"(?:{number}|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    if not re.fullmatch(rf"v{number}\.{number}\.{number}(-{identifier}(\.{identifier})*)?", tag):
        raise SystemExit(f"Invalid release tag: {tag}")
    return tag[1:]


def validate(directory, version, commit):
    expected = {f"{name}.{version}.nupkg" for name in PACKAGES}
    actual = {p.name for p in directory.glob("*.nupkg")}
    if actual != expected:
        raise SystemExit(f"Unexpected package set: {actual ^ expected}")
    for name in sorted(PACKAGES):
        with ZipFile(directory / f"{name}.{version}.nupkg") as package:
            meta = ET.fromstring(package.read(f"{name}.nuspec")).find("{*}metadata")
            if (meta.findtext("{*}id") != name or meta.findtext("{*}version") != version
                    or meta.find("{*}repository").get("commit") != commit):
                raise SystemExit(f"Incorrect package identity or commit: {name}")
            for dep in meta.iter("{*}dependency"):
                if dep.get("id") in PACKAGES and dep.get("version") != version:
                    raise SystemExit(f"Incorrect internal dependency in {name}: {dep.attrib}")
            print(f"Validated {name} {version} at {commit}")


def contents(package):
    # NuGet adds a repository signature after upload.
    return {path: package.read(path) for path in package.namelist() if path != ".signature.p7s"}


def verify_publication(directory, version):
    pending = PACKAGES.copy()
    deadline = time.monotonic() + 1800
    while pending and time.monotonic() < deadline:
        for name in sorted(pending):
            package_id, v = name.lower(), version.lower()
            url = f"https://api.nuget.org/v3-flatcontainer/{package_id}/{v}/{package_id}.{v}.nupkg"
            try:
                with urllib.request.urlopen(url, timeout=15) as response:
                    data = response.read()
            except (urllib.error.URLError, TimeoutError) as error:
                print(f"Waiting for {name}: {error}", flush=True)
                continue
            with ZipFile(BytesIO(data)) as remote, ZipFile(directory / f"{name}.{version}.nupkg") as local:
                if contents(remote) != contents(local):
                    raise SystemExit(f"NuGet contents differ for {name} {version}")
            pending.remove(name)
            print(f"Verified NuGet download: {name} {version}", flush=True)
        if pending:
            time.sleep(30)
    if pending:
        raise SystemExit(f"NuGet publication not confirmed: {sorted(pending)}")


if __name__ == "__main__":
    action, tag = sys.argv[1:3]
    version = version_from_tag(tag)
    if action == "version":
        print(version)
    elif action == "validate":
        validate(Path(sys.argv[3]), version, sys.argv[4])
    elif action == "verify":
        verify_publication(Path(sys.argv[3]), version)
    else:
        raise SystemExit("Unknown action")
