# Changelog

## 4.7.0-alpha.1 - 2026-12-16

### Added

- Added an optional SimpleFIN-compatible API and one-time setup-token flow. Until Sure Sync is approved as a native Sure provider, connect it through Sure's built-in **Bank Sync → SimpleFIN** provider. Per-account `delivery_mode` selects served accounts; the info endpoint advertises v2 and the accounts endpoint accepts v1 and v2 requests.
- Added bank balance tracking from statements, optional opening balances, and estimated balance roll-forward from later transactions.
- Added persisted transaction and sync history for both Push and SimpleFIN delivery modes.
- Added a dedicated dashboard transactions page with paginated transaction results.
- Added `-v` and `--version` options to display the installed CLI version.

### Changed

- Redesigned dashboard navigation and account, transaction, and login layouts.
- Updated database migrations and transaction processing to support delivery modes, balances, and persisted sync history.

### Fixed

- Hardened transaction duplicate handling with transaction id and fingerprints and refreshed transaction statuses in the dashboard.
- Fetch all pages when retrieving Sure accounts and transactions so records beyond the first page are included.

### SimpleFIN setup

Set the account's `delivery_mode` to `simplefin`. Run the SimpleFIN server and generate a one-time token using the URL that Sure can reach. Choose the example for your setup:

The commands below use `suresync`. Use `sure-sync` instead if that is the command name provided by your installation; standalone release archives include both executable names.

**Sure running locally on the same machine:**

```bash
suresync simplefin serve --public-base-url http://127.0.0.1:9001
suresync simplefin token --public-base-url http://127.0.0.1:9001
```

**Sure running in Docker on the same host:**

```bash
suresync simplefin serve --host 0.0.0.0 --port 9001 --public-base-url http://host.docker.internal:9001
suresync simplefin token --public-base-url http://host.docker.internal:9001
```

**Sure running remotely:**

```bash
suresync simplefin serve --public-base-url https://finance.example.com
suresync simplefin token --public-base-url https://finance.example.com
```

The `serve` command stays running; run `token` once and enter its output in Sure under **Bank Sync → SimpleFIN**. Run `suresync worker watch` separately if you also need to import statement files. For remote deployments, route `/simplefin` through a TLS-enabled reverse proxy. The Docker example binds to all interfaces, so restrict access with your firewall.

## 4.6.0 - 2026-12-11

### Added

- Added dashboard CSV imports with reusable, account-linked templates, configurable column mapping, optional account identifiers, and per-account filename patterns for unattended folder imports.
- Added CSV validation for headers and rows, with detailed errors before import.

## 4.5.0 - 2026-12-11

### Added

- Added support for importing QFX files through the existing OFX processing pipeline.

## 4.4.0 - 2026-12-09

### Added

- Added dashboard drag-and-drop uploads for supported transaction files, with file browsing and clear upload status feedback.

### Changed

- Refreshed the dashboard with a cleaner, professional layout, restrained colors, simpler controls, and responsive desktop/mobile styling.

## 4.3.0 - 2026-12-08

### Added

- Added optional dashboard sign-in with `WEB_USERNAME` and `WEB_PASSWORD`.
- Require dashboard credentials when binding the web service to a public interface.

### Changed

- Show Sure account names and currencies in both the dashboard and accounts list.
- Improve config writes on mounted filesystems and Docker ownership for non-root users.

### Security

- Protect dashboard pages and API routes with authentication when credentials are configured.

## 4.2.0 - 2026-12-08

### Added

- Added a live account overview for `worker watch` and transaction previews for dry-run processing.
- Added the `suresync` CLI alias and aligned per-file transaction output.
- Added Docker support for configurable `PUID` and `PGID`.

### Changed

- Removed unused dashboard credential environment variables.

### Security

- Redacted API keys and other secrets from logs and error output.
- Restricted configuration and database file permissions.
- Sanitised bank and account names used in archive paths.

## 4.1.0 - 2026-12-07

### Added

- Added a native `sure-sync` CLI for setup, configuration validation, account listing, worker processing, and the optional web dashboard.
- Added standalone executable builds and automatic GitHub Release publishing for version-tagged releases.
- Set the native CLI API URL default to `http://localhost:3000/api/v1/`; Docker deployments retain the `host.docker.internal` example.
- Added interactive setup that preserves existing configuration and environment files.

## 4.0.0 - 2026-12-07

### Breaking changes

- Account mappings are now stored in `config.yml`; the SQLite `account` table is removed.
- Account mapping references use `bank_id:account_id`. A null `bank_id` uses `:account_id`.
- The account API now identifies mappings by this source-account reference instead of the old numeric database ID.

### Migration

- On startup, existing v3 databases migrate account mappings into `config.yml` and convert account-history references.
- Back up both `config.yml` and the `data/` directory before upgrading. Downgrading requires restoring the pre-v4 backup.
- An existing `config.yml` mapping takes precedence for the same source-account reference.
- If legacy rows contain conflicting mappings for the same source account, startup stops without dropping the old account table. Set the intended mapping in `config.yml`, then restart.
- History rows whose former account record is missing are retained with a `legacy-account-id:<id>` reference.

### Added

- The optional web dashboard edits the same `config.yml` used by the worker; initial mapping setup does not require the UI.
- Docker images are tagged with the semantic version on version-tag builds.
- Transaction details are omitted from worker logs by default; `LOG_TRANSACTION_DETAILS=true` opts in, while account IDs remain masked.

## 3.2.1 - 2026-07-23

### Fixed

- Improved deduplication and processing responsibility handling.
- Separated OFX file processing from application bootstrap logic.
- Fixed duplicate and repeated mapping behavior.

## 3.2.0 - 2026-07-23

### Changed

- Updated the dashboard styling and upload filtering.
- Added Sure account names to the accounts list.
- Made transaction filters clickable.

## 3.1.0 - 2026-07-22

### Fixed

- Prevented recent transactions from behaving as new rows after refresh.

## 3.0.1 - 2026-07-22

### Fixed

- Corrected Docker Compose volume syntax.

## 3.0.0 - 2026-05-28

### Changed

- Published multi-stage Docker builds and additional Docker tags.
- Improved account-sync database handling and hidden-file checks.
- Corrected Docker environment and volume configuration.

## 2.3.0 - 2026-05-28

### Added

- Added transaction upload statistics, filtering, logging, and animated refresh behavior.
- Added account sync status and account names to transaction records.
- Added account and transaction retrieval endpoints.

## 2.2.0 - 2026-05-28

### Added

- Added account summaries and dynamic latest transaction dates to the dashboard.
- Added the initial account list view.

## 2.1.1 - 2026-05-27

### Fixed

- Fixed dashboard polling behavior.

## 2.1.0 - 2026-05-27

### Changed

- Updated documentation and dashboard polling behavior.

## 2.0.0 - 2026-05-26

### Added

- Added account mapping and account-list management through the web dashboard.
- Added account create, edit, and delete operations.
- Added Sure account filtering while creating mappings.
- Moved account mappings from the legacy account-mapping file toward database-backed mappings.

## 1.1.1 - 2026-05-25

### Fixed

- Corrected Docker Compose environment mapping.
- Improved initial frontend account rendering.

## 1.1.0 - 2026-05-22

### Added

- Added a shared statistics data layer and polling API.
- Added initial account summaries to dashboard statistics.
- Added SQLite-backed data storage.

### Changed

- Split worker and web responsibilities and added Docker volume sharing.

## 1.0.0 - 2026-01-02

### Added

- Added Docker support and GitHub Container Registry publishing.
- Added OFX parsing and Sure API account mapping.
- Added transaction creation, deduplication, and archive handling.
- Added account-mapping configuration and currency support.
