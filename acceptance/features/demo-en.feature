@demo @english @cli
Feature: English key-feature demonstration of Filescanner

  Scenario: Scan analyze and merge trustworthy file manifests
    Given I begin a recorded terminal demo
    And a demonstration source tree contains an original copy and unique file
    When I narrate in "en-US" for at least 8 seconds:
      """
      Filescanner inventories regular files with relative paths, byte sizes, and SHA-256 content hashes. Symbolic links and duplicate hard-link aliases are excluded from the portable scan manifest.
      """
    And I scan the demonstration tree
    Then the demonstration scan lists three verified files
    When I narrate in "en-US" for at least 8 seconds:
      """
      Analysis verifies every current file against that manifest before publishing five reports. Identical content is grouped even when filenames differ, while one path from each group is retained.
      """
    And I analyze the demonstration scan
    Then the demonstration reports show one duplicate group and one removable copy
    When I prepare a second demonstration manifest
    And I merge the demonstration manifests
    Then the merged demonstration manifest contains four entries
    When I narrate in "en-US" for at least 8 seconds:
      """
      Merge accepts explicit files or glob patterns and writes the requested output atomically. Invalid, unmatched, or unsafe inputs return a nonzero status without replacing trusted files.
      """
    Then I finish the recorded terminal demo
