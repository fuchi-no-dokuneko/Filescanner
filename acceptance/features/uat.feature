@daily @uat @cli
Feature: Daily acceptance of file scanning and duplicate detection
  Duplicate reports must compare file content rather than filenames alone.

  Scenario: Detect identical content under different filenames
    Given a temporary directory contains "one.txt" and "renamed.bin" with identical bytes
    When I run "python scan.py <directory> --output scan.json"
    And I run "python analy.py scan.json --root <directory> --duplicates_output duplicates.json"
    Then "scan.json" contains a SHA-256 value for every file
    And "duplicates.json" contains one group with "one.txt" and "renamed.bin"

  Scenario: Do not report equal names and sizes with different content
    Given two subdirectories each contain "same.txt" with equal size but different bytes
    When I run "python scan.py <directory> --output scan.json"
    And I run "python analy.py scan.json --root <directory> --duplicates_output duplicates.json"
    Then "duplicates.json" does not group the two "same.txt" files

  Scenario: Reject an unverifiable older scan document
    Given an older scan JSON has path, name, and size but no SHA-256 field
    And every referenced file still exists
    When I run "python analy.py scan.json --root <directory> --duplicates_output duplicates.json"
    Then the command returns a nonzero exit code
    And no duplicate report is published
