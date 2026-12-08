# Changelog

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
