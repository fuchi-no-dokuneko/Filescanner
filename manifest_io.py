"""Validated manifest and atomic JSON helpers shared by the command-line tools."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
from typing import Any, Callable


SCHEMA_VERSION = 1
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_FILES = 100_000
MAX_FILE_SIZE = 50 * 1024 * 1024 * 1024
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class ManifestError(ValueError):
    """Raised when input cannot be handled without crossing a safety boundary."""


def calculate_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json_limited(path: str | os.PathLike[str]) -> Any:
    source = Path(path)
    source_stat = source.lstat()
    if stat.S_ISLNK(source_stat.st_mode) or not stat.S_ISREG(source_stat.st_mode):
        raise ManifestError(f"Input must be a regular, non-symlink file: {source}")
    if source_stat.st_size > MAX_MANIFEST_BYTES:
        raise ManifestError(
            f"Manifest is larger than {MAX_MANIFEST_BYTES} bytes: {source}"
        )
    try:
        with source.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ManifestError(f"Cannot read JSON manifest {source}: {error}") from error


def validate_manifest_document(document: Any) -> list[dict[str, Any]]:
    if not isinstance(document, dict):
        raise ManifestError("Manifest root must be an object")
    if document.get("schema_version") != SCHEMA_VERSION:
        raise ManifestError(f"schema_version must be {SCHEMA_VERSION}")
    files = document.get("files")
    if not isinstance(files, list):
        raise ManifestError("Manifest files must be a list")
    if len(files) > MAX_FILES:
        raise ManifestError(f"Manifest exceeds the {MAX_FILES}-file limit")

    validated: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    required = {"path", "name", "size", "sha256"}
    for index, entry in enumerate(files):
        if not isinstance(entry, dict) or not required.issubset(entry):
            raise ManifestError(f"Entry {index} is missing required metadata")

        path_value = entry["path"]
        name = entry["name"]
        size = entry["size"]
        content_hash = entry["sha256"]
        if (
            not isinstance(path_value, str)
            or not path_value
            or "\x00" in path_value
            or "\\" in path_value
        ):
            raise ManifestError(f"Entry {index} has an invalid path")
        relative = PurePosixPath(path_value)
        if relative.is_absolute() or re.match(r"^[A-Za-z]:", path_value):
            raise ManifestError(f"Entry {index} uses an absolute path")
        if any(part in {"", ".", ".."} for part in relative.parts):
            raise ManifestError(f"Entry {index} contains path traversal")
        normalized_path = relative.as_posix()
        if normalized_path in seen_paths:
            raise ManifestError(f"Entry {index} duplicates path {normalized_path}")
        if not isinstance(name, str) or name != relative.name:
            raise ManifestError(f"Entry {index} has inconsistent name metadata")
        if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= MAX_FILE_SIZE:
            raise ManifestError(f"Entry {index} has an invalid or oversized file size")
        if not isinstance(content_hash, str) or not SHA256_PATTERN.fullmatch(content_hash):
            raise ManifestError(f"Entry {index} has an invalid SHA-256 hash")

        seen_paths.add(normalized_path)
        validated.append(
            {
                "path": normalized_path,
                "name": name,
                "size": size,
                "sha256": content_hash,
            }
        )
    return validated


def resolve_and_verify_manifest(
    document: Any, approved_root: str | os.PathLike[str]
) -> list[dict[str, Any]]:
    entries = validate_manifest_document(document)
    root = Path(approved_root).resolve(strict=True)
    if not root.is_dir():
        raise ManifestError(f"Approved root is not a directory: {root}")

    resolved_entries: list[tuple[dict[str, Any], Path]] = []
    for index, entry in enumerate(entries):
        candidate = root.joinpath(*PurePosixPath(entry["path"]).parts)
        current = root
        for part in PurePosixPath(entry["path"]).parts:
            current = current / part
            try:
                if current.is_symlink():
                    raise ManifestError(f"Entry {index} crosses a symlink")
            except OSError as error:
                raise ManifestError(f"Entry {index} path cannot be inspected: {error}") from error

        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(root)
            file_stat = resolved.stat()
        except (OSError, ValueError) as error:
            raise ManifestError(f"Entry {index} is outside or missing from the approved root") from error
        if not stat.S_ISREG(file_stat.st_mode):
            raise ManifestError(f"Entry {index} is not a regular file")
        if file_stat.st_size != entry["size"] or file_stat.st_size > MAX_FILE_SIZE:
            raise ManifestError(f"Entry {index} size metadata does not match the file")
        resolved_entries.append((entry, resolved))

    # Hash only after every entry has passed structural, path, and size checks.
    verified: list[dict[str, Any]] = []
    for index, (entry, resolved) in enumerate(resolved_entries):
        if calculate_sha256(resolved) != entry["sha256"]:
            raise ManifestError(f"Entry {index} SHA-256 does not match the file")
        verified.append({**entry, "path": str(resolved)})
    return verified


def safe_output_path(
    output: str | os.PathLike[str], inputs: tuple[str | os.PathLike[str], ...] = ()
) -> Path:
    requested = Path(output).expanduser()
    parent = requested.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ManifestError(f"Output parent is not a directory: {parent}")
    destination = parent / requested.name
    if destination.is_symlink() or (destination.exists() and not destination.is_file()):
        raise ManifestError(f"Output must be a regular, non-symlink file: {destination}")
    destination_absolute = destination.absolute()
    for source in inputs:
        if destination_absolute == Path(source).expanduser().absolute():
            raise ManifestError("Output must not overwrite an input manifest")
    return destination


def atomic_write_json(
    data: Any,
    output: str | os.PathLike[str],
    validator: Callable[[Any], object] | None = None,
) -> Path:
    if validator is not None:
        validator(data)
    destination = safe_output_path(output)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_name = handle.name
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, destination)
        temporary_name = None
        try:
            directory_fd = os.open(destination.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
        return destination
    finally:
        if temporary_name is not None:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass


def atomic_write_json_batch(
    outputs: list[tuple[Any, str | os.PathLike[str], Callable[[Any], object] | None]],
) -> list[Path]:
    """Stage every JSON file before publishing any member of the batch."""
    staged: list[tuple[str, Path]] = []
    destinations: list[Path] = []
    try:
        for data, output, validator in outputs:
            if validator is not None:
                validator(data)
            destination = safe_output_path(output)
            if destination in destinations:
                raise ManifestError("Batch output paths must be distinct")
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                staged.append((handle.name, destination))
                destinations.append(destination)
                json.dump(data, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())

        for temporary_name, destination in staged:
            os.replace(temporary_name, destination)
        staged.clear()
        return destinations
    finally:
        for temporary_name, _ in staged:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
