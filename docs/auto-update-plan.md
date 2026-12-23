# RBC Community Map update plan

Proposed design for GitHub Releases, covering Windows, Linux, macOS and sideloaded Android. This document
describes future work. The existing 1.0.6 client needs one manual upgrade to receive the updater.

## What users get

Check once on each interactive startup by default. The map remains usable while checking, downloading and
verifying. Show a small, dismissible notice only when a compatible release is available. Show installed and
offered versions, download size, release notes, platform-specific installation steps and any restart or
migration warning. Never interrupt a login with an installer.

| Installation                                         | After the user chooses Update                                          | Who completes installation                       |
|------------------------------------------------------|------------------------------------------------------------------------|--------------------------------------------------|
| Windows, per-user NSIS                               | Verify, close the map, install, restart and check health               | Standalone helper and signed installer           |
| Linux DEB, RPM or Arch                               | Show the configured repository’s candidate and open the system updater | System package manager with normal authorization |
| Mac, Intel or Apple Silicon, current budget          | Verify the DMG and reveal it in Finder with instructions               | User replaces the app and reopens it             |
| Android, direct APK                                  | Verify and stage the APK, then open Android's confirmation screen      | System package installer                         |
| Source checkout, unknown or externally managed build | Show release information and the appropriate upgrade instructions      | User or existing package manager                 |

No paid Apple account is required for the planned Mac checks and downloads. Mac installation can still be
blocked by system policy. No Play Store listing, separate Android updater APK or dedicated update server is
planned.

## Preferences and timing

Put Updates in the desktop settings menu and always provide Help → Check for Updates. Mirror the controls in
Android settings. Keep application updates independent of the existing startup refresh of map data.

| Preference                 | Default            | Behavior                                                                                                   |
|----------------------------|--------------------|------------------------------------------------------------------------------------------------------------|
| Frequency                  | On startup         | On startup, daily, weekly, monthly or never                                                                |
| Download automatically     | Off                | Only compatible, authenticated packages. On Android default to unmetered networks when enabled             |
| Install on next clean exit | Off                | Offer only on supported Windows installs after recovery testing. Respect cancellation and skip OS shutdown |
| Channel                    | Stable             | Add preview only after the publisher supports a separate signed feed and version ordering                  |
| Keep previous version      | On where supported | One known-good desktop package for recovery. Keep until the new version passes health checks               |

- Startup means one cold interactive launch. Ignore diagnostic runs, Android activity recreation, helper
  launches and the first relaunch after installation. Daily, weekly and monthly mean 24 hours, 7 days and 30
  days since the last successful check. Check when due at launch or while active. No resident service or wake-up
  job. Never disables scheduled checks and downloads.
- **Remind tomorrow** suppresses that offer for 24 hours. **Skip this version** suppresses that exact release
  and target. A newer release clears it. A manual check bypasses timing, skip and snooze, respects service rate
  limits and reports the result. Share one in-flight check across windows.
- Store preferences in the desktop SQLite settings table under update-specific names. Use Android private
  preferences on mobile. Store cache, verified staging files and transaction state separately under per-user
  application storage, outside the installation directory. The helper must work without opening the game
  database. Keep staging separate from both desktop credential profiles and coordinate updates across profiles.
- On timeout or offline startup, continue quietly. Use bounded connection and read timeouts, a total deadline,
  conditional requests and backoff with jitter. Honor Retry-After and GitHub rate-limit resets. Keep the
  previous successful check time on failure. Manual errors offer Retry and View releases. A verification failure
  blocks installation and is visible to the user.
- Disclose that checks contact GitHub. Send no credentials, character names, game cookies, database contents,
  machine IDs or telemetry. Use a network client separate from the game WebView. Render release notes as plain
  text.

## Components and integration

1. Add a small, UI-independent Python package under `updater/` with release discovery, version comparison,
   target selection, verification, download and transaction modules. Keep platform installers behind separate
   adapters. Use the same metadata and test fixtures on Android even if native code handles verification or
   installation.
2. In [the desktop entry point](../main_1.0.6.py), schedule the check after the main window appears and the
   splash closes. Use a Qt worker with queued signals. Keep `_start_startup_update` dedicated to game data.
   Extend `create_menu_bar` and reuse the current settings access pattern. Handle cancellation and worker
   completion in `closeEvent`, including its existing deferred-close path. Do not import the desktop entry point
   from the updater.
3. Package **RBC-Map Updater** as an independent desktop entry point with its own minimal runtime and recovery
   UI. Permit standalone check, installation of a verified pending release, repair of the installed version and
   compatible rollback. Offer a Start menu shortcut on Windows and a launcher on Linux. On Mac initially limit
   it to checks, downloads and Finder handoff. CLI actions and UI use the same policy. No arbitrary command,
   destination or download URL arguments.
4. Give the helper a protocol version independent of the app version. On Windows run a verified copy with its
   dependencies from a private directory outside the tree being updated. Ship its replacement with the new
   application. A running copy finishes its transaction before cleanup. Linux upgrades the helper in the
   package. Mac replaces it with the bundle. If a required protocol is too new, offer a compatible intermediate
   release or manual installer.
5. Record an installation descriptor at build time with application ID, version, OS, CPU, package family,
   supported protocol and data compatibility. Cross-check it against the actual installation and package owner.
   Unknown ownership means notification only. Never modify a Git checkout or infer Linux package type from
   distribution name alone.

## Release contract

Use [GitHub's release API](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) for
discovery in `JELollis/RBC-Map`. Treat the latest stable release as a candidate. Ignore drafts and previews. Use
the actual tag returned by GitHub. Compare numeric version components so 1.0.10 follows 1.0.9. Reject malformed
versions, tag mismatches and downgrades. Only repair or explicit recovery may reinstall an equal or older
approved package.

The [build workflow](../.github/workflows/release-build.yml) and
[publisher](../.github/workflows/publish_release.yaml) currently produce six ZIPs containing native packages and
checksum files. Keep their names and manual download paths. Add two top-level assets, `updates-v1.json` and its
detached signature `updates-v1.json.sig`. Use the signed manifest as the sole authority for automated downloads.

| Signed fields                                                                                        | Purpose                                                                 |
|------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|
| Schema, product, channel, release sequence, tag, source commit, issue time, key ID                   | Bind the feed to this project and reject stale or incompatible metadata |
| Target ID, app version, OS, CPU, package family, minimum OS and updater protocol                     | Select one compatible build                                             |
| GitHub asset name, byte length and SHA-256, exact inner package names, sizes and SHA-256 values      | Verify the transport archive and each intended package                  |
| Minimum upgrade source, data format before and after, supported reader range, rollback compatibility | Decide whether a direct upgrade and subsequent recovery are safe        |
| Android package name, versionCode, minimum SDK, supported ABIs and release certificate identity      | Prevent incompatible APK installation                                   |
| Per-target availability, withdrawn versions and short release notes                                  | Pause a faulty rollout and explain the update                           |

**Independent release schedules.** Start with six desktop targets. Add Android only when the playable release
exists. A manifest can point to a previously published asset by its signed source tag and exact asset name.
Carry forward the latest supported target when another platform ships alone. Validate the referenced asset
before publishing. Compare each target's version independently of the catalog sequence. Do not publish a probe
or offer a desktop-only version to a phone. If Android later needs a separate release cadence, keep its releases
out of desktop latest discovery or move to a dedicated signed catalog before splitting the workflow.

**Trust and delivery**

- Use a maintained Ed25519 verification library with embedded public keys. Verify the exact downloaded bytes
  before parsing. Bound the manifest size, reject duplicate keys, unknown schemas, ambiguous targets and invalid
  fields. Test verification inside each frozen runtime and the actual Android build. If the Python dependency
  cannot ship on Android, use a supported native verifier or keep manual downloads there until it passes.
- Keep signing credentials out of the repository and ordinary build jobs. Use a protected signing environment
  with a separate approval boundary, a protected backup key and a documented rotation drill. Add a new trusted
  public key through an already trusted release before switching. A compromised trust root requires an
  independently authenticated recovery release.
- Track the highest verified catalog sequence and digest. Reject older sequences and conflicting content at the
  same sequence. Recheck before installation, including deferred installations. If offline, retain staged files
  and defer installation. A newer signed catalog can withdraw a bad target. Pause installation when the feed
  cannot be authenticated. Previously unseen clients still depend on GitHub serving the current catalog.
- Derive HTTPS URLs from fixed repository coordinates and validated tags and asset names. Limit redirects to
  approved GitHub asset hosts. Download to a private temporary file with size and free-space limits. Verify
  length and digest before renaming. Extract only the declared regular files with bounded sizes. Reject links,
  duplicates, traversal and extra executables. Reverify at handoff and protect against file replacement. Never
  execute instructions from release notes.
- The existing checksum inside a ZIP is useful for corruption checks. Signing the catalog independently
  authenticates the expected hashes. Platform code signing and OS authorization remain separate checks.

## Publishing changes

1. Keep `RELEASE_VERSION`, `VERSION_NUMBER`, the versioned entry point and
   [release checks](../tools/check_release_version.py) synchronized. Build all packages from the selected
   commit. Add signed helper binaries to the existing isolated Windows signing process. Preserve the
   [packaging rules](../tools/packaging/README.md) for resources, keyring and user files.
2. After final signing and ZIP assembly, generate a deterministic manifest from verified artifacts. For RPM and
   Arch explicitly identify the installable main package and exclude debug packages from installation. Keep the
   six-ZIP check scoped to desktop ZIPs. Validate the complete expected asset set separately, including the
   manifest, signature and any APKs.
3. Sign only validated metadata in an isolated job. Never run release binaries or code supplied by a build
   artifact in the signing job. Pin the catalog sequence and issue time across retries. Preserve the current
   draft, tag and retry behavior. Re-download and verify the uploaded assets and signature before making the
   release public.
4. Test the actual draft layout with a read-only verifier. After publication, run an anonymous discovery check
   for each target. If a release is bad, publish a higher-sequence catalog under a new release tag disabling the
   affected target, then ship a higher-version fix. Preserve existing release artifacts. Document who can
   approve, pause and resume publishing.

## Platform installation details

### Windows

Keep the [NSIS installer](../tools/packaging/RBC%20Community%20Map.nsi) and its per-user path
`%LOCALAPPDATA%\Programs\RBC-Map`. Preserve `%LOCALAPPDATA%\RBC-Map` and `RBC-Map-SQLite`. Verify the installer
and helper against Windows trust policy and expected publisher identity. Do not request elevation for a standard
installation.

The current installer copies over existing files. Add a tested upgrade mode that stages a clean sibling
directory, checks required resources and switches directories with a recovery journal. Preserve shortcuts,
uninstall registration and version metadata. Detect legacy session directories or unrecognized local files
before cleanup. Preserve them and stop for manual review if ownership is uncertain. Never recursively remove an
arbitrary supplied path.

Wait for all map instances and WebEngine subprocesses using the installation to exit. Retry short-lived locks,
then offer Retry or Cancel. Keep the old tree until health confirmation. On failure restore it and its
registration if data compatibility permits. A standalone recovery launcher must remain reachable if a crash
occurs between renames.

### Linux repositories and SFTP publishing

**Agreed approach.** Use the existing web server for stable APT, DNF/YUM and pacman repositories over HTTPS.
GitHub Actions publishes via SFTP. Keep the GitHub release ZIPs as manual downloads. Clients need no SFTP
access. This extends release automation without adding routine manual uploads.

**Shared storage and standby server.** Ubuntu and servedaderb use the same LinuxRepos CIFS share. The repository
root is `/mnt/LinuxRepos/rbc-map/`. Keep `staging/` outside every web alias. Publish only the `public/` subtree
containing apt, rpm, arch and keys. Both servers have a read-only bind mount unit at
`/etc/systemd/system/srv-rbcrepo.mount` and a matching disabled Apache site at
`/etc/apache2/sites-available/rbc-map-repo.conf`. Apache reads `/srv/rbcrepo`. This avoids granting the web user
broader access to /mnt. The standby protects against a web server outage. Both machines depend on the same
storage and need a separate backup for storage failure.

Before going live, configure persistent mount activation, test after reboot and verify that the public subtree
remains read-only on both hosts. Replace the reserved placeholder hostname, configure DNS and TLS, then test
both virtual hosts independently. When the CIFS share times out, retry that mount and verify the source before
publishing. Never write into the local directory underneath an unavailable mount. Use a local SFTP inbox and
verify uploads locally before copying to staging with retries and destination checksum verification. A failed or
partial copy must leave the current repository unchanged. Deploy once to shared storage and check both
endpoints.

**One-time setup**

- Choose the HTTPS base URL, tested distribution versions, supported architectures, storage budget and retention
  window. Test each target independently. A Fedora build does not establish Enterprise Linux compatibility.
- Provision a restricted SFTP account with no shell and write access only to repository storage. Keep staging
  outside the public path. Confirm same-filesystem atomic rename support and test promotion before enabling
  publication. If the server lacks atomic replacement, use a server-managed promotion step.
- Configure a protected GitHub deployment environment with SFTP_HOST, SFTP_PORT, SFTP_USERNAME,
  SFTP_REMOTE_PATH, a pinned SFTP_KNOWN_HOSTS obtained independently and a secret SFTP_PRIVATE_KEY. Rotate
  deployment credentials separately from signing keys. Never copy private signing keys to the server.
- Publish HTTPS setup instructions, public keys and independently verifiable fingerprints. Explain the one-time
  trust decision and how to remove the repository. Existing manual installations can opt in without
  uninstalling. Use the same package name and test version ordering against earlier downloads.

| Repository | Publication and trust                                                                                                                     | First installation after setup                | Routine upgrade                                        |
|------------|-------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------|--------------------------------------------------------|
| APT        | Generate Packages and signed InRelease with aptly or reprepro. Scope the key with Signed-By and enable by-hash                            | `sudo apt update && sudo apt install rbc-map` | `sudo apt update && sudo apt upgrade`                  |
| DNF/YUM    | Sign RPMs before checksums, generate metadata with createrepo_c and sign repomd.xml. Enable package and metadata checks on tested clients | `sudo dnf install rbc-map`                    | `sudo dnf upgrade rbc-map` or supported YUM equivalent |
| pacman     | Sign packages and database with repo-add and GPG. Require trusted signatures in the repository section                                    | `sudo pacman -Syu rbc-map`                    | `sudo pacman -Syu`                                     |

**Release and recovery**

1. Add isolated Linux signing before final checksums and ZIP assembly. Preserve the
   [publisher](../.github/workflows/publish_release.yaml) draft checks. After successful publication, run a
   separate deployment job with read-only release access and a manual retry input for the published tag. A
   deployment failure leaves GitHub Releases available.
2. Verify the release identity and signed hashes. Extract native packages, excluding debug packages. Build
   signed indexes from the retained package set plus the new packages in a trusted job without SFTP credentials.
   Preserve a versioned deployment bundle with checksums for retry. Never rebuild application binaries during a
   deployment retry.
3. Serialize deployments per repository. Reject stale releases and conflicting bytes at an existing version.
   Upload immutable packages and versioned metadata first. Verify remote bytes by reading them back. Promote
   signed indexes last. For paired metadata and detached signatures, switch a complete staged directory via a
   tested atomic pointer or server-managed promotion. Keep old referenced files available for cached clients.
4. Test the public HTTPS endpoints with clean package-manager caches. Record status separately for each
   repository and alert on failure. Retry only failed targets, skipping identical verified files. If promotion
   fails, restore the prior signed snapshot where safe. Machines already upgraded need a higher-version
   corrective package. Rehearse interrupted uploads, concurrent runs, expired keys and rollback before launch.

**Application behavior.** For repository-managed installs, use the native package manager’s candidate and origin
for notifications instead of the GitHub latest version. Check cached state without elevation and indicate stale
or unavailable metadata. Never announce a release still waiting for deployment. Offer the system updater or
copyable commands. The app’s Never setting controls only in-app checks. System updates follow OS policy even
while the map is closed. Do not run the map as root, collect passwords, overwrite package-owned files or perform
partial Arch upgrades. For standalone downloads, offer repository enrollment instructions or the verified
matching package for manual installation.

### macOS without a paid account

Select the matching arm64 or x86_64 DMG based on the installed bundle, accounting for Rosetta. Verify the ZIP
and DMG, reveal the DMG in Finder and show instructions to quit the map, open the image, replace the app in its
existing location and reopen it. Leave the old app untouched until the user proceeds. Record completion only
after the expected build launches. Keep the previous DMG when available.

The existing workflow creates unsigned DMGs. A verified project download does not establish Apple Developer ID
trust. Preserve quarantine and Gatekeeper protections. If macOS refuses the bundle, explain the limitation and
leave the user on the current build. Do not automate security overrides.

**Optional later phase.** Once membership is affordable, sign the app, helper and nested Qt components with
Developer ID, notarize and staple the distribution, then validate on clean Intel and Apple Silicon Macs.
Evaluate [Sparkle 2](https://sparkle-project.org/documentation/) for signed appcast updates and replacement.
Prove it works with the frozen Qt bundle before adoption. Keep one scheduler and one prompt. Plan a manual
transition to the first trusted bundle if needed. No other platform depends on this phase.

### Android sideloading

The [Android project](../experiments/android/README.md) is a compatibility probe. Keep its debug identity
distinct. Before public distribution, choose a permanent production application ID, back up the release signing
key offline and assign increasing version codes in CI. Test on a real 16 KB page environment and verify the
bundled native libraries. Publish a signed release APK for each supported ABI or a tested universal APK. Never
distribute a debug probe as an upgrade.

1. On cold start or manual check, match package ID, SDK, ABI and a higher versionCode. Display versionName to
   users. Verify downloaded bytes, package metadata and signing identity against the installed release using
   Android APIs. Reject a mismatch without suggesting that the user remove the app.
2. Start with a browser handoff to the exact release APK if the native bridge is unfinished. Clearly label that
   path as a manual download where the browser handles installation. For integrated updates, stage in private
   storage and use a narrow Java bridge to Android's
   [PackageInstaller](https://developer.android.com/reference/android/content/pm/PackageInstaller.Session). No
   shared storage permission is needed.
3. For integrated installation, declare REQUEST_INSTALL_PACKAGES and check
   [canRequestPackageInstalls][apk]
   on applicable Android versions. Only after the user taps Install, offer the app-specific unknown-source
   settings screen if needed. Recheck on return. Respect denial and device policy. Permission granted to the
   browser does not carry over to RBC-Map.
4. Persist the expected version and session ID before commit. Handle pending user action in the foreground,
   cancellation, low space, failure and process death. Let Android present confirmation. Never assume silent
   installation or automatic relaunch. On next open compare the installed versionCode, run health checks and
   remove completed or abandoned staging files.
5. Preserve Android private data and Keystore entries. A normal APK downgrade is unavailable. Recover with a
   higher versionCode corrective build. Review
   [developer verification requirements](https://developer.android.com/developer-verification) for intended
   regions before public distribution.

## Failure handling and recovery

Persist a small, atomically written transaction journal with a random transaction ID, target, versions, expected
hashes and current phase. Use an OS-level installation lock. Treat local state as untrusted and derive paths
from known roots. Never record secrets. Keep bounded diagnostic logs with explicit errors and recovery actions.

| Last durable phase           | On interruption or next launch                                                                                                |
|------------------------------|-------------------------------------------------------------------------------------------------------------------------------|
| Checking or downloading      | Keep the installed app running. Discard incomplete files and retry later                                                      |
| Verified and staged          | Revalidate against the current catalog and wait for consent                                                                   |
| Waiting for exit             | Cancel safely if the user refuses, another instance remains or workers cannot stop                                            |
| Installing                   | Inspect the actual installation or OS transaction before retrying. Recover a missing Windows tree from its known-good sibling |
| Awaiting health confirmation | Launch once with a transaction token where supported. Otherwise reconcile on next normal launch                               |
| Healthy                      | Commit version, clear skip state and clean obsolete staging files                                                             |
| Failed                       | Stop automatic retries for this target, show recovery options and retain diagnostics                                          |

**Data safety.** Flush settings, end database writes and close WebEngine cleanly. Never forcibly terminate the
map. Inventory databases, browser profiles, user CSS, credentials and legacy paths before implementing
replacement. For schema changes use SQLite's backup API with an integrity check and private permissions. Avoid
raw copies of live WAL databases. Never export keyring secrets. Keep backups separate from replaceable files.
Require sufficient disk space for download, extraction, backup and recovery.

Prefer backward-compatible migrations. Test upgrades from every supported data format, including skipped
releases. If an old build cannot read the new schema, disable binary rollback. Offer a forward fix or an
explicit, informed restore with a warning about newer data. Never silently restore an older database. Treat
unknown compatibility as unsafe.

**Rollback guard.** Before any startup migration or write, check the database schema version and minimum
compatible reader. The desktop module already performs work at import time, so put this guard before those side
effects. Record migration progress per profile. After an interrupted migration, inspect each affected database
read-only before offering rollback. For releases predating the guard, permit a return only if the old reader has
been tested against the actual schema and no incompatible migration has begun. On a shared Linux installation,
require backward-compatible schema changes for package rollback because other users may have already migrated
their data.

**Health signal.** Use the existing frozen self-checks with isolated test data during packaging. At runtime
require the expected build, readable resources, successful database initialization and a responsive main window.
Network access, game login and remote map refresh are not health requirements. A timeout alone must not trigger
destructive recovery. Cap recovery attempts at one and suppress update loops.

## Delivery and acceptance

| Order    | Work package                                          | Ready when                                                                                                                                                                      |
|----------|-------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1        | Release contract and test fixtures                    | Six current ZIP layouts validate. Signed metadata survives draft retry. Tampering, replay and wrong targets fail closed                                                         |
| 2        | Desktop preferences, checker and manual release links | Startup remains responsive offline. Scheduling, manual overrides and shutdown pass. Source checkouts stay untouched                                                             |
| 3        | Verified downloads and desktop applet                 | Independent helper runs with a broken main executable. Mac Finder handoff works without paid Apple services. Linux recognizes all three package families                        |
| 4        | Windows automated replacement                         | Signed upgrade, cancellation, self-update, interrupted swap, repair and safe rollback pass on a standard user account                                                           |
| 5        | Linux repository deployment                           | All three repositories pass clean installation and upgrade tests. Interrupted SFTP deployment retries without rebuilding. Invalid signatures and stale deployments are rejected |
| 6        | Android production integration                        | Two consecutive release-signed builds upgrade on-device, retain data and handle denied permission, cancellation and process death                                               |
| Optional | Signed Mac automation                                 | Budget approved, signed and notarized builds pass clean-machine installation and recovery tests                                                                                 |

Run stages 4–6 independently once shared components are ready. Ship manual handoff for targets still awaiting an
installer. Enable each automated path only after its own tests pass.

**Release rehearsal.** Test fresh installation, first manual upgrade, N−1 to N, skipped versions, repair and a
deliberately broken N+1. Include both desktop credential profiles, existing sessions and custom preferences.
Exercise corrupt archives, an invalid signature, a withdrawn version, rate limits, disk exhaustion, concurrent
app instances and power loss at every durable phase. Confirm exactly one prompt, no duplicate downloads, no lost
user data, no unexpected privilege prompt and no update loop. Record OS, architecture, package, old and new
versions and outcome in the release checklist.

**Decisions before implementation.** Confirm the production Android ID and key custodian before the first public
APK. Assign catalog signing and backup ownership before enabling automated downloads. Decide the oldest
supported upgrade source from migration tests. Keep preview channels, a full bootstrap installer, delta patches
and paid Mac automation outside the initial milestone.

[apk]: https://developer.android.com/reference/android/content/pm/PackageManager#canRequestPackageInstalls()
