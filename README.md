# File Management Tools

These dependency-free command-line tools scan a directory, detect duplicate
files, and merge scanner manifests. Python 3.11 or later is supported.

## Scan

```bash
python scan.py /path/to/files --output scanned-files.json
```

The scanner writes a versioned JSON manifest with relative paths, sizes, and
SHA-256 hashes. Symlinks and duplicate hard links are not included. Output is
written to a temporary file, synchronized, and atomically moved into place.

## Analyze

```bash
python analy.py scanned-files.json --root /path/to/files
```

`--root` is the explicit boundary within which every manifest path must stay.
Before any referenced file is read, the analyzer validates the complete
manifest schema, required metadata, relative paths, entry limits, file sizes,
and symlink boundaries. It then verifies every SHA-256 hash. Invalid input
returns a nonzero exit code without publishing analysis output.

Optional output names are available through `--duplicates-output`,
`--all-duplicates-file`, `--unique-files-file`, `--many-duplicates-file`, and
`--relationships-file`. Use `--parallel` for large duplicate sets.

## Merge

```bash
python merge.py first.json second.json --output combined.json
python merge.py 'scan-*.json' -o combined.json
```

Only positional input arguments are glob-expanded. `--output` writes exactly
to the requested regular file, cannot overwrite an input, and defaults to
`merged.json`. Malformed options, invalid manifests, unmatched patterns, and
write failures return nonzero. Scanner manifests use this shape:

```json
{
  "schema_version": 1,
  "files": [
    {
      "path": "folder/example.txt",
      "name": "example.txt",
      "size": 7,
      "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    }
  ]
}
```

Run the test suite with:

```bash
python -m pytest -q
```

The step-by-step daily UAT and timed English/Cantonese terminal demonstrations live in `acceptance/`. Run `acceptance/run-uat.sh` for real isolated CLI acceptance or pass `--dry-run` to validate every Gherkin binding.
