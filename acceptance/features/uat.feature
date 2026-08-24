@daily @uat @cli
Feature: Daily acceptance of Filescanner commands
  The daily laptop verifies scan manifests, duplicate reports, merge behavior,
  explicit output files, safety boundaries, and actionable command failures.

  Scenario: Scan a nested tree deterministically without aliases or self-output
    Given a nested source tree with regular files hard links and symbolic links
    When I run the scanner with its output inside the source tree
    Then the scanner command succeeds
    And the scan manifest uses schema version 1 with sorted relative paths
    And every scan entry has matching name size and SHA-256 metadata
    And scanner output hard-link aliases and symbolic links are excluded

  Scenario: Publish every duplicate analysis report and parallel size summary
    Given a source tree with one duplicate pair and one unique file
    When I scan the source tree to "scan.json"
    And I analyze "scan.json" with threshold 1 and parallel mode
    Then the analysis command succeeds
    And all five named analysis reports are valid JSON
    And the duplicate map groups only the matching pair
    And extra and retained path reports split the duplicate pair
    And the threshold report contains the duplicate pair and relationships are empty
    And the analysis summary reports verified files groups and duplicate bytes

  Scenario: Do not report equal filenames and sizes with different content
    Given two source subdirectories contain equal-size "same.txt" files with different bytes
    When I scan the source tree to "scan.json"
    And I analyze "scan.json" with default options
    Then the analysis command succeeds
    And the duplicate map is empty
    And the analysis summary reports zero duplicate groups

  Scenario: Reject content changed after scanning without partial reports
    Given a source tree has been scanned and one file is changed without changing its size
    When I analyze "scan.json" with default options
    Then the analysis command fails with "SHA-256 does not match"
    And no analysis output or temporary file is published

  Scenario: Reject an older unverifiable scan document
    Given an older scan JSON has path name and size but no SHA-256 field
    And every referenced file still exists
    When I analyze "scan.json" with default options
    Then the analysis command fails with "missing required metadata"
    And no analysis output or temporary file is published

  Scenario: Reject traversal symlink and colliding analysis destinations
    Given a manifest references a path outside the approved root
    When I analyze "scan.json" with default options
    Then the analysis command fails with "path traversal"
    And no analysis output or temporary file is published
    Given a manifest references a symbolic link inside the approved root
    When I analyze "scan.json" with default options
    Then the analysis command fails with "crosses a symlink"
    And no analysis output or temporary file is published
    Given a valid scanned source tree
    When I analyze with two identical output destinations
    Then the analysis command fails with "output paths must be distinct"
    And no analysis output or temporary file is published

  Scenario: Merge object and legacy-list manifests through a deduplicated glob
    Given object and legacy-list scanner manifests named "part-one.json" and "part-two.json"
    When I merge "part-*.json" and "part-one.json" into "combined.json"
    Then the merge command succeeds
    And "combined.json" uses schema version 1 and contains both entries once
    And the merge summary reports two input manifests

  Scenario: Preserve inputs and existing output when merge validation fails
    Given object and legacy-list scanner manifests named "part-one.json" and "part-two.json"
    When I merge an unmatched pattern into "missing.json"
    Then the merge command fails with "matched no files"
    And "missing.json" is not published
    When I try to overwrite "part-one.json" with a merge
    Then the merge command fails with "must not overwrite an input"
    And the original "part-one.json" bytes are unchanged
    Given a malformed manifest named "broken.json"
    When I merge "broken.json" into "combined.json"
    Then the merge command fails with "Cannot read JSON manifest"
    And "combined.json" is not published

  Scenario: Expose complete command help and reject a missing scan root
    When I request help for every Filescanner command
    Then scan help lists its directory and output arguments
    And analysis help lists root threshold parallel and all report arguments
    And merge help lists input glob and output arguments
    When I scan a missing source directory
    Then the scanner command fails
    And no scan manifest is published
