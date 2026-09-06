# Local Gherkin pipelines

Filescanner has three executable, dependency-free terminal pipelines:

- `run-uat.sh` performs the daily scan, analysis, merge, and failure checklist.
- `run-demo-en.sh` runs the timed English terminal demonstration.
- `run-demo-yue.sh` runs the timed Traditional Cantonese demonstration.

Run them from the repository root:

```bash
acceptance/run-uat.sh
acceptance/run-demo-en.sh
acceptance/run-demo-yue.sh
```

Use `--dry-run` to parse all Gherkin and prove each step has exactly one binding without touching fixture files. Real runs use isolated temporary directories and write `checklist.json`, `summary.md`, and `sonar-test-execution.xml` under `build/reports/acceptance/<suite>/`.

Demo narration waits for the configured TTS wrapper and then for any remaining declared time. `DEMO_TTS_COMMAND` receives `DEMO_TTS_LANGUAGE`, `DEMO_TTS_TEXT`, and `DEMO_TTS_MIN_SECONDS`. `DEMO_RECORD_START_COMMAND` and `DEMO_RECORD_STOP_COMMAND` receive `DEMO_SUITE` and `DEMO_REPOSITORY`. Without wrappers, narration prints to the terminal and recording is a no-op.
