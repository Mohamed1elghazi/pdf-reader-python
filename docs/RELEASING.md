# Releasing

The current release version is recorded in the root `VERSION` file. Git tags
use a `v` prefix, for example `VERSION` value `1.1.0` corresponds to tag
`v1.1.0`.

## Versioning policy

Use Semantic Versioning (`MAJOR.MINOR.PATCH`):

- **PATCH** (`1.1.1`): backward-compatible fixes.
- **MINOR** (`1.2.0`): backward-compatible features.
- **MAJOR** (`2.0.0`): incompatible changes.

## Release checklist

1. Update `VERSION` and add a dated entry to `CHANGELOG.md`.
2. Run the checks from the README:

   ```powershell
   python -m compileall -q .
   python -m unittest discover -s tests -v
   ```

3. Commit the changes to `main` and wait for GitHub Actions to pass.
4. Create the release from the latest `main` commit:

   ```powershell
   gh release create v1.1.1 --target main --title "PDF Reader v1.1.1" --notes "See CHANGELOG.md for details."
   ```

5. If distributing a Windows executable, attach it to the GitHub Release.
   Do not commit generated files from `build/` or `dist/` to the source repo.

Replace `1.1.1` in the example with the new `VERSION` value and its matching
`v`-prefixed tag.
