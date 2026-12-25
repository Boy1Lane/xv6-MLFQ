#!/usr/bin/env python3
"""Verify xv6 bundles and manage a local, rollback-capable QEMU installation."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

STATE = Path(".xv6-releases")
REQUIRED = {"kernel-mlfq", "kernel-rr", "fs.img", "BUILD_INFO.txt"}
NUMBER = r"(?:0|[1-9][0-9]*)"
PRE = rf"(?:{NUMBER}|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"


def version(value):
    if len(value) > 128 or not re.fullmatch(
        rf"v{NUMBER}\.{NUMBER}\.{NUMBER}(?:-{PRE}(?:\.{PRE})*)?", value
    ):
        raise ValueError("Expected a tag like v1.2.3 or v1.2.3-rc.1")
    return value


def filename(tag):
    return f"xv6-edr-mlfq-{version(tag)}-riscv64.tar.gz"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(directory, tag):
    name = filename(tag)
    sha = digest(directory / name)
    if (directory / "SHA256SUMS").read_text().strip() != f"{sha}  {name}":
        raise ValueError(f"Invalid checksum or filename for {tag}")
    return sha


def unpack(archive, tag, dest):
    # Extract only fixed regular files into a fresh directory. Never follow tar paths.
    dest.mkdir()
    seen = set()
    with tarfile.open(archive, "r:gz") as bundle:
        for member in bundle:
            name = member.name.removeprefix("./")
            if name not in REQUIRED:
                continue
            if not member.isfile() or name in seen or member.size <= 0:
                raise ValueError(f"Invalid release entry: {name}")
            with bundle.extractfile(member) as src, (dest / name).open("xb") as out:
                shutil.copyfileobj(src, out)
            seen.add(name)
    if seen != REQUIRED:
        raise ValueError(f"Missing release entries: {sorted(REQUIRED - seen)}")
    if f"version={tag}" not in (dest / "BUILD_INFO.txt").read_text().splitlines():
        raise ValueError("Version mismatch in BUILD_INFO.txt")


def download(directory, tag, repo):
    subprocess.run(["gh", "release", "download", tag, "--repo", repo, "--dir", directory,
                    "--pattern", filename(tag), "--pattern", "SHA256SUMS"], check=True)
    subprocess.run(["gh", "attestation", "verify", directory / filename(tag), "--repo", repo,
                    "--source-ref", f"refs/tags/{tag}",
                    "--signer-workflow", f"{repo}/.github/workflows/release.yml"], check=True)


def activate(state, candidate, work):
    tag, sha = candidate["tag"], candidate["sha"]
    archive = STATE / f"{sha}.tar.gz"
    if digest(archive) != sha:
        raise ValueError("Cached archive checksum mismatch")
    unpack(archive, tag, work / "candidate")
    subprocess.run([sys.executable, "scripts/test-xv6.py", "smoke",
                    "--prebuilt", work / "candidate"], check=True)
    if candidate != state.get("current"):
        updated = {"current": candidate, "previous": state.get("current")}
        pending = work / "state.json"
        pending.write_text(json.dumps(updated, indent=2) + "\n")
        os.replace(pending, STATE / "state.json")
    print(f"Active release: {tag} ({sha})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-version").add_argument("tag", type=version)
    extract = commands.add_parser("unpack")
    extract.add_argument("tag", type=version)
    extract.add_argument("destination", type=Path)
    extract.add_argument("--dist", type=Path, default=Path("dist"))
    deploy = commands.add_parser("deploy")
    deploy.add_argument("tag", type=version)
    source = deploy.add_mutually_exclusive_group()
    source.add_argument("--repo", default="Boy1Lane/xv6-edr-mlfq")
    source.add_argument("--local", type=Path, help="Trusted local build directory, no GH attestation")
    commands.add_parser("rollback")
    commands.add_parser("boot").add_argument("--mode", choices=["mlfq", "rr"], default="mlfq")
    args = parser.parse_args()
    if args.command == "check-version":
        return
    if args.command == "unpack":
        verify(args.dist, args.tag)
        unpack(args.dist / filename(args.tag), args.tag, args.destination)
        return

    STATE.mkdir(exist_ok=True)
    record = STATE / "state.json"
    state = json.loads(record.read_text()) if record.exists() else {}
    with tempfile.TemporaryDirectory(dir=STATE) as temp:
        work = Path(temp)
        if args.command == "deploy":
            source_dir = args.local or work
            if not args.local:
                download(work, args.tag, args.repo)
            sha = verify(source_dir, args.tag)
            # Check the staged bytes before replacing any previously verified cache entry.
            pending = work / "verified.tar.gz"
            shutil.copyfile(source_dir / filename(args.tag), pending)
            if digest(pending) != sha:
                raise ValueError("Bundle changed during staging")
            os.replace(pending, STATE / f"{sha}.tar.gz")
            activate(state, {"tag": args.tag, "sha": sha}, work)
        elif args.command == "rollback":
            if not state.get("previous"):
                raise ValueError("No previous verified release")
            activate(state, state["previous"], work)
        else:
            if not state.get("current"):
                raise ValueError("Deploy a release before booting")
            current = state["current"]
            archive = STATE / (current["sha"] + ".tar.gz")
            if digest(archive) != current["sha"]:
                raise ValueError("Cached archive checksum mismatch")
            image = work / "boot"
            unpack(archive, current["tag"], image)
            subprocess.run(["make", "qemu-prebuilt", "TOOLPREFIX=riscv64-unknown-elf-",
                            f"QEMU_KERNEL={image / ('kernel-' + args.mode)}",
                            f"QEMU_DISK={image / 'fs.img'}"], check=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Release operation failed: {exc}")
