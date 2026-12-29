# OpenCVS

**English** | [中文](README_ZH.md)

CVS version control for current IntelliJ IDEA releases — a community-maintained fork of JetBrains' frozen CVS plugin.

> **Not affiliated with the OpenBSD OpenCVS project or JetBrains.**

[JetBrains Marketplace](https://plugins.jetbrains.com/plugin/34911-opencvs) ·
[Releases](https://github.com/jieyuexing/intellij-cvs-plugin/releases) ·
[Changelog](#changelog) ·
License: [Apache 2.0](LICENSE)

## Features

- Check out, update, commit, compare, browse history and annotate CVS working copies from the IDE.
- Connection types of the original plugin: `pserver`, `ext`, SSH and local repositories.
- English and Chinese UI; labels follow the IDE display language.
- Fixes and additions over the last official release (`223.0`):
  - installs on IntelliJ IDEA **2023.2** through **2026.3**;
  - CVS roots are discovered from disk, so initial status no longer needs “Reload from Disk” on 2023.2;
  - faster repository and status scans for large or nested working copies;
  - read-only repository verification for working copies whose timestamps were rewritten by copying;
  - cancellable, batched rollback with error reporting;
  - `~/.cvspass` is written with LF line endings, so command-line CVS keeps authenticating after an IDE login;
  - canceled or failed content requests no longer produce a whole-file diff.

## Installation

The plugin id is `io.github.jieyuexing.cvs`, different from the official `CVS` plugin. **Disable or uninstall the official CVS plugin** before installing OpenCVS; both register the same actions.

### JetBrains Marketplace

**Settings → Plugins → Marketplace**, search for **OpenCVS**.

### GitHub plugin repository (recommended for the latest fixes)

Add this URL in **Settings → Plugins → ⚙ → Manage Plugin Repositories → +**:

```text
https://raw.githubusercontent.com/jieyuexing/intellij-cvs-plugin/main/updatePlugins.xml
```

New versions then appear under **Settings → Plugins → Installed** like any other update. Marketplace versions are reviewed by JetBrains and may arrive later than GitHub releases; both channels publish the same signed ZIP and version numbers.

### Manual

Download `intellij-cvs-plugin-<version>.zip` from [Releases](https://github.com/jieyuexing/intellij-cvs-plugin/releases), then **Settings → Plugins → ⚙ → Install Plugin from Disk…** and restart.

Releases since `262.0.2` are signed with a self-signed certificate ([docs/signing-cert.pem](docs/signing-cert.pem)). Outside the Marketplace the IDE may show the signer as untrusted.

## Compatibility

Install range: build `232` – `263.*` (IntelliJ IDEA 2023.2 – 2026.3). Release builds compile against IDEA 2026.2.1 (local builds also support compiling against IDEA 2026.3).

The Marketplace also offers the plugin for other JetBrains IDEs in the same build range (PyCharm, WebStorm, GoLand and others). They can install it, but they are not tested.

### Target IDE versions

Only the **Active** rows are built and tested by the maintainer; other versions inside the install range are best effort.

| Priority | IDE | Build line | Status |
| --- | --- | --- | --- |
| **Active (primary)** | IntelliJ IDEA 2026.3.x | `263.*` | Supported; maintainer IDE |
| **Active (release baseline)** | IntelliJ IDEA 2026.2.x | `262.*` | Supported; CI compile baseline |
| **Active (secondary)** | IntelliJ IDEA 2023.2.8 | `232.*` | Supported; Java 17 bytecode |
| Historical | IntelliJ IDEA 2020.3 – 2022.1.4 | `203` – `221` | Use the official plugin `223.0` |
| Other | — | — | Not guaranteed until added as Active |

## Troubleshooting

### Many changes whose contents are identical

CVS records a revision and a checkout timestamp in `CVS/Entries`; it keeps no full local comparison index. If copying a working copy rewrites file timestamps, CVS must conservatively report unchanged files as modified.

Use **VCS → CVS → Verify Local Contents with CVS Repository...**. It runs a read-only dry-run update with the configured CVS login and records SHA-256 only for timestamp-mismatched files that the server does not report and that stay stable during verification. Working files, `CVS/Entries` and the repository are not modified; errors, warnings, cancellation or concurrent changes leave the cache untouched.

**Trust Current Contents and Build Local Baseline...** remains an offline escape hatch, but it also accepts existing local edits when `CVS/BaseRevisions` is unavailable. **Clear Local Content Baseline...** restores conservative status.

### Diff shows the whole file as changed

Fixed in `262.0.3`. Earlier versions could cache an empty base revision when a content request was canceled. Updating is enough: zero-byte files under `CVS/BaseRevisions/` are now ignored and fetched again.

### Command-line `cvs` fails with “authorization failed” after logging in from the IDE

Fixed in `262.0.1`. Earlier versions rewrote `~/.cvspass` with the IDE's default line separator; with CRLF, GNU CVS sends a wrong password. Convert the file back to LF (`0600` permissions) or log in again after updating.

### IDEA 2023.2 on macOS crashes while rolling back

IDEA 2023.2.8 ships JBR 17.0.12. A large expanded Changes tree can trigger [JBR-7659](https://youtrack.jetbrains.com/issue/JBR-7659): the macOS accessibility bridge recursively posts tree-expanded events and macOS terminates the IDE with `Too many nested CFRunLoopRuns`. This is a runtime failure, not a plugin exception; repository-backed rollback already runs in its own cancellable background task.

If VoiceOver and IDE accessibility are not needed, add `-Dsun.awt.mac.a11y.enabled=false` in **Help → Edit Custom VM Options** and restart. Otherwise use a newer IDE/JBR and collapse the large Changes tree before refreshing.

## Reporting issues

Open an issue on [GitHub](https://github.com/jieyuexing/intellij-cvs-plugin/issues) and include:

- the IDE build number from the About dialog (for example `IU-262.11879.100`) and the operating system;
- the OpenCVS version shown under **Settings → Plugins → Installed**;
- what you ran (update, commit, …) and on what: the whole project, some directories or single files;
- the full stack trace, or the relevant part of `idea.log` (**Help → Show Log in Finder/Explorer**).

If OpenCVS works well for your project, starring the [GitHub repository](https://github.com/jieyuexing/intellij-cvs-plugin) or leaving a rating on the [JetBrains Marketplace](https://plugins.jetbrains.com/plugin/34911-opencvs) helps other teams find it.

## Changelog

| Version | Date | Changes |
| --- | --- | --- |
| `262.0.19` | 2026-12-29 | Incoming keeps pending edits visible when another branch deletes the same file. It also keeps pending deletions visible when another branch adds a file at the same path (reported by @LinAcme, #11). You may see more lingering deletion entries from other branches. Incoming can now refresh even if a CVS directory entry has no revision number. |
| `262.0.18` | 2026-12-29 | The first change to an existing file on a branch is shown as modified and compared with the branch base, instead of as a new file. If that first commit deletes the file, it is shown as deleted. Incoming keeps both until you update; previously they could disappear on the first refresh, and a deletion could stay listed forever (#7). After an update that switches branch, tag or date and removes files, Incoming is refreshed against the new working copy state. |
| `262.0.17` | 2026-12-28 | Fix an IDE freeze when opening a historical revision (#6). Text files with CRLF locally and LF in the repository are no longer reported as differing only in line separators (#8). Compare with Latest Repository Version takes the latest revision from `cvs status`, so branch working copies are compared with the branch instead of trunk; if it cannot be determined, a load failure is shown (#9). Resolve / Merge opens cleanly merged files in a read-only three-pane diff; files with conflicts still use the merge dialog (#10). File history keeps commit messages that contain pasted CVS log output. |
| `262.0.16` | 2026-12-21 | Recognize update messages that GNU CVS prints with the `cvs update:` prefix for local repositories, so binary merges and conflicts with files removed in the repository are no longer reported as removals or ordinary changes. File history keeps commit messages whose last line is a row of `=` characters. The watchers list no longer repeats the file name and user in the Actions column. Bytes above 127 read one at a time from the CVS connection keep their value. |
| `262.0.15` | 2026-12-21 | Keep the old revision of files that could not be deleted or replaced during update (for example, locked files) even when the IDE runs in Chinese, so the next update retries them. Report truncated `CVS/Entries` lines as a corrupted Entries file instead of failing with an index error or misreading fields. Update preview (`-n`) no longer overwrites existing merge backups. Recognize GNU CVS conflict messages for files added independently on both sides, and match quoted paths in removal messages. Read less during text uploads, root discovery, history grouping and sticky tag loading. |
| `262.0.14` | 2026-12-21 | Fix IDE freezes while loading repository history: history is loaded quietly without streaming the full `cvs rlog` output into the CVS console, and console output is now written in batches instead of one editor update per line. Contributed by [@avegaweiss](https://github.com/avegaweiss) ([#5](https://github.com/jieyuexing/intellij-cvs-plugin/issues/5)). |
| `262.0.13` | 2026-12-20 | Declare the update thread for CVS actions: fixes "VCS_VIRTUAL_FILES is requested on EDT" errors on IntelliJ IDEA 2026.3 and re-enables CVS menu items (Check Out, Create Branch/Tag, Edit and Watch, Work Offline) that were greyed out or hidden there. Index tags by revision and cache revision branch data to speed up history for files with many revisions and tags. Contributed by [@avegaweiss](https://github.com/avegaweiss) ([#4](https://github.com/jieyuexing/intellij-cvs-plugin/issues/4)). |
| `262.0.12` | 2026-12-07 | Reduce overhead during large-repository updates and empty-directory pruning: reuse the initial upload-estimation scan when a plain update stays below the batching threshold, switch `LocalFiles` tracking from `ArrayList` to `LinkedHashSet` to avoid quadratic scans in large flat directories, skip reading `CVS/Entries` for directories with non-prunable subdirectories, and skip unchanged transfer-progress text refreshes. |
| `262.0.11` | 2026-12-03 | Support IntelliJ IDEA 2026.3 (install range `232`–`263.*`). Fix conflicted files offering no way to merge: Resolve now opens the merge dialog. The plugin description and change notes are English only; messages from the bundled CVS client library follow the IDE language. |
| `262.0.10` | 2026-12-03 | Fix an `IllegalArgumentException` ("Fraction is expected to be `null` or a value in [0.0; 1.0]") during update on IDEA 2026.2: a file scanned twice was counted twice in the update progress, pushing it above 1.0. Duplicates are now counted once and the reported progress is kept within [0, 1] ([#2](https://github.com/jieyuexing/intellij-cvs-plugin/issues/2)). |
| `262.0.9` | 2026-11-24 | Fix updates aborting midway on IDEA 2026.2 when the server removes or overwrites a locally read-only file: the read-only attribute is set on the file itself again instead of through the VFS outside a write action ([#1](https://github.com/jieyuexing/intellij-cvs-plugin/issues/1)). |
| `262.0.8` | 2026-10-12 | Stop detecting tracked CVS subdirectories as independent roots; automatically collapse redundant CVS mappings when their parent is still owned by CVS, with rollback history. Preserve child-only mappings, other VCS/none boundaries and independent nested checkouts. |
| `262.0.7` | 2026-10-11 | Files whose timestamps drifted but whose content is unchanged (for example after copying the working copy) are no longer re-uploaded on every update: content hashes are cached, and the server's confirmation repairs the timestamps. Plain updates that would upload more than 20 MB now run in batches; finished batches persist even when canceled. |
| `262.0.6` | 2026-10-10 | Fix operations hanging forever after the server stayed silent past the read timeout (now fail with the timeout error, and stay cancellable); default timeout raised from 10 to 300 seconds. |
| `262.0.5` | 2026-10-09 | Remove the remaining internal root APIs; automatically expand container mappings with rollback records, retain nested roots and IDEA 2023.2 status handling. Verifier: zero internal API usages and compatibility problems on IU-232/243/253/261/262. |
| `262.0.4` | 2026-10-09 | Internal API usages replaced with public APIs or plugin-owned code (30 of 32 reported for IDEA 2026.2); remaining hard-coded UI texts moved to English/Chinese bundles. |
| `262.0.3` | 2026-10-09 | Canceled or failed content requests no longer cache an empty diff baseline; zero-byte `CVS/BaseRevisions` caches are ignored and refreshed. |
| `262.0.2` | 2026-10-09 | Renamed to OpenCVS; original icons; signed distribution for GitHub and the Marketplace. |
| `262.0.1` | 2026-10-09 | `~/.cvspass` is always written with LF line endings. |
| `262.0` | 2026-08-03 | First community release: install range 232–262.*, Java 17 bytecode, disk-based root discovery, faster status scans, repository verification and local content baseline, cancellable batched rollback, Chinese UI. |

## Background

JetBrains moved CVS out of the main IntelliJ IDEA tree in 2019.2, [deprecated it](https://blog.jetbrains.com/idea/2020/11/cvs-integration-deprecation) in 2020-11 and kept the source in [intellij-obsolete-plugins](https://github.com/JetBrains/intellij-obsolete-plugins/tree/master/cvs). The official Marketplace plugin ([10746-cvs](https://plugins.jetbrains.com/plugin/10746-cvs), id `CVS`) is frozen at **`223.0`** (published around 2022-12), compatible with build `203.1` – `221.*` (IntelliJ IDEA 2020.3 – 2022.1.4) and provided as-is.

| When | What |
| --- | --- |
| Before 2019.2 | CVS shipped with IntelliJ IDEA. |
| 2019.2 | Moved to `intellij-obsolete-plugins`. |
| 2020-11 | Deprecation announced. |
| ≈2022-12 | Last official release `223.0`; newer IDEs are outside its range. |
| 2026-07 | This fork starts from the obsolete-plugins source with a new id, vendor `jieyuexing` and version `262.0`. |
| 2026-10 | Renamed to OpenCVS; GitHub update channel and Marketplace submission. |

## Maintenance policy

- This is a community restart, not a promise of support for every IDE release.
- The maintainer prioritizes the IDE versions in the **Active** rows; issues and pull requests for other versions are welcome but may wait for verification.
- Original code and CVS behavior are kept by default; changes are minimal and reversible. Contributor rules: [AGENTS.md](AGENTS.md) (in Chinese).

## Status

- [x] Standalone Gradle build (IntelliJ Platform Gradle Plugin 2.18.1, JBR 25) and install range `232` – `263.*`
- [x] Install and root-discovery smoke on IDEA 2023.2.8 and 2026.2
- [x] Chinese UI bundles switched by IDE language
- [x] GitHub update channel and signed releases
- [x] Listed on JetBrains Marketplace (approved since `262.0.6`, see [docs/release.md](docs/release.md), in Chinese)
- [ ] Large-directory rollback smoke on 2023.2.8 and 2026.2 (batched restore, visible Cancel, partial-cancel recovery, no `.#file.revision` leftovers)
- [ ] Rust Phase 0: Java baseline profiling and go/no-go decision ([roadmap](docs/rust-performance-roadmap.md), in Chinese; planning only)

## Development

```bash
# JBR 25 from IntelliJ IDEA
export JAVA_HOME="$HOME/Applications/IntelliJ IDEA.app/Contents/jbr/Contents/Home"
python3 scripts/check_i18n_keys.py
python3 scripts/check_rust_roadmap.py
./gradlew buildPlugin            # build/distributions/intellij-cvs-plugin-<version>.zip
./gradlew verifyPlugin           # Plugin Verifier against local IDEA and 2023.2.8
```

The Gradle `test` task is disabled. Tests are the `*_test.py` scripts under `testSource/com/intellij/cvsSupport2/`: each one compiles a small Java harness against the production sources and runs it, for example `python3 testSource/com/intellij/cvsSupport2/progress_overshoot_test.py`. Most need only `JAVA_HOME`; set `CVS_IDEA_LIB` to the IDE's `lib` directory when the IDE is not at the default macOS location. [.github/workflows/windows-tests.yml](.github/workflows/windows-tests.yml) runs them on Windows and shows which scripts take the IDE path as an argument or need a `cvs` binary.

Releases go through `scripts/release.py prepare|publish`; signing, the GitHub update channel and Marketplace uploads are described in [docs/release.md](docs/release.md) (in Chinese). Platform notes: [docs/platform-2026.2-notes.md](docs/platform-2026.2-notes.md) · task boundaries: [docs/task-mechanism.md](docs/task-mechanism.md) (in Chinese).

| Path | Role |
| --- | --- |
| `cvs-plugin/` | Plugin sources and `META-INF/plugin.xml` |
| `cvs-core/` | Core CVS client and UI support |
| `javacvs-src/` | JavaCVS library sources |
| `smartcvs-src/` | SmartCVS-derived sources |
| `lib/trilead-ssh2-build213.jar`, `trilead-ssh2-build213/` | SSH library JAR, license and original README |
| `testSource/` | Tests |
| `scripts/` | Checks, release and signing tools |
| `docs/` | Platform notes, release contract, roadmap |

The build uses `lib/trilead-ssh2-build213.jar`, which includes JetBrains’ `SelfConnectionProxyData` patch. The Trilead source, examples, javadoc, FAQ and HISTORY have been removed. Restore them from the last commit that contains them with `git restore --source=0f6dbd3 -- trilead-ssh2-build213`.

## License

The plugin is licensed under the [Apache License 2.0](LICENSE), as is the upstream JetBrains source. Bundled components keep their own licenses: JavaCVS under the Sun Public License ([javacvs-src/sun-public-license.txt](javacvs-src/sun-public-license.txt)) and Trilead SSH-2 under a BSD-style license ([trilead-ssh2-build213/LICENSE.txt](trilead-ssh2-build213/LICENSE.txt)). Provenance: [SOURCE.txt](SOURCE.txt).
