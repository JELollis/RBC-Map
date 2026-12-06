# RBC-Map release packaging

Release builds use Python 3.13 and are produced by the controlled GitHub Actions
workflow from the immutable `github.sha` associated with the selected workflow
run ref. Local builds are for recipe validation only.

- Windows: Nuitka onedir, followed by NSIS. The installer installs application
  files under `%LOCALAPPDATA%\Programs\RBC-Map` and preserves user data under
  `%LOCALAPPDATA%\RBC-Map` when uninstalled.
- Linux and macOS: PyInstaller onedir using `rbc-map.spec` unless a platform
  workflow documents a more suitable native freezer.
- Every frozen build must include the `keyring` distribution metadata and its
  platform backends. A smoke test must verify that the frozen app does not use
  `fail.Keyring`.
- Packages must contain `images/`, `css/`, and `docs/help/` beside the executable.
- Do not include `sessions/`, databases, logs, or other machine-specific data.

## Windows release signing

The Windows release is built and signed in four jobs, so that code from the
build never runs where the signing identity is available:

- `windows-build` installs the build dependencies, runs Nuitka and the frozen
  app's self-checks. It has no `id-token` permission.
- `windows-sign-app` (environment `windows-release`) downloads only
  `RBC Community Map.exe`, signs it and verifies the signature.
- `windows-installer` puts the signed executable back into the bundle, checks
  its signature and runs NSIS. It has no `id-token` permission.
- `windows` (environment `windows-release`) downloads only the installer,
  signs it, verifies the signature, then generates the installer's SHA-256
  checksum and uploads the release artifact.

Both signatures must be valid and timestamped before the artifact is uploaded.
If the `windows-release` environment requires reviewers, a release run asks
for approval twice, once for each signing job.
Every intermediate artifact (the unsigned build outputs, the signed executable
and the unsigned installer) is kept for 30 days,
the longest an environment approval can wait, so an approval given late still
finds its input. If a run outlives them anyway, start a new Release build run;
re-running only the signing job cannot bring back an expired artifact.
Each intermediate upload overwrites an artifact of the same name, so a failed
job can be re-run in the same run even if an earlier attempt uploaded part of
its output.

1. In the Azure Artifact Signing account, create a **Public Trust** certificate
   profile linked to the approved individual identity.
2. Create a Microsoft Entra app registration and service principal for GitHub
   Actions. Grant the service principal the **Artifact Signing Certificate
   Profile Signer** role on the certificate profile.
3. Create the `windows-release` GitHub Actions environment. Restrict deployment
   to trusted release tags (`v*`) and any trusted branch you use for manual
   release builds. Protect those refs against unauthorized changes.
4. Add an Entra federated credential with issuer
   `https://token.actions.githubusercontent.com`, audience
   `api://AzureADTokenExchange`, and subject
   `repo:JELollis/RBC-Map:environment:windows-release`.
5. Set the environment secrets `AZURE_CLIENT_ID` (application client ID),
   `AZURE_TENANT_ID`, and `AZURE_SUBSCRIPTION_ID`. Set the environment
   variables `AZURE_SIGNING_ENDPOINT` (the account's regional signing URL),
   `AZURE_SIGNING_ACCOUNT`, and `AZURE_SIGNING_PROFILE`.
6. After the workflow is on a permitted ref, dispatch **Release builds** and
   check that **Verify application signature** and **Verify installer
   signature** pass in the two signing jobs.

See [Microsoft's GitHub Actions OIDC setup](https://github.com/Azure/artifact-signing-action/blob/main/docs/OIDC.md).
