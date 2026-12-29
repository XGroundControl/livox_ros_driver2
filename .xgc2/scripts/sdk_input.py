#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""Offline SDK source admission and matching Debian notice assembly."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import shlex
import sys
import tarfile


REPO = Path(__file__).resolve().parents[2]
ARCHIVE_LIMIT = 128 * 1024 * 1024
NOTICE_LIMIT = 1024 * 1024


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def hex_id(value, n):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{%d}" % n, value) is not None


def safe_path(name):
    return (isinstance(name, str) and name.isprintable() and "\\" not in name
            and all(part not in ("", ".", "..") for part in name.split("/")))


def limited_read(path, limit):
    require(path.is_file(), f"required input file unavailable: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit, f"empty or oversized input: {path.name}")
    return data


def notice_text(data):
    text = data.decode("utf-8").replace("\r\n", "\n")
    require(text.strip() and "\x00" not in text and "\r" not in text, "invalid notice text")
    return text


def approved_lock():
    lock = json.loads((REPO / ".xgc2/sdk-input.json").read_text(encoding="utf-8"))
    require(isinstance(lock, dict) and isinstance(lock.get("driver_notices"), dict)
            and "LICENSE.txt" in lock["driver_notices"], "invalid SDK lock structure")
    require(hex_id(lock["commit"], 40) and hex_id(lock["archive_sha256"], 64),
            f"SDK source lock unapproved for {lock['repository']}")
    require(lock["repository"] in ("Livox-SDK/Livox-SDK", "Livox-SDK/Livox-SDK2"), "unexpected SDK source repository")
    return lock


def admitted_inputs(archive_path, destination=None):
    lock = approved_lock()
    paths = lock["sdk_notices"]
    require(isinstance(paths, list) and paths and all(safe_path(path) for path in paths)
            and len(set(paths)) == len(paths), "SDK source lock needs exact notice paths")
    headers = lock["sdk_header_notices"]
    require(isinstance(headers, dict) and all(safe_path(path) and type(count) is int and 0 < count <= 100
            for path, count in headers.items()) and not set(headers) & set(paths), "invalid SDK header notice paths")
    driver_notices = {}
    if lock["ros_package"] == "livox_ros_driver":
        required = {"livox_ros_driver/common/FastCRC/LICENSE.md", ".xgc2/licenses/fastcrc-file-notices.txt",
                    ".xgc2/licenses/rapidjson-1.1.0.txt", ".xgc2/licenses/rapidxml-1.13.txt",
                    ".xgc2/licenses/rapidxml-file-notice.txt"}
    else:
        required = {"3rdparty/rapidjson/license.txt"}
    required.update({"NOTICE", "LICENSES/LicenseRef-XGC-NonCommercial-1.0.txt"})
    require(required <= lock["driver_notices"].keys(), "SDK lock omits a required driver notice")
    for path, expected in lock["driver_notices"].items():
        require(safe_path(path) and hex_id(expected, 64), f"unapproved driver notice: {path}")
        data = limited_read(REPO / path, NOTICE_LIMIT)
        require(sha(data) == expected, f"driver notice digest mismatch: {path}")
        driver_notices[path] = notice_text(data)

    data = limited_read(archive_path, ARCHIVE_LIMIT)
    require(sha(data) == lock["archive_sha256"], "SDK archive SHA-256 mismatch")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as sdk:
        require(sdk.pax_headers.get("comment") == lock["commit"], "SDK archive commit mismatch")
        members = {}
        for member in sdk:
            require(safe_path(member.name) and member.name not in members
                    and (member.isdir() or member.isfile()) and not member.mode & 0o7000,
                    "SDK archive contains an unsafe entry")
            members[member.name] = member
        require("CMakeLists.txt" in members and members["CMakeLists.txt"].isfile(),
                "SDK archive must be a git archive without a path prefix with CMakeLists.txt")
        sdk_notices = {}
        for path in [*paths, *headers]:
            member = members.get(path)
            require(member is not None and member.isfile() and 0 < member.size <= NOTICE_LIMIT,
                    f"required SDK notice unavailable: {path}")
            with sdk.extractfile(member) as stream:
                text = notice_text(stream.read())
                if path in headers:
                    # A leading C/C++ notice is sometimes more specific than the SDK root notice.
                    lines = text.splitlines(keepends=True)
                    count = headers[path]
                    require(len(lines) >= count and lines[0].startswith("/*") and lines[count - 1].strip() == "*/",
                            f"unexpected SDK header notice: {path}")
                    text = "".join(lines[:count])
                sdk_notices[path] = text
        if destination is not None:
            destination.mkdir()  # no pre-existing files or links in the extraction root
            sdk.extractall(destination, members=members.values())
    return lock, driver_notices, sdk_notices


def node(root, lock):
    package = lock["ros_package"]
    return root / "opt/ros/noetic/lib" / package / (package + "_node")


def identity(lock, root):
    return {"repository": lock["repository"], "commit": lock["commit"],
            "archive_sha256": lock["archive_sha256"], "node_sha256": sha(node(root, lock).read_bytes())}


def write_copyright(lock, driver_notices, sdk_notices, root, output):
    stamp = json.loads((root / ".livox-sdk-build.json").read_text(encoding="utf-8"))
    expected = identity(lock, root)
    require(isinstance(stamp, dict) and set(stamp) == set(expected) | {"library_sha256"}
            and hex_id(stamp["library_sha256"], 64)
            and all(stamp[key] == value for key, value in expected.items()),
            "Livox SDK build stamp does not match this staged node and source lock")
    text = [f"Upstream-Name: {lock['ros_package']}",
            f"Source: https://github.com/Livox-SDK/{lock['ros_package']}",
            f"SDK-Source: https://github.com/{lock['repository']}", f"SDK-Commit: {lock['commit']}",
            f"SDK-Archive-SHA256: {lock['archive_sha256']}", f"SDK-Static-Library-SHA256: {stamp['library_sha256']}",
            "", "Driver and vendored notices (original text; CRLF normalized):",
            "The RapidJSON notice also describes files in the upstream distribution,",
            "including bin/jsonchecker sources not shipped in this driver tree.", ""]
    for label, notices in (("driver", driver_notices), (lock["repository"], sdk_notices)):
        for path, notice in notices.items():
            text.extend([f"===== {label}: {path} =====", "", notice, ""])
    output.write_text("\n".join(text), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("ref")
    sub.add_parser("prepare").add_argument("destination", type=Path)
    stamp = sub.add_parser("stamp")
    stamp.add_argument("install_root", type=Path)
    stamp.add_argument("library", type=Path)
    stamp.add_argument("link_command", type=Path)
    doc = sub.add_parser("copyright")
    doc.add_argument("install_root", type=Path)
    doc.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "ref":
            lock = approved_lock()
            print(f"https://github.com/{lock['repository']}.git {lock['commit']}")
            return
        lock, driver_notices, sdk_notices = admitted_inputs(args.archive, getattr(args, "destination", None))
        if args.command == "stamp":
            library = args.library.resolve(strict=True)
            require(library.name == lock["static_library"] and library.is_file()
                    and str(library) in shlex.split(args.link_command.read_text(encoding="utf-8")),
                    "Catkin did not link the reviewed Livox SDK static library")
            provenance = dict(identity(lock, args.install_root), library_sha256=sha(library.read_bytes()))
            (args.install_root / ".livox-sdk-build.json").write_text(json.dumps(provenance, sort_keys=True) + "\n")
        if args.command == "copyright":
            write_copyright(lock, driver_notices, sdk_notices, args.install_root, args.output)
    except (KeyError, OSError, TypeError, ValueError, tarfile.TarError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
