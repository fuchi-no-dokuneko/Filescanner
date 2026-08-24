@demo @cantonese @cli
Feature: Filescanner 粵語主要功能示範

  Scenario: 掃描、分析及合併可信檔案清單
    Given I begin a recorded terminal demo
    And a demonstration source tree contains an original copy and unique file
    When I narrate in "yue-HK" for at least 8 seconds:
      """
      Filescanner 會用相對路徑、位元組大小同 SHA-256 內容雜湊記錄一般檔案。符號連結同重複硬連結別名唔會加入可攜式掃描清單。
      """
    And I scan the demonstration tree
    Then the demonstration scan lists three verified files
    When I narrate in "yue-HK" for at least 8 seconds:
      """
      分析前會先按清單重新驗證每個現有檔案，之後先發佈五份報告。即使檔名唔同，相同內容都會歸入同一組，並保留其中一條路徑。
      """
    And I analyze the demonstration scan
    Then the demonstration reports show one duplicate group and one removable copy
    When I prepare a second demonstration manifest
    And I merge the demonstration manifests
    Then the merged demonstration manifest contains four entries
    When I narrate in "yue-HK" for at least 8 seconds:
      """
      合併功能接受指定檔案或者 glob 模式，並以原子方式寫入指定輸出。輸入無效、搵唔到或者唔安全時會回傳非零狀態，唔會取代可信檔案。
      """
    Then I finish the recorded terminal demo
