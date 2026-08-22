import argparse
import os
from pathlib import Path
import stat
import sys

from manifest_io import (
    SCHEMA_VERSION,
    ManifestError,
    atomic_write_json,
    calculate_sha256,
    safe_output_path,
    validate_manifest_document,
)


def scan_directory(directory, relative_paths=False, excluded_path=None):
    root_path = Path(directory).resolve(strict=True)
    if not root_path.is_dir():
        raise ManifestError(f"Not a directory: {root_path}")
    excluded = Path(excluded_path).absolute() if excluded_path else None
    file_info_list = []
    visited_inodes = set()

    def fail_walk(error):
        raise error

    for root, dirs, files in os.walk(root_path, followlinks=False, onerror=fail_walk):
        root = Path(root)
        dirs[:] = sorted(name for name in dirs if not (root / name).is_symlink())
        for name in sorted(files):
            filepath = root / name
            if excluded is not None and filepath.absolute() == excluded:
                continue
            file_stat = filepath.lstat()
            if stat.S_ISLNK(file_stat.st_mode) or not stat.S_ISREG(file_stat.st_mode):
                continue
            file_id = (file_stat.st_dev, file_stat.st_ino)
            if file_id in visited_inodes:
                continue
            visited_inodes.add(file_id)
            manifest_path = (
                filepath.relative_to(root_path).as_posix()
                if relative_paths
                else str(filepath)
            )
            file_info_list.append(
                {
                    "path": manifest_path,
                    "name": name,
                    "size": file_stat.st_size,
                    "sha256": calculate_sha256(filepath),
                }
            )
    return file_info_list


def build_manifest(directory, excluded_path=None):
    return {
        "schema_version": SCHEMA_VERSION,
        "files": scan_directory(
            directory, relative_paths=True, excluded_path=excluded_path
        ),
    }


def save_to_json(data, output_file):
    document = (
        data
        if isinstance(data, dict)
        else {"schema_version": SCHEMA_VERSION, "files": data}
    )
    destination = atomic_write_json(document, output_file, validate_manifest_document)
    print(f"File information successfully saved to {destination}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Scan a directory into a validated SHA-256 manifest."
    )
    parser.add_argument("directory", help="Directory to scan")
    parser.add_argument("--output", default="file_info.json", help="Output manifest")
    args = parser.parse_args(argv)

    try:
        output = safe_output_path(args.output)
        print(f"Scanning directory: {args.directory}")
        manifest = build_manifest(args.directory, excluded_path=output)
        print(f"Total files found: {len(manifest['files'])}")
        save_to_json(manifest, output)
        return 0
    except KeyboardInterrupt:
        print("Scan interrupted; no partial manifest was published.", file=sys.stderr)
        return 130
    except (ManifestError, OSError) as error:
        print(f"Scan failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
