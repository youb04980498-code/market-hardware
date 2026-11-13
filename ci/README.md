# Continuous integration

GitHub Actions definitions remain in `.github/workflows/`. They install `requirements-dev.txt` (including the editable service packages), run unit/contract checks and build `ui/`. Application tests remain in `tests/`; pipeline quality tests are not duplicate CI implementations.
