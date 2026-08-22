import argparse
import glob
from pathlib import Path
import sys

from manifest_io import (
    SCHEMA_VERSION,
    ManifestError,
    atomic_write_json,
    load_json_limited,
    safe_output_path,
    validate_manifest_document,
)


def expand_inputs(patterns):
    expanded = []
    for pattern in patterns:
        matches = sorted(glob.glob(pattern))
        if not matches:
            raise ManifestError(f"Input pattern matched no files: {pattern}")
        expanded.extend(matches)
    unique = []
    seen = set()
    for match in expanded:
        absolute = str(Path(match).absolute())
        if absolute not in seen:
            seen.add(absolute)
            unique.append(match)
    return unique


def normalize_manifest(document):
    if isinstance(document, list):
        document = {"schema_version": SCHEMA_VERSION, "files": document}
    return validate_manifest_document(document)


def merge_json(file_list, output_file="merged.json"):
    destination = safe_output_path(output_file, tuple(file_list))
    merged = []
    for input_file in file_list:
        merged.extend(normalize_manifest(load_json_limited(input_file)))
    result = {"schema_version": SCHEMA_VERSION, "files": merged}
    validate_manifest_document(result)
    atomic_write_json(result, destination, validate_manifest_document)
    print(f"Successfully merged {len(file_list)} manifests into {destination}")
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description="Merge scanner JSON manifests")
    parser.add_argument("inputs", nargs="+", help="Manifest files or glob patterns")
    parser.add_argument("-o", "--output", default="merged.json", help="Output manifest")
    args = parser.parse_args(argv)

    try:
        files = expand_inputs(args.inputs)
        merge_json(files, args.output)
        return 0
    except KeyboardInterrupt:
        print("Merge interrupted; no partial manifest was published.", file=sys.stderr)
        return 130
    except (ManifestError, OSError) as error:
        print(f"Merge failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
