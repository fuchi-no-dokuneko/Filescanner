import argparse
from collections import defaultdict
from multiprocessing import Pool, cpu_count
import os
from pathlib import Path
import sys

from manifest_io import (
    ManifestError,
    atomic_write_json,
    atomic_write_json_batch,
    load_json_limited,
    resolve_and_verify_manifest,
    safe_output_path,
)


KEY_SEPARATOR = "|"


def load_file_info(input_file, approved_root):
    return resolve_and_verify_manifest(load_json_limited(input_file), approved_root)


def generate_key(content_hash, size):
    return f"{content_hash}{KEY_SEPARATOR}{size}"


def file_key(file_info):
    content_hash = file_info.get("sha256")
    if not content_hash:
        raise ManifestError("Every file entry must contain a verified SHA-256 hash")
    return generate_key(content_hash, file_info["size"])


def find_duplicates(file_info_list):
    grouped = defaultdict(list)
    for file_info in file_info_list:
        grouped[file_key(file_info)].append(file_info["path"])
    return {key: paths for key, paths in grouped.items() if len(paths) > 1}


def process_chunk(chunk):
    duplicate_size = 0
    for key, paths in chunk:
        try:
            size = int(key.rsplit(KEY_SEPARATOR, 1)[1])
        except (IndexError, ValueError) as error:
            raise ManifestError(f"Invalid duplicate key: {key}") from error
        duplicate_size += size * (len(paths) - 1)
    return duplicate_size


def compute_sizes_parallel(duplicates):
    items = list(duplicates.items())
    if not items:
        return 0
    process_count = min(cpu_count(), len(items))
    chunk_size = (len(items) + process_count - 1) // process_count
    chunks = [items[index:index + chunk_size] for index in range(0, len(items), chunk_size)]
    with Pool(processes=process_count) as pool:
        return sum(pool.map(process_chunk, chunks))


def compute_sizes(file_info_list, duplicates, use_parallel=False):
    total_size = sum(file_info["size"] for file_info in file_info_list)
    if use_parallel:
        duplicate_size = compute_sizes_parallel(duplicates)
    else:
        duplicate_size = process_chunk(list(duplicates.items()))
    return total_size, total_size - duplicate_size


def find_paths_with_many_duplicates(duplicates, threshold=10):
    return {key: paths for key, paths in duplicates.items() if len(paths) > threshold}


def split_duplicate_paths(duplicates):
    duplicate_paths = []
    retained_paths = []
    for paths in duplicates.values():
        retained_paths.append(paths[0])
        duplicate_paths.extend(paths[1:])
    return duplicate_paths, retained_paths


def save_duplicates(duplicates, output_file):
    atomic_write_json(duplicates, output_file, validate_duplicate_map)


def save_extra_files(duplicates, all_duplicates_file, unique_files_file):
    duplicate_paths, retained_paths = split_duplicate_paths(duplicates)
    atomic_write_json(duplicate_paths, all_duplicates_file, validate_path_list)
    atomic_write_json(retained_paths, unique_files_file, validate_path_list)


def validate_duplicate_map(value):
    if not isinstance(value, dict):
        raise ManifestError("Duplicate output must be an object")
    for key, paths in value.items():
        if not isinstance(key, str) or not isinstance(paths, list):
            raise ManifestError("Duplicate output contains invalid data")
        validate_path_list(paths)
    return value


def validate_path_list(value):
    if not isinstance(value, list) or not all(isinstance(path, str) for path in value):
        raise ManifestError("Path output must be a list of strings")
    return value


def validate_relationships(value):
    if not isinstance(value, list):
        raise ManifestError("Relationship output must be a list")
    required = {"child", "relationship", "parent"}
    if any(not isinstance(item, dict) or set(item) != required for item in value):
        raise ManifestError("Relationship output contains invalid data")
    return value


def find_directory_subset_relations(file_info_list, duplicates, threshold=0.8):
    directory_fingerprints = defaultdict(list)
    for file_info in file_info_list:
        directory_fingerprints[os.path.dirname(file_info["path"])].append(file_key(file_info))

    duplicate_directories = defaultdict(list)
    for key, paths in duplicates.items():
        duplicate_directories[key].extend(os.path.dirname(path) for path in paths)

    relationships = []
    for child, fingerprints in directory_fingerprints.items():
        if len(fingerprints) < 100:
            continue
        frequencies = defaultdict(int)
        for fingerprint in fingerprints:
            for parent in duplicate_directories[fingerprint]:
                frequencies[parent] += 1
        for parent, frequency in frequencies.items():
            if parent != child and frequency / len(fingerprints) >= threshold:
                relationships.append(
                    {
                        "child": child,
                        "relationship": "subset" if frequency == len(fingerprints) else "near-subset",
                        "parent": parent,
                    }
                )
    return relationships


def validate_output_set(input_file, output_paths):
    destinations = [safe_output_path(path, (input_file,)) for path in output_paths]
    normalized = [str(path.absolute()) for path in destinations]
    if len(set(normalized)) != len(normalized):
        raise ManifestError("Analysis output paths must be distinct")
    return destinations


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate and analyze a scanner manifest")
    parser.add_argument("input", help="Input JSON manifest from scan.py")
    parser.add_argument("--root", required=True, help="Approved root for manifest paths")
    parser.add_argument(
        "--duplicates-output", "--duplicates_output", default="duplicates.json"
    )
    parser.add_argument(
        "--all-duplicates-file",
        "--all_duplicates_file",
        default="all_duplicate_paths.json",
    )
    parser.add_argument(
        "--unique-files-file", "--unique_files_file", default="unique_file_paths.json"
    )
    parser.add_argument("--many-duplicates-file", default="many_duplicates.json")
    parser.add_argument("--relationships-file", default="subset_relationships.json")
    parser.add_argument("--threshold", type=int, default=10)
    parser.add_argument("--parallel", action="store_true")
    args = parser.parse_args(argv)

    outputs = [
        args.duplicates_output,
        args.all_duplicates_file,
        args.unique_files_file,
        args.many_duplicates_file,
        args.relationships_file,
    ]
    try:
        validate_output_set(args.input, outputs)
        file_info = load_file_info(args.input, args.root)
        duplicates = find_duplicates(file_info)
        many_duplicates = find_paths_with_many_duplicates(duplicates, args.threshold)
        duplicate_paths, retained_paths = split_duplicate_paths(duplicates)
        total_size, unique_size = compute_sizes(file_info, duplicates, args.parallel)
        relationships = find_directory_subset_relations(file_info, duplicates)

        atomic_write_json_batch(
            [
                (duplicates, args.duplicates_output, validate_duplicate_map),
                (duplicate_paths, args.all_duplicates_file, validate_path_list),
                (retained_paths, args.unique_files_file, validate_path_list),
                (many_duplicates, args.many_duplicates_file, validate_duplicate_map),
                (relationships, args.relationships_file, validate_relationships),
            ]
        )

        duplicate_size = total_size - unique_size
        ratio = duplicate_size / total_size * 100 if total_size else 0.0
        print(f"Verified files: {len(file_info)}")
        print(f"Duplicate groups: {len(duplicates)}")
        print(f"Total size: {total_size} bytes")
        print(f"Duplicate size: {duplicate_size} bytes ({ratio:.2f}%)")
        return 0
    except KeyboardInterrupt:
        print("Analysis interrupted; no partial temporary output remains.", file=sys.stderr)
        return 130
    except (ManifestError, OSError) as error:
        print(f"Analysis failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
