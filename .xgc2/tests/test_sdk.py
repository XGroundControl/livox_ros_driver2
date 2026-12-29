# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
"""SDK input gate tests using only explicitly synthetic local inputs."""
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest


PRODUCT = "livox_ros_driver2"
ROOT = Path(__file__).resolve().parents[2]
TEST_COMMIT = "1" * 40
FAKE_SDK_NOTICE = b"SYNTHETIC SDK TEST NOTICE - NOT A DISTRIBUTION LICENSE\n"
FAKE_HEADER_NOTICE = b"/* SYNTHETIC SDK TEST BANNER\n * Copyright TEST FIXTURE\n */\n"
FAKE_JSON_NOTICE = b"SYNTHETIC RapidJSON TEST NOTICE - NOT A DISTRIBUTION LICENSE\n"


def load_tool(repo):
    spec = importlib.util.spec_from_file_location("sdk_input", repo / ".xgc2/scripts/sdk_input.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def make_archive(path, *, commit=TEST_COMMIT, missing_notice=False, bad_name=None, symlink=False):
    with tarfile.open(path, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": commit}) as archive:
        entries = {"CMakeLists.txt": b"# Synthetic source fixture only\n",
                   "LICENSE": FAKE_SDK_NOTICE,
                   "fixture.h": FAKE_HEADER_NOTICE + b"int sdk_fixture(void);\n"}
        if missing_notice:
            del entries["LICENSE"]
        if bad_name:
            entries[bad_name] = b"unexpected path\n"
        for name, data in entries.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
        if symlink:
            member = tarfile.TarInfo("unsafe-link")
            member.type = tarfile.SYMTYPE
            member.linkname = "/tmp"
            archive.addfile(member)


def fixture(repo, archive):
    tool = load_tool(repo)
    lockfile = repo / ".xgc2/sdk-input.json"
    lock = json.loads(lockfile.read_bytes())
    lock.update(commit=TEST_COMMIT, archive_sha256=tool.sha(archive.read_bytes()),
                sdk_notices=["LICENSE"], sdk_header_notices={"fixture.h": 3})
    if lock["ros_package"] == "livox_ros_driver2":
        path = "3rdparty/rapidjson/license.txt"
        (repo / path).write_bytes(FAKE_JSON_NOTICE)
        lock["driver_notices"][path] = tool.sha(FAKE_JSON_NOTICE)
    lockfile.write_text(json.dumps(lock))
    return tool, lock


class SourceGate(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.top = Path(temporary.name)
        self.repo = self.top / "product"
        self.repo.mkdir()
        for rel in (".xgc2/sdk-input.json", ".xgc2/scripts/sdk_input.py",
                    *json.loads((ROOT / ".xgc2/sdk-input.json").read_bytes())["driver_notices"]):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.repo / rel)
        self.archive = self.top / "fixture-sdk.tar"
        self.out = self.top / "sdk-src"

    def test_missing_locked_input_refuses_to_build_or_stage_a_candidate(self):
        product = PRODUCT
        repo = ROOT
        script = repo / ".xgc2/scripts/build_debs_in_docker.sh"
        work = self.top / (product + "-work")
        output = self.top / (product + "-out")
        run = subprocess.run([script, "--offline", "--sdk-archive", self.archive,
                              "--work-dir", work, "--output-dir", output], capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("required input file unavailable", run.stderr)
        self.assertFalse(work.exists() or output.exists())

    def test_verified_archive_and_mandatory_notice_extraction(self):
        make_archive(self.archive)
        tool, lock = fixture(self.repo, self.archive)
        info, driver, sdk = tool.admitted_inputs(self.archive, self.out)
        self.assertEqual(info, lock)
        self.assertEqual((self.out / "LICENSE").read_bytes(), FAKE_SDK_NOTICE)
        self.assertEqual(sdk, {"LICENSE": FAKE_SDK_NOTICE.decode(), "fixture.h": FAKE_HEADER_NOTICE.decode()})
        self.assertIn("SYNTHETIC RapidJSON", driver["3rdparty/rapidjson/license.txt"])

    def test_sha_mismatch_rejected_before_unpack(self):
        make_archive(self.archive)
        tool, _ = fixture(self.repo, self.archive)
        with self.archive.open("ab") as file:
            file.write(b"mutation")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            tool.admitted_inputs(self.archive, self.out)
        self.assertFalse(self.out.exists())

    def test_archive_commit_must_match_lock_even_with_matching_digest(self):
        make_archive(self.archive, commit="2" * 40)
        tool, _ = fixture(self.repo, self.archive)
        with self.assertRaisesRegex(ValueError, "commit mismatch"):
            tool.admitted_inputs(self.archive, self.out)
        self.assertFalse(self.out.exists())

    def test_mandatory_sdk_notice_cannot_be_missing(self):
        make_archive(self.archive, missing_notice=True)
        tool, _ = fixture(self.repo, self.archive)
        with self.assertRaisesRegex(ValueError, "required SDK notice unavailable: LICENSE"):
            tool.admitted_inputs(self.archive, self.out)
        self.assertFalse(self.out.exists())

    def test_bad_archive_paths_or_links_never_extract(self):
        for args in ({"bad_name": "../escaped"}, {"bad_name": "/tmp/escaped"}, {"symlink": True}):
            with self.subTest(args=args):
                make_archive(self.archive, **args)
                tool, _ = fixture(self.repo, self.archive)
                with self.assertRaisesRegex(ValueError, "unsafe entry"):
                    tool.admitted_inputs(self.archive, self.out)
                self.assertFalse(self.out.exists())

    def test_rapidjson_missing_or_dropped_from_driver_lock_is_refused(self):
        make_archive(self.archive)
        tool, lock = fixture(self.repo, self.archive)
        path = "3rdparty/rapidjson/license.txt"
        (self.repo / path).unlink()
        with self.assertRaisesRegex(ValueError, "required input file unavailable: license.txt"):
            tool.admitted_inputs(self.archive, self.out)
        del lock["driver_notices"][path]
        (self.repo / ".xgc2/sdk-input.json").write_text(json.dumps(lock))
        with self.assertRaisesRegex(ValueError, "omits a required driver notice"):
            tool.admitted_inputs(self.archive, self.out)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
