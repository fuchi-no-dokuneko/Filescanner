import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import manifest_io
from manifest_io import (
    ManifestError,
    atomic_write_json,
    atomic_write_json_batch,
    resolve_and_verify_manifest,
)
from scan import build_manifest


REPOSITORY = Path(__file__).resolve().parents[1]


class CliSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def run_cli(self, script, *arguments):
        return subprocess.run(
            [sys.executable, str(REPOSITORY / script), *map(str, arguments)],
            cwd=self.workspace,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_scan_and_analysis_accept_valid_relative_manifest(self):
        root = self.workspace / "files"
        root.mkdir()
        (root / "one.txt").write_text("same", encoding="utf-8")
        (root / "two.txt").write_text("same", encoding="utf-8")
        manifest = self.workspace / "scan.json"

        scan_result = self.run_cli("scan.py", root, "--output", manifest)
        self.assertEqual(0, scan_result.returncode, scan_result.stderr)
        document = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(1, document["schema_version"])
        self.assertEqual({"one.txt", "two.txt"}, {item["path"] for item in document["files"]})

        analysis_result = self.run_cli("analy.py", manifest, "--root", root)
        self.assertEqual(0, analysis_result.returncode, analysis_result.stderr)
        duplicates = json.loads((self.workspace / "duplicates.json").read_text(encoding="utf-8"))
        self.assertEqual(1, len(duplicates))

    def test_merge_honors_output_and_does_not_glob_option_tokens(self):
        first = self.workspace / "first.json"
        second = self.workspace / "second.json"
        first.write_text(json.dumps(self.manifest_entry("one.txt", b"one")), encoding="utf-8")
        second.write_text(json.dumps(self.manifest_entry("two.txt", b"two")), encoding="utf-8")
        output = self.workspace / "requested-name.json"

        result = self.run_cli("merge.py", "*.json", "--output", output)

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(output.is_file())
        self.assertFalse((self.workspace / "merged.json").exists())
        merged = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(2, len(merged["files"]))

    def test_malformed_option_returns_nonzero(self):
        result = self.run_cli("merge.py", "--not-an-option")
        self.assertNotEqual(0, result.returncode)

    def test_invalid_manifest_is_rejected_before_any_content_read(self):
        root = self.workspace / "root"
        root.mkdir()
        (root / "valid.txt").write_bytes(b"valid")
        document = build_manifest(root)
        document["files"].append(
            {
                "path": "../outside.txt",
                "name": "outside.txt",
                "size": 1,
                "sha256": "0" * 64,
            }
        )

        with mock.patch("manifest_io.calculate_sha256") as calculate:
            with self.assertRaises(ManifestError):
                resolve_and_verify_manifest(document, root)
            calculate.assert_not_called()

    def test_absolute_missing_hash_and_oversized_entries_are_rejected(self):
        base = self.manifest_entry("valid.txt", b"valid")
        invalid_entries = [
            {**base["files"][0], "path": "/tmp/file"},
            {key: value for key, value in base["files"][0].items() if key != "sha256"},
            {**base["files"][0], "size": manifest_io.MAX_FILE_SIZE + 1},
        ]
        for entry in invalid_entries:
            with self.subTest(entry=entry):
                with self.assertRaises(ManifestError):
                    manifest_io.validate_manifest_document(
                        {"schema_version": 1, "files": [entry]}
                    )

    def test_symlink_entry_is_rejected(self):
        root = self.workspace / "root"
        root.mkdir()
        target = root / "target.txt"
        target.write_bytes(b"content")
        link = root / "link.txt"
        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("Symlinks are unavailable")
        document = self.manifest_entry("link.txt", b"content")
        with self.assertRaisesRegex(ManifestError, "symlink"):
            resolve_and_verify_manifest(document, root)

    def test_hash_mismatch_is_fatal_and_publishes_no_analysis(self):
        root = self.workspace / "root"
        root.mkdir()
        (root / "one.txt").write_bytes(b"actual")
        manifest = self.workspace / "bad.json"
        manifest.write_text(
            json.dumps(self.manifest_entry("one.txt", b"different")),
            encoding="utf-8",
        )

        result = self.run_cli("analy.py", manifest, "--root", root)

        self.assertNotEqual(0, result.returncode)
        self.assertFalse((self.workspace / "duplicates.json").exists())
        self.assertFalse(any(self.workspace.glob(".*.tmp")))

    def test_atomic_write_preserves_previous_output_on_serialization_failure(self):
        output = self.workspace / "result.json"
        output.write_text("previous\n", encoding="utf-8")
        with mock.patch("manifest_io.json.dump", side_effect=TypeError("broken")):
            with self.assertRaises(TypeError):
                atomic_write_json({}, output)
        self.assertEqual("previous\n", output.read_text(encoding="utf-8"))
        self.assertFalse(any(self.workspace.glob(".result.json.*.tmp")))

    def test_batch_write_stages_all_outputs_before_replacing_any(self):
        first = self.workspace / "first.json"
        second = self.workspace / "second.json"
        first.write_text("first-old\n", encoding="utf-8")
        second.write_text("second-old\n", encoding="utf-8")
        with mock.patch(
            "manifest_io.json.dump", side_effect=[None, TypeError("broken")]
        ):
            with self.assertRaises(TypeError):
                atomic_write_json_batch(
                    [({}, first, None), ({}, second, None)]
                )
        self.assertEqual("first-old\n", first.read_text(encoding="utf-8"))
        self.assertEqual("second-old\n", second.read_text(encoding="utf-8"))
        self.assertFalse(any(self.workspace.glob(".*.tmp")))

    def test_invalid_scan_root_returns_nonzero_without_output(self):
        output = self.workspace / "scan.json"
        result = self.run_cli("scan.py", self.workspace / "missing", "--output", output)
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(output.exists())

    @staticmethod
    def manifest_entry(path, content):
        return {
            "schema_version": 1,
            "files": [
                {
                    "path": path,
                    "name": Path(path).name,
                    "size": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
            ],
        }


if __name__ == "__main__":
    unittest.main()
