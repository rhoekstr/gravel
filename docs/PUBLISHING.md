# Publishing Checklist

Step-by-step guide for releasing Gravel on GitHub and PyPI. (conda-forge is not a supported channel.)

## Pre-release checklist

- [ ] Set the version in `pyproject.toml`, `python/gravel/__init__.py`, `CMakeLists.txt`, `docs/conf.py`, the README
      citation and `CLAUDE.md` (`python/tests/test_versions.py` fails if they disagree)
- [ ] Update `CHANGELOG.md`: move "Unreleased" to a dated version heading
- [ ] If the release brings something big, add it to the top of `HIGHLIGHTS.md`
- [ ] Update the supported version in `SECURITY.md`
- [ ] Run the tests: `ctest --test-dir build` and `pytest python/tests/`
- [ ] Build the docs: see [CONTRIBUTING](https://github.com/rhoekstr/gravel/blob/main/CONTRIBUTING.md)
- [ ] Merge the release PR once every check passes

## GitHub release

Replace `X.Y.Z` with the new version.

1. **Tag the merge commit on `main`.** Pushing the tag builds every wheel and publishes to PyPI. A version can't be
   uploaded twice, so check the commit first.
   ```bash
   git tag -a vX.Y.Z -m "Gravel X.Y.Z" origin/main
   git push origin vX.Y.Z
   ```

2. **Watch the "Build wheels + publish to PyPI" workflow**, then install the new version in a clean environment.

3. **Create the GitHub release**, using the version's CHANGELOG section as the description:
   ```bash
   gh release create vX.Y.Z --verify-tag --latest --title "Gravel X.Y.Z" --notes-file notes.md
   ```

## PyPI release

### First-time setup (one-time)

1. **Register on PyPI**: https://pypi.org/account/register/

2. **Set up Trusted Publisher** (OIDC, no API token needed):
   - Go to https://pypi.org/manage/account/publishing/
   - Add a "pending publisher" for:
     - PyPI Project Name: `gravel-fragility`
     - Owner: `rhoekstr`
     - Repository: `gravel`
     - Workflow: `wheels.yml`
     - Environment: `pypi`

3. **Create GitHub environment**:
   - Settings → Environments → New → name: `pypi`
   - (Optional) Add required reviewers

### Each release

The `wheels.yml` workflow handles everything automatically on tag push:
- Builds wheels for Linux (x86_64, aarch64), macOS (arm64), Windows (x86_64), Python 3.10 to 3.13
- Builds source distribution
- Publishes to PyPI via Trusted Publisher

Verify at https://pypi.org/project/gravel-fragility/

## Docs deployment

### One-time setup

1. **Enable GitHub Pages**: Settings → Pages → Source: `GitHub Actions`
2. **Enable the `docs.yml` workflow**: it's already committed

### Each release

Pushes to `main` automatically trigger docs deployment. Verify at `https://rhoekstr.github.io/gravel/`.

## Troubleshooting

### "PyPI upload failed: 403 Forbidden"
Trusted Publisher not configured. See "First-time setup" above.

### "wheel build failed on Windows"
Check `cibuildwheel` output; Windows builds sometimes fail due to missing DLLs. Use `CIBW_BEFORE_BUILD_WINDOWS` to install extra deps.

### "Sphinx docs build fails"
The build treats warnings as errors. Usual causes: a name in `docs/api/python.md` that no longer exists, or a broken
cross-reference. Reproduce it with the commands in CONTRIBUTING.
