## Filter Configuration for release-matching-python-tags.yml

The release-matching workflow uses a YAML-based filter file to control which Python versions are released.

### Filter File Location
`.github/release/python-tag-filter.yml`

### Format
The file uses YAML format with the following fields:

- **version**: A glob pattern to match Python versions (e.g., `3.14.*`, `3.13.*`)
- **release_types**: An array of release types to include. Valid values:
  - `stable` - Production releases (e.g., 3.14.0, 3.13.5)
  - `beta` - Beta releases (e.g., 3.14.0-beta.1)
  - `rc` - Release candidates (e.g., 3.14.0-rc.1)
  - `alpha` - Alpha releases (e.g., 3.14.0-alpha.1)

### Examples

**Example 1: Only stable 3.14.x releases**
```yaml
version: 3.14.*
release_types: [stable]
```

**Example 2: Both stable and beta (multi-line format)**
```yaml
version: 3.13.*
release_types:
  - stable
  - beta
```

**Example 3: All release types**
```yaml
version: 3.12.*
release_types: [stable, beta, rc, alpha]
```

### Running a release

Dispatch **Release Matching Python Tags** on main or change the filter on main. An exact version selects one tag. A missing or empty file selects the latest stable minor series. Dispatch **Release Latest Python Tag** on main for one stable version, optionally overridden by a single upstream version in .github/release/python-tag-override.txt.

Each tag has six targets across Ubuntu 22.04, 24.04 and 26.04 on ppc64le and s390x. Existing standard tarballs are skipped. Free-threaded binaries have a different ABI and are excluded. Start a fresh dispatch after a partial failure to recalculate missing targets. A GitHub rerun can reuse the old plan.

Before publication the build checks PowerShell inputs, runs tests, enforces Trivy thresholds from Make, and smoke tests the image. The publisher validates each archive and its reports, then verifies uploaded names and sizes. Successful targets can publish even when other targets fail. A failed build still marks the run failed.

### Recovery

**Merge Manifest** reads GitHub Releases and the upstream manifest from main. It repairs missing stable metadata, retains existing prereleases, and checks for duplicates and mismatches. After validation the writer commits both manifest layers together on main. Unchanged runs skip the commit. Pushes changing versions-manifests/*.json on main also trigger reconciliation. No build artifacts are required. **Backfill Release Manifests** also includes tags explicitly listed in manifest-backfill.yml, including prereleases. Invalid or conflicting entries stop reconciliation for review.

The daily run at 04:17 UTC also reconciles manifests. It can update metadata even when scheduled binary publication is disabled. If a branch rule rejects a direct push, the bot proposes the same files through the automation/release-manifests PR. This fallback requires Actions PR creation permission. Other push errors fail the job. No force push is used on main.

### Failure reporting

The first failed job in a completed workflow opens an issue. Each affected matrix target and failed step has its own issue. Repeat failures update the job link. A successful run of that job closes the matching issues, including after a manual retry. Skipped jobs and cancelled workflows leave issues unchanged. PR events are tracked separately from branch runs, scoped to the source repository and branch. The tracker reads job metadata and runs only code from the default branch.

Partial releases follow both paths. Successful binaries can reach the manifest while failed targets get issues. A manifest validation error prevents the push and creates a separate incident. See the job link in the issue for the detailed log.

### Repository variables

| Variable | Default | Effect |
|---|---|---|
| PYTHON_SERIES | unset | Space-separated stable series such as `3.13 3.14`. Unset reports all upstream stable versions. |
| AUTO_RELEASE | unset | Only `true` with a nonempty PYTHON_SERIES enables daily builds. Review the dry run first. The maximum is 256 missing builds per run. |
| CI_INCIDENTS | unset | Enabled by default. Set to `false` to disable automatic issue creation, updates and closure. |

Unset AUTO_RELEASE to stop scheduled builds. Manual dispatch and filter pushes remain available. Scheduled publishing excludes prereleases pending [release policy #18](https://github.com/IBM/python-versions-pz/issues/18).

### PowerShell maintenance

A PowerShell override change on main starts archive generation. Manual generation is also available. Weekly validation and relevant PRs check patches and run the image on all six targets. Shared checks use scripts/powershell-prereqs.sh and fall back to Makefile versions.
