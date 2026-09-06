#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Callable
from xml.etree import ElementTree


REPOSITORY = Path(__file__).resolve().parents[1]
FEATURES = {
    "uat": REPOSITORY / "acceptance/features/uat.feature",
    "demo-en": REPOSITORY / "acceptance/features/demo-en.feature",
    "demo-yue": REPOSITORY / "acceptance/features/demo-yue.feature",
}
ANALYSIS_OUTPUTS = (
    "duplicates.json",
    "all-duplicate-paths.json",
    "retained-paths.json",
    "many-duplicates.json",
    "relationships.json",
    "same.json",
)


@dataclass
class FeatureStep:
    keyword: str
    text: str
    line: int
    block: str = ""


@dataclass
class Scenario:
    name: str
    steps: list[FeatureStep] = field(default_factory=list)


@dataclass
class ParsedFeature:
    name: str
    path: Path
    scenarios: list[Scenario] = field(default_factory=list)


def parse_feature(path: Path) -> ParsedFeature:
    feature = ParsedFeature(name="", path=path)
    scenario = None
    block_lines = None
    block_step = None
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = raw_line.strip()
        if stripped == '"""':
            if block_lines is None:
                if block_step is None:
                    raise ValueError(f"{path}:{line_number}: doc string has no preceding step")
                block_lines = []
            else:
                block_step.block = "\n".join(block_lines).strip()
                block_lines = None
                block_step = None
            continue
        if block_lines is not None:
            block_lines.append(raw_line.strip())
            continue
        if stripped.startswith("Feature:"):
            feature.name = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Scenario:"):
            scenario = Scenario(stripped.split(":", 1)[1].strip())
            feature.scenarios.append(scenario)
        else:
            match = re.match(r"^(Given|When|Then|And|But)\s+(.+)$", stripped)
            if match:
                if scenario is None:
                    raise ValueError(f"{path}:{line_number}: step appears before a scenario")
                block_step = FeatureStep(match.group(1), match.group(2), line_number)
                scenario.steps.append(block_step)
    if block_lines is not None:
        raise ValueError(f"{path}: unterminated doc string")
    if not feature.name or not feature.scenarios:
        raise ValueError(f"{path}: feature or scenarios are missing")
    return feature


Binding = tuple[re.Pattern[str], Callable[..., None]]
BINDINGS: list[Binding] = []


def step(pattern: str):
    def register(function: Callable[..., None]):
        BINDINGS.append((re.compile(f"^{pattern}$"), function))
        return function
    return register


def find_binding(text: str) -> tuple[Callable[..., None], tuple[str, ...]]:
    matches = []
    for pattern, function in BINDINGS:
        match = pattern.fullmatch(text)
        if match:
            matches.append((function, match.groups()))
    if len(matches) != 1:
        raise AssertionError(f"Expected one binding for {text!r}; found {len(matches)}")
    return matches[0]


class Context:
    def __init__(self, suite: str):
        self.suite = suite
        self.temporary = tempfile.TemporaryDirectory(prefix="filescanner-acceptance-")
        self.workspace = Path(self.temporary.name)
        self.source = self.workspace / "source"
        self.last = None
        self.scan_result = None
        self.analysis_result = None
        self.merge_result = None
        self.help_results = {}
        self.recording = False

    def close(self):
        self.stop_recording(cleanup=True)
        self.temporary.cleanup()

    def reset_source(self):
        shutil.rmtree(self.source, ignore_errors=True)
        self.source.mkdir(parents=True)
        self.remove_analysis_outputs()

    def remove_analysis_outputs(self):
        for name in ANALYSIS_OUTPUTS:
            (self.workspace / name).unlink(missing_ok=True)
        for temporary in self.workspace.glob(".*.tmp"):
            temporary.unlink(missing_ok=True)

    def run(self, script: str, *arguments: str):
        result = subprocess.run(
            [sys.executable, str(REPOSITORY / script), *map(str, arguments)],
            cwd=self.workspace,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            check=False,
        )
        self.last = result
        return result

    def path(self, name: str) -> Path:
        return self.workspace / name

    def json(self, name: str):
        return json.loads(self.path(name).read_text(encoding="utf-8"))

    def scan(self, output: str = "scan.json"):
        self.scan_result = self.run("scan.py", self.source, "--output", self.path(output))
        return self.scan_result

    def analyze(self, manifest: str, *, threshold: int | None = None, parallel: bool = False):
        arguments = [
            manifest,
            "--root", self.source,
            "--duplicates-output", "duplicates.json",
            "--all-duplicates-file", "all-duplicate-paths.json",
            "--unique-files-file", "retained-paths.json",
            "--many-duplicates-file", "many-duplicates.json",
            "--relationships-file", "relationships.json",
        ]
        if threshold is not None:
            arguments.extend(("--threshold", str(threshold)))
        if parallel:
            arguments.append("--parallel")
        self.analysis_result = self.run("analy.py", *arguments)
        return self.analysis_result

    def wrapper(self, variable: str):
        executable = os.environ.get(variable)
        if not executable:
            return
        result = subprocess.run(
            [executable],
            env={**os.environ, "DEMO_SUITE": self.suite, "DEMO_REPOSITORY": "Filescanner"},
            timeout=60,
            check=False,
        )
        if result.returncode:
            raise AssertionError(f"{variable} exited with {result.returncode}")

    def stop_recording(self, cleanup: bool = False):
        if not self.recording:
            return
        try:
            self.wrapper("DEMO_RECORD_STOP_COMMAND")
        finally:
            self.recording = False


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_entry(path: str, data: bytes):
    return {
        "path": path,
        "name": Path(path).name,
        "size": len(data),
        "sha256": digest(data),
    }


def write_json(path: Path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def assert_failed_with(result, expected: str):
    assert result is not None and result.returncode != 0, "Command unexpectedly succeeded"
    output = f"{result.stdout}\n{result.stderr}"
    assert expected.lower() in output.lower(), f"Expected {expected!r} in:\n{output}"


@step(r"a nested source tree with regular files hard links and symbolic links")
def nested_tree(context: Context, block: str):
    context.reset_source()
    (context.source / "nested").mkdir()
    (context.source / "a.txt").write_bytes(b"alpha")
    (context.source / "nested/b.txt").write_bytes(b"beta")
    os.link(context.source / "a.txt", context.source / "z-hard-link.txt")
    (context.source / "z-symbolic-file.txt").symlink_to(context.source / "a.txt")
    (context.source / "z-symbolic-directory").symlink_to(context.source / "nested", target_is_directory=True)


@step(r"I run the scanner with its output inside the source tree")
def scan_inside_tree(context: Context, block: str):
    context.scan_result = context.run("scan.py", context.source, "--output", context.source / "scan.json")


@step(r"the scanner command succeeds")
def scanner_succeeds(context: Context, block: str):
    assert context.scan_result is not None
    assert context.scan_result.returncode == 0, context.scan_result.stderr


@step(r"the scan manifest uses schema version 1 with sorted relative paths")
def scan_schema_and_order(context: Context, block: str):
    manifest_path = context.source / "scan.json" if (context.source / "scan.json").exists() else context.path("scan.json")
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    paths = [item["path"] for item in document["files"]]
    assert document["schema_version"] == 1
    assert paths == sorted(paths)


@step(r"every scan entry has matching name size and SHA-256 metadata")
def scan_metadata(context: Context, block: str):
    manifest_path = context.source / "scan.json" if (context.source / "scan.json").exists() else context.path("scan.json")
    for item in json.loads(manifest_path.read_text(encoding="utf-8"))["files"]:
        source = context.source / item["path"]
        assert item["name"] == source.name
        assert item["size"] == source.stat().st_size
        assert item["sha256"] == digest(source.read_bytes())


@step(r"scanner output hard-link aliases and symbolic links are excluded")
def aliases_excluded(context: Context, block: str):
    document = json.loads((context.source / "scan.json").read_text(encoding="utf-8"))
    assert [item["path"] for item in document["files"]] == ["a.txt", "nested/b.txt"]


@step(r"a source tree with one duplicate pair and one unique file")
def duplicate_tree(context: Context, block: str):
    context.reset_source()
    (context.source / "one.txt").write_bytes(b"identical content")
    (context.source / "renamed.bin").write_bytes(b"identical content")
    (context.source / "unique.txt").write_bytes(b"unique")


@step(r'I scan the source tree to "([^"]+)"')
def scan_named(context: Context, output: str, block: str):
    context.scan(output)


@step(r'I analyze "([^"]+)" with threshold (\d+) and parallel mode')
def analyze_parallel(context: Context, manifest: str, threshold: str, block: str):
    context.analyze(manifest, threshold=int(threshold), parallel=True)


@step(r'I analyze "([^"]+)" with default options')
def analyze_default(context: Context, manifest: str, block: str):
    context.analyze(manifest)


@step(r"the analysis command succeeds")
def analysis_succeeds(context: Context, block: str):
    assert context.analysis_result is not None
    assert context.analysis_result.returncode == 0, context.analysis_result.stderr


@step(r"all five named analysis reports are valid JSON")
def five_reports(context: Context, block: str):
    for name in ANALYSIS_OUTPUTS[:5]:
        assert context.path(name).is_file(), name
        json.loads(context.path(name).read_text(encoding="utf-8"))


@step(r"the duplicate map groups only the matching pair")
def duplicate_pair(context: Context, block: str):
    duplicates = context.json("duplicates.json")
    assert len(duplicates) == 1
    assert {Path(item).name for item in next(iter(duplicates.values()))} == {"one.txt", "renamed.bin"}


@step(r"extra and retained path reports split the duplicate pair")
def split_reports(context: Context, block: str):
    extras = context.json("all-duplicate-paths.json")
    retained = context.json("retained-paths.json")
    assert len(extras) == 1 and len(retained) == 1
    assert {Path(extras[0]).name, Path(retained[0]).name} == {"one.txt", "renamed.bin"}


@step(r"the threshold report contains the duplicate pair and relationships are empty")
def threshold_and_relationships(context: Context, block: str):
    assert context.json("many-duplicates.json") == context.json("duplicates.json")
    assert context.json("relationships.json") == []


@step(r"the analysis summary reports verified files groups and duplicate bytes")
def analysis_summary(context: Context, block: str):
    output = context.analysis_result.stdout
    assert "Verified files: 3" in output
    assert "Duplicate groups: 1" in output
    assert "Duplicate size: 17 bytes" in output


@step(r'two source subdirectories contain equal-size "same\.txt" files with different bytes')
def equal_size_different_content(context: Context, block: str):
    context.reset_source()
    (context.source / "first").mkdir()
    (context.source / "second").mkdir()
    (context.source / "first/same.txt").write_bytes(b"abc")
    (context.source / "second/same.txt").write_bytes(b"xyz")


@step(r"the duplicate map is empty")
def duplicate_map_empty(context: Context, block: str):
    assert context.json("duplicates.json") == {}


@step(r"the analysis summary reports zero duplicate groups")
def zero_duplicate_summary(context: Context, block: str):
    assert "Duplicate groups: 0" in context.analysis_result.stdout
    assert "Duplicate size: 0 bytes" in context.analysis_result.stdout


@step(r"a source tree has been scanned and one file is changed without changing its size")
def tampered_after_scan(context: Context, block: str):
    context.reset_source()
    (context.source / "one.txt").write_bytes(b"abcd")
    result = context.scan()
    assert result.returncode == 0, result.stderr
    (context.source / "one.txt").write_bytes(b"wxyz")


@step(r'an older scan JSON has path name and size but no SHA-256 field')
def old_manifest(context: Context, block: str):
    context.reset_source()
    (context.source / "old.txt").write_bytes(b"old")
    write_json(context.path("scan.json"), {
        "schema_version": 1,
        "files": [{"path": "old.txt", "name": "old.txt", "size": 3}],
    })


@step(r"every referenced file still exists")
def referenced_files_exist(context: Context, block: str):
    assert any(context.source.iterdir())


@step(r'the analysis command fails with "([^"]+)"')
def analysis_fails(context: Context, expected: str, block: str):
    assert_failed_with(context.analysis_result, expected)


@step(r"no analysis output or temporary file is published")
def no_analysis_outputs(context: Context, block: str):
    assert not any(context.path(name).exists() for name in ANALYSIS_OUTPUTS)
    assert not list(context.workspace.glob(".*.tmp"))


@step(r"a manifest references a path outside the approved root")
def traversal_manifest(context: Context, block: str):
    context.reset_source()
    outside = context.workspace / "outside.txt"
    outside.write_bytes(b"outside")
    write_json(context.path("scan.json"), {
        "schema_version": 1,
        "files": [{**manifest_entry("../outside.txt", b"outside"), "name": "outside.txt"}],
    })


@step(r"a manifest references a symbolic link inside the approved root")
def symlink_manifest(context: Context, block: str):
    context.reset_source()
    target = context.source / "target.txt"
    target.write_bytes(b"target")
    (context.source / "link.txt").symlink_to(target)
    write_json(context.path("scan.json"), {
        "schema_version": 1,
        "files": [manifest_entry("link.txt", b"target")],
    })


@step(r"a valid scanned source tree")
def valid_scanned_tree(context: Context, block: str):
    context.reset_source()
    (context.source / "one.txt").write_bytes(b"one")
    result = context.scan()
    assert result.returncode == 0, result.stderr


@step(r"I analyze with two identical output destinations")
def colliding_outputs(context: Context, block: str):
    context.analysis_result = context.run(
        "analy.py", "scan.json", "--root", context.source,
        "--duplicates-output", "same.json",
        "--all-duplicates-file", "same.json",
        "--unique-files-file", "retained-paths.json",
        "--many-duplicates-file", "many-duplicates.json",
        "--relationships-file", "relationships.json",
    )


@step(r'object and legacy-list scanner manifests named "([^"]+)" and "([^"]+)"')
def merge_fixtures(context: Context, first: str, second: str, block: str):
    one = manifest_entry("one.txt", b"one")
    two = manifest_entry("two.txt", b"two")
    write_json(context.path(first), {"schema_version": 1, "files": [one]})
    write_json(context.path(second), [two])
    context.original_first = context.path(first).read_bytes()
    context.path("combined.json").unlink(missing_ok=True)


@step(r'I merge "([^"]+)" and "([^"]+)" into "([^"]+)"')
def merge_glob(context: Context, pattern: str, explicit: str, output: str, block: str):
    context.merge_result = context.run("merge.py", pattern, explicit, "--output", output)


@step(r"the merge command succeeds")
def merge_succeeds(context: Context, block: str):
    assert context.merge_result is not None
    assert context.merge_result.returncode == 0, context.merge_result.stderr


@step(r'"([^"]+)" uses schema version 1 and contains both entries once')
def merged_content(context: Context, filename: str, block: str):
    document = context.json(filename)
    assert document["schema_version"] == 1
    assert [item["path"] for item in document["files"]] == ["one.txt", "two.txt"]


@step(r"the merge summary reports two input manifests")
def merge_summary(context: Context, block: str):
    assert "Successfully merged 2 manifests" in context.merge_result.stdout


@step(r'I merge an unmatched pattern into "([^"]+)"')
def unmatched_merge(context: Context, output: str, block: str):
    context.path(output).unlink(missing_ok=True)
    context.merge_result = context.run("merge.py", "does-not-exist-*.json", "--output", output)


@step(r'I try to overwrite "([^"]+)" with a merge')
def overwrite_input(context: Context, filename: str, block: str):
    context.merge_result = context.run("merge.py", filename, "--output", filename)


@step(r'the merge command fails with "([^"]+)"')
def merge_fails(context: Context, expected: str, block: str):
    assert_failed_with(context.merge_result, expected)


@step(r'"([^"]+)" is not published')
def file_not_published(context: Context, filename: str, block: str):
    assert not context.path(filename).exists()


@step(r'the original "([^"]+)" bytes are unchanged')
def original_unchanged(context: Context, filename: str, block: str):
    assert context.path(filename).read_bytes() == context.original_first


@step(r'a malformed manifest named "([^"]+)"')
def malformed_manifest(context: Context, filename: str, block: str):
    context.path(filename).write_text("{", encoding="utf-8")
    context.path("combined.json").unlink(missing_ok=True)


@step(r'I merge "([^"]+)" into "([^"]+)"')
def merge_one(context: Context, source: str, output: str, block: str):
    context.merge_result = context.run("merge.py", source, "--output", output)


@step(r"I request help for every Filescanner command")
def command_help(context: Context, block: str):
    context.help_results = {name: context.run(name, "--help") for name in ("scan.py", "analy.py", "merge.py")}
    assert all(result.returncode == 0 for result in context.help_results.values())


@step(r"scan help lists its directory and output arguments")
def scan_help(context: Context, block: str):
    output = context.help_results["scan.py"].stdout
    assert "directory" in output and "--output" in output


@step(r"analysis help lists root threshold parallel and all report arguments")
def analysis_help(context: Context, block: str):
    output = context.help_results["analy.py"].stdout
    for option in ("--root", "--threshold", "--parallel", "--duplicates-output", "--all-duplicates-file", "--unique-files-file", "--many-duplicates-file", "--relationships-file"):
        assert option in output


@step(r"merge help lists input glob and output arguments")
def merge_help(context: Context, block: str):
    output = context.help_results["merge.py"].stdout
    assert "inputs" in output and "--output" in output


@step(r"I scan a missing source directory")
def missing_scan_root(context: Context, block: str):
    context.path("scan.json").unlink(missing_ok=True)
    context.scan_result = context.run("scan.py", context.path("missing"), "--output", "scan.json")


@step(r"the scanner command fails")
def scanner_fails(context: Context, block: str):
    assert context.scan_result is not None and context.scan_result.returncode != 0


@step(r"no scan manifest is published")
def no_scan_manifest(context: Context, block: str):
    assert not context.path("scan.json").exists()


@step(r"I begin a recorded terminal demo")
def begin_demo(context: Context, block: str):
    context.wrapper("DEMO_RECORD_START_COMMAND")
    context.recording = True


@step(r"a demonstration source tree contains an original copy and unique file")
def demo_tree(context: Context, block: str):
    duplicate_tree(context, block)


@step(r'I narrate in "([^"]+)" for at least (\d+) seconds:')
def narrate(context: Context, language: str, seconds: str, block: str):
    assert block, "Narration text is required"
    minimum = int(seconds)
    started = time.monotonic()
    executable = os.environ.get("DEMO_TTS_COMMAND")
    if executable:
        result = subprocess.run(
            [executable],
            env={
                **os.environ,
                "DEMO_TTS_LANGUAGE": language,
                "DEMO_TTS_TEXT": block,
                "DEMO_TTS_MIN_SECONDS": str(minimum),
            },
            timeout=60,
            check=False,
        )
        assert result.returncode == 0, f"DEMO_TTS_COMMAND exited with {result.returncode}"
    else:
        print(f"NARRATION [{language}, >={minimum}s]: {block}")
    if os.environ.get("ACCEPTANCE_SKIP_TIMING") != "1":
        remaining = minimum - (time.monotonic() - started)
        if remaining > 0:
            time.sleep(remaining)


@step(r"I scan the demonstration tree")
def scan_demo(context: Context, block: str):
    context.scan_result = context.scan("demo-scan.json")
    assert context.scan_result.returncode == 0, context.scan_result.stderr


@step(r"the demonstration scan lists three verified files")
def demo_scan_content(context: Context, block: str):
    document = context.json("demo-scan.json")
    assert len(document["files"]) == 3
    assert all(re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) for item in document["files"])


@step(r"I analyze the demonstration scan")
def analyze_demo(context: Context, block: str):
    context.analysis_result = context.analyze("demo-scan.json")
    assert context.analysis_result.returncode == 0, context.analysis_result.stderr


@step(r"the demonstration reports show one duplicate group and one removable copy")
def demo_reports(context: Context, block: str):
    assert len(context.json("duplicates.json")) == 1
    assert len(context.json("all-duplicate-paths.json")) == 1


@step(r"I prepare a second demonstration manifest")
def second_demo_manifest(context: Context, block: str):
    write_json(context.path("demo-second.json"), {
        "schema_version": 1,
        "files": [manifest_entry("other.txt", b"other")],
    })


@step(r"I merge the demonstration manifests")
def merge_demo(context: Context, block: str):
    context.merge_result = context.run("merge.py", "demo-scan.json", "demo-second.json", "--output", "demo-merged.json")
    assert context.merge_result.returncode == 0, context.merge_result.stderr


@step(r"the merged demonstration manifest contains four entries")
def merged_demo_content(context: Context, block: str):
    assert len(context.json("demo-merged.json")["files"]) == 4


@step(r"I finish the recorded terminal demo")
def finish_demo(context: Context, block: str):
    context.stop_recording()


def validate_bindings(feature: ParsedFeature):
    for scenario in feature.scenarios:
        for feature_step in scenario.steps:
            find_binding(feature_step.text)


def now():
    return datetime.now(timezone.utc).isoformat()


def git_commit():
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPOSITORY, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
    )
    return result.stdout.strip() or "unknown"


def write_reports(suite: str, feature: ParsedFeature, scenarios: list[dict], output: Path, started_at: str):
    output.mkdir(parents=True, exist_ok=True)
    passed = bool(scenarios) and all(item["passed"] for item in scenarios)
    checklist = {
        "schemaVersion": 1,
        "repository": "Filescanner",
        "platform": "cli",
        "suite": suite,
        "commit": git_commit(),
        "startedAt": started_at,
        "finishedAt": now(),
        "passed": passed,
        "checks": scenarios,
    }
    (output / "checklist.json").write_text(json.dumps(checklist, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    root = ElementTree.Element("testExecutions", version="1")
    file_node = ElementTree.SubElement(root, "file", path=str(feature.path.relative_to(REPOSITORY)))
    for scenario in scenarios:
        case = ElementTree.SubElement(file_node, "testCase", name=scenario["name"], duration=str(scenario["durationMs"]))
        if not scenario["passed"]:
            failure = ElementTree.SubElement(case, "failure", message="Acceptance scenario failed")
            failure.text = "\n".join(step["error"] for step in scenario["steps"] if step["error"]) or "Scenario did not pass"
    ElementTree.ElementTree(root).write(output / "sonar-test-execution.xml", encoding="utf-8", xml_declaration=True)

    passed_count = sum(item["passed"] for item in scenarios)
    lines = [
        f"# Filescanner {suite} report", "",
        f"- Passed: **{passed}**",
        f"- Scenarios: **{passed_count}/{len(scenarios)} passed**",
        f"- Commit: `{checklist['commit']}`", "",
        "| Scenario | Passed | Duration |", "| --- | --- | ---: |",
        *(f"| {item['name'].replace('|', '\\|')} | {str(item['passed']).lower()} | {item['durationMs']} ms |" for item in scenarios),
        "",
    ]
    (output / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def execute_feature(suite: str, feature: ParsedFeature, output: Path) -> bool:
    started_at = now()
    shutil.rmtree(output, ignore_errors=True)
    results = []
    for scenario in feature.scenarios:
        context = Context(suite)
        scenario_started = time.monotonic()
        steps = []
        failed = False
        try:
            for feature_step in scenario.steps:
                if failed:
                    steps.append({"keyword": feature_step.keyword, "name": feature_step.text, "passed": False, "durationMs": 0, "error": "Skipped after earlier failure"})
                    continue
                step_started = time.monotonic()
                try:
                    function, groups = find_binding(feature_step.text)
                    function(context, *groups, feature_step.block)
                    steps.append({"keyword": feature_step.keyword, "name": feature_step.text, "passed": True, "durationMs": round((time.monotonic() - step_started) * 1000), "error": ""})
                except Exception as error:
                    failed = True
                    steps.append({"keyword": feature_step.keyword, "name": feature_step.text, "passed": False, "durationMs": round((time.monotonic() - step_started) * 1000), "error": f"{type(error).__name__}: {error}"})
        finally:
            context.close()
        results.append({
            "id": re.sub(r"[^a-z0-9]+", "-", scenario.name.lower()).strip("-"),
            "feature": feature.name,
            "name": scenario.name,
            "passed": not failed and all(item["passed"] for item in steps),
            "durationMs": round((time.monotonic() - scenario_started) * 1000),
            "steps": steps,
        })
    write_reports(suite, feature, results, output, started_at)
    passed_count = sum(item["passed"] for item in results)
    print(f"Filescanner {suite}: {passed_count}/{len(results)} scenarios passed")
    for result in results:
        if not result["passed"]:
            error = next((item["error"] for item in result["steps"] if item["error"] and not item["error"].startswith("Skipped")), "unknown failure")
            print(f"FAIL {result['name']}: {error}", file=sys.stderr)
    return passed_count == len(results)


def main():
    parser = argparse.ArgumentParser(description="Run executable Filescanner Gherkin acceptance pipelines")
    parser.add_argument("suite", choices=FEATURES)
    parser.add_argument("--dry-run", action="store_true", help="Parse every scenario and validate exactly one binding per step")
    parser.add_argument("--report-dir", type=Path)
    arguments = parser.parse_args()
    feature = parse_feature(FEATURES[arguments.suite])
    validate_bindings(feature)
    step_count = sum(len(scenario.steps) for scenario in feature.scenarios)
    if arguments.dry_run:
        print(f"Filescanner {arguments.suite}: {len(feature.scenarios)} scenarios and {step_count} steps bound")
        return 0
    output = arguments.report_dir or REPOSITORY / "build/reports/acceptance" / arguments.suite
    return 0 if execute_feature(arguments.suite, feature, output) else 1


if __name__ == "__main__":
    raise SystemExit(main())
