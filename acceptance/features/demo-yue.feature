@demo @cantonese @cli
Feature: Filescanner 粵語主要功能示範

  Scenario: 掃描目錄及解釋內容比對結果
    Given I begin a recorded terminal demo
    And a demonstration directory contains original and copied files
    When I narrate in "yue-HK" for at least 8 seconds:
      """
      Filescanner 會先記錄每個實體檔案嘅路徑、大小同 SHA-256 內容雜湊，然後先分析重複檔案。
      """
    And I run "python scan.py <directory> --output scan.json"
    Then "scan.json" contains a SHA-256 value for every file
    When I run "python analy.py scan.json --root <directory> --duplicates_output duplicates.json"
    Then identical files with different names appear in one duplicate group
    When I narrate in "yue-HK" for at least 8 seconds:
      """
      檔名同大小相同並不足夠，只有實際內容指紋一致嘅檔案先會列入同一組。
      """
    Then I finish the recorded terminal demo
