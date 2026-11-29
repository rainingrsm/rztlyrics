# RZT Lyrics verification

- For prose-only edits, check the diff and any changed links or commands. Skip application tests when runtime behavior is unaffected.
- Start with the smallest check that covers the change. From `backend/`, use `uv run pytest tests/<file>.py` or a specific test node. From `frontend/`, use `npm run test -- --run src/<file>.test.ts`. Run the relevant lint, build, or manual check when it covers a risk the test misses.
- Run the full suite for the affected area when changing shared behavior, public contracts, dependencies, or several interacting modules, or when focused checks cannot cover the regression risk. Run both suites for changes that affect the frontend/backend contract. Follow any checks explicitly requested by the user.
- Reuse passing results while the inputs to those checks stay unchanged. After a failure, inspect the relevant output, fix the cause, and rerun the failing check first. Use the existing result of an identical CI check for the same code and configuration when it is already available.
- For FFmpeg checks, report the exit code and a short `ffprobe` summary when relevant. On failure, show the relevant tail of the log. Read more of the log when needed to diagnose the failure.
- For UI changes, check the affected component in both light and dark themes. Take screenshots only when visual comparison is needed.
