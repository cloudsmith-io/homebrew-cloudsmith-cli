#!/usr/bin/env python3
# Copyright 2026 Cloudsmith Ltd
#
# Move Formula/cloudsmith-cli.rb to a Cloudsmith CLI release.
#
# Reads the sha256 of each platform from the SHA256SUMS asset of the GitHub
# release, and checks each published download against it before it writes the
# formula. Removes the revision line, because a new version starts at revision 0.
# Changes nothing when the formula pins that version or a newer one.
#
# Usage: scripts/bump-cli-version.py VERSION | --verify
import hashlib
import importlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

render_formula_version = importlib.import_module("render-formula-version")

FORMULA_PATH = "Formula/cloudsmith-cli.rb"
SHA256SUMS_URL = "https://github.com/cloudsmith-io/cloudsmith-cli/releases/download/v{version}/SHA256SUMS"
VERSION = re.compile(r"\d+\.\d+\.\d+")
REVISION_LINE = re.compile(r"^  revision \d+\n", re.MULTILINE)
ARCHIVE_TARGET = re.compile(
    r'^\s*url ".*/cloudsmith-[\d.]+-([\w-]+)\.tar\.gz"$', re.MULTILINE
)
SUMS_LINE = re.compile(
    r"^([0-9a-f]{64})  cloudsmith-[\d.]+-([\w-]+)\.tar\.gz$", re.MULTILINE
)
DOWNLOAD = re.compile(r'^\s*url "(.+)"\n\s*sha256 "([0-9a-f]{64})"$', re.MULTILINE)
HTTP_TIMEOUT_SECONDS = 60
DOWNLOAD_ATTEMPTS = 10
RETRY_DELAY_SECONDS = 30


def version_key(version):
    return tuple(int(part) for part in version.split("."))


def needs_bump(formula, version):
    """Return True when version is newer than the version that formula pins."""
    pinned_version = render_formula_version.VERSION_LINE.search(formula).group(1)
    return version_key(version) > version_key(pinned_version)


def bump(formula, version, sha256sums):
    """Return formula moved to version."""
    shas = {target: sha256 for sha256, target in SUMS_LINE.findall(sha256sums)}
    missing = set(ARCHIVE_TARGET.findall(formula)) - shas.keys()
    if missing:
        raise SystemExit(f"SHA256SUMS has no sha256 for {', '.join(sorted(missing))}")
    return render_formula_version.rewrite(REVISION_LINE.sub("", formula), version, shas)


def fetch(url):
    """Return the body at url, and try again while the release syncs."""
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_SECONDS) as response:
                return response.read()
        except OSError as error:
            last_error = error
            print(f"attempt {attempt}: {url} is not ready", file=sys.stderr)
            if attempt < DOWNLOAD_ATTEMPTS:
                time.sleep(RETRY_DELAY_SECONDS)
    raise SystemExit(f"cannot download {url}: {last_error}")


def verify_downloads(formula, version):
    """Check the exact bytes that Homebrew will pin against the signed release."""
    repo = "cloudsmith-io/cloudsmith-cli"
    tag = f"v{version}"
    downloads = DOWNLOAD.findall(formula)
    archive_section = formula.split("  livecheck do", 1)[0]
    urls = re.findall(r"^\s*url\s", archive_section, re.MULTILINE)
    if not downloads or len(downloads) != len(urls) or len(urls) != len(ARCHIVE_TARGET.findall(formula)):
        raise SystemExit("missing formula download or checksum")
    with tempfile.TemporaryDirectory() as directory:
        bundle = Path(directory, "attestation.json")
        bundle.write_bytes(fetch(f"https://github.com/{repo}/releases/download/{tag}/attestation.json"))
        for url, expected in downloads:
            name = url.rsplit("/", 1)[-1]
            if not re.fullmatch(rf"cloudsmith-{re.escape(version)}-[\w-]+\.tar\.gz", name):
                raise SystemExit(f"unexpected archive name {name}")
            archive = Path(directory, name)
            data = fetch(url)
            if hashlib.sha256(data).hexdigest() != expected:
                raise SystemExit(f"checksum mismatch for {url}")
            archive.write_bytes(data)
            result = subprocess.run(
                [
                    "gh", "attestation", "verify", str(archive),
                    "--bundle", str(bundle), "--repo", repo,
                    "--signer-workflow", f"{repo}/.github/workflows/provenance.yml",
                    "--source-ref", f"refs/tags/{tag}", "--deny-self-hosted-runners",
                    "--format", "json",
                ],
                check=True, stdout=subprocess.PIPE, text=True,
            )
            if not any(
                subject["name"] == name and subject["digest"]["sha256"] == expected
                for proof in json.loads(result.stdout)
                for subject in proof["verificationResult"]["statement"]["subject"]
            ):
                raise SystemExit(f"no matching signed subject for {name}")
            print(f"verified {url}", file=sys.stderr)


def main():
    if sys.argv[1:] == ["--verify"]:
        formula = Path(FORMULA_PATH).read_text(encoding="utf-8")
        version = render_formula_version.VERSION_LINE.search(formula).group(1)
        verify_downloads(formula, version)
        return
    if len(sys.argv) != 2 or not VERSION.fullmatch(sys.argv[1]):
        raise SystemExit(f"usage: {sys.argv[0]} MAJOR.MINOR.PATCH | --verify")
    version = sys.argv[1]

    with open(FORMULA_PATH, encoding="utf-8") as formula_file:
        formula = formula_file.read()
    if not needs_bump(formula, version):
        print(
            f"{FORMULA_PATH} already pins Cloudsmith CLI {version} or newer",
            file=sys.stderr,
        )
        return
    sha256sums = fetch(SHA256SUMS_URL.format(version=version)).decode()
    bumped = bump(formula, version, sha256sums)
    verify_downloads(bumped, version)
    with open(FORMULA_PATH, "w", encoding="utf-8") as formula_file:
        formula_file.write(bumped)


if __name__ == "__main__":
    main()
