@demo @english @cli
Feature: English key-feature demonstration of Filescanner

  Scenario: Scan a folder and explain a content-based duplicate report
    Given I begin a recorded terminal demo
    And a demonstration directory contains original and copied files
    When I narrate in "en-US" for at least 8 seconds:
      """
      Filescanner inventories each physical file with its path, byte size, and SHA-256 content hash before duplicate analysis begins.
      """
    And I run "python scan.py <directory> --output scan.json"
    Then "scan.json" contains a SHA-256 value for every file
    When I run "python analy.py scan.json --root <directory> --duplicates_output duplicates.json"
    Then identical files with different names appear in one duplicate group
    When I narrate in "en-US" for at least 8 seconds:
      """
      Matching names and sizes are not enough. Two files are reported together only when their actual content fingerprint matches.
      """
    Then I finish the recorded terminal demo
