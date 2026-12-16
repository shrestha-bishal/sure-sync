<p align="center">
<img width="700" height="200" alt="icon-white-wide" src="https://github.com/user-attachments/assets/297a4cfa-4d42-4d5b-a9c3-1c58d70bce7c" />
</p>

**Privacy-first, self-hosted transaction ingestion pipeline for [Sure Finance](https://sure.am), supporting OFX, QFX, and CSV imports, SimpleFIN-compatible Bank Sync, and Docker or native CLI support.**

`Sure Sync` is a local automation service that simplifies importing bank transactions into the `Sure` finance platform. It is ideal for users whose banks do not provide public APIs, **offering a secure, file-driven workflow for financial data while keeping all sensitive credentials, configuration, and data local**.

The current release includes a web dashboard for live status, processing statistics, account mapping management, and searchable, paginated transaction history with delivery statuses and transaction details.

<img width="800" height="449" alt="Recording2026-05-28152242-ezgif com-video-to-gif-converter" src="https://github.com/user-attachments/assets/57073eec-2250-4389-b0a3-c9840887f596" />

## Key Workflow:
- Consume OFX, QFX, and CSV files – Imports local bank statements for processing.
- Account mapping – Maps bank accounts to Sure accounts in `config.yml`; the optional dashboard can edit the same file.
- Deduplication – Checks for and skips transactions that have already been processed to prevent duplicates.
- Transaction creation – Creates new transactions in ~~Maybe~~ Sure automatically.
- Archiving – Moves processed OFX files to a local archive folder for record-keeping in a `bank/account/year/month` hierarchy with a `transaction date-range` filename. Bank and account names are sanitised before use as directory names.
- Localised control – Users maintain full control of credentials, configuration, and data without storing secrets in the repository.

## Features
- Localised, file-based workflow (no need for bank APIs)  
- Docker or standalone native CLI deployment
- Automatic deduplication of transactions  
- Account mappings stored in a local `config.yml`, editable manually or through the optional dashboard
- Account balances from bank statements, with estimated balances from an opening balance and later transactions
- Optional SimpleFIN-compatible API for accounts configured with `delivery_mode: simplefin`
- Web dashboard with live status, account mapping management, and searchable, paginated transaction history with delivery statuses and transaction details
- Persistent state storage in a host-mounted data directory
- Secure local credentials via `.env`

## Components
`Sure Sync` is designed with a modular architecture where the ingestion worker and web dashboard can run independently.
- **worker** – Handles OFX, QFX, and CSV ingestion, parsing, deduplication, and syncing to Sure.
> View the latest Docker image: [ghcr.io/shrestha-bishal/sure-sync-worker:latest](https://ghcr.io/shrestha-bishal/sure-sync-worker:latest)

- **web (optional)** – Provides monitoring, logs, and account mapping UI.
> View the latest Docker image: [ghcr.io/shrestha-bishal/sure-sync-web:latest](https://ghcr.io/shrestha-bishal/sure-sync-web:latest)

## Deployment Modes
### Native CLI
The native CLI runs the worker and optional dashboard without Docker. You can install it from a source checkout with `pipx`:

```bash
pipx install .
sure-sync config init
sure-sync config validate
sure-sync accounts list
sure-sync worker watch
```

The installed `suresync` command is an alias for `sure-sync`. Check the installed version with `sure-sync --version` or `sure-sync -v`. Versioned releases also include standalone executables for macOS, Linux, and Windows under both names. Download the archive matching your operating system and CPU architecture from [GitHub Releases](https://github.com/shrestha-bishal/sure-sync/releases), then extract it. On macOS or Linux, run `./sure-sync` or `./suresync`; on Windows, run `sure-sync.exe` or `suresync.exe`. These binaries are not installed on your shell's `PATH`.

The macOS executable is not signed or notarised, so Gatekeeper may block its first launch. Only proceed if you downloaded it from the official releases and verified its SHA-256 checksum. After trying to run it, use **System Settings → Privacy & Security → Open Anyway** to allow it, then run it again in Terminal. For example:

```bash
shasum -a 256 -c sure-sync-v4.7.0-alpha.1-macos-arm64.tar.gz.sha256
mkdir sure-sync-v4.7.0-alpha.1-macos-arm64
tar -xzf sure-sync-v4.7.0-alpha.1-macos-arm64.tar.gz -C sure-sync-v4.7.0-alpha.1-macos-arm64
cd sure-sync-v4.7.0-alpha.1-macos-arm64
./sure-sync --help
./sure-sync config init
```

Replace `macos-arm64` with `macos-x86_64` if that matches your Mac, and replace `v4.7.0-alpha.1` with the release tag. Download the archive and its `.sha256` file into the same folder before verifying.

`sure-sync config init` creates a shared configuration, environment, data, and OFX watch location. It shows the paths and asks for confirmation before creating missing files and folders; existing `config.yml` and `.env` files at those paths are preserved. The CLI, worker, and web dashboard use those same files. The native CLI defaults to `http://localhost:3000/api/v1/` when Sure is running on the same machine; change it during setup if your Sure API uses HTTPS or is hosted elsewhere. The Docker `.env` example uses `host.docker.internal` for container-to-host access.
On POSIX systems, `config init` restricts `.env`, `config.yml`, and an existing `sure-sync.db` to mode `0600`; database initialization applies that mode to newly created databases too. The Docker entrypoint applies it to mounted `.env`, `config.yml`, and `sure-sync.db`. Windows access is controlled by ACLs; POSIX mode bits alone do not provide equivalent protection.

Run `sure-sync worker process` to process pending files and exit, or `sure-sync worker watch` to keep watching. Start the optional dashboard separately with `sure-sync web`.
CSV files can be uploaded through the dashboard's mapping workflow, which saves or updates a template in `csv_templates` and links it to the selected account's `csv_import` settings. Each template requires a three-letter `currency` setting at the template level; it applies to every imported row and is not mapped from a CSV column. The wizard validates the configured columns and every row before saving, highlights invalid rows, and blocks continuing until errors are resolved. Each account requires a unique filename pattern for unattended imports from `CONSUME_PATH`; matching is case-insensitive. If an account identifier column is mapped, each value must match that account's configured `account_id`.
Use `sure-sync worker process --dry-run` to parse pending OFX, QFX, or CSV files, validate account mappings, and check for duplicates without creating transactions, moving files, or changing local state. This performs read-only requests to Sure and prints a transaction preview; files remain in the consume folder. The preview includes names and amounts, so use it only in a trusted terminal.
Add `--transactions` to either worker command to print an aligned per-file table of transaction date, amount, type, name, and result. In normal processing, transaction details are hidden by default; enabling this option includes sensitive names and amounts in console output.
For an interactive account overview while watching, use `sure-sync worker watch --accounts`. Combine it with `--transactions` to keep the account panel visible while transaction tables and worker activity update below it. When output is redirected or non-interactive, the account overview is printed once as a regular table.

```bash
sure-sync worker process --transactions
sure-sync worker process --dry-run
sure-sync worker watch --transactions
sure-sync worker watch --accounts --transactions
```

The default configuration and data locations are per-user. Installing the executable system-wide does not make data shared between operating-system users. Run the CLI, worker, and dashboard under the same user or service account, or pass the same `--home` path to each.

To share the native setup with Docker Compose, place the Compose file in the configured home directory beside `.env` and run Compose there. The Compose services mount the configured `CONFIG_PATH` and `DATA_PATH`, and use container paths internally.

Global path overrides apply to every command and must appear before the subcommand:

```bash
sure-sync --home /path/to/sure-sync accounts list
sure-sync --config /path/to/config.yml --env /path/to/.env --data /path/to/data worker watch
```

Use `sure-sync --help` or `<command> --help` for command options. Shell environment variables override matching `.env` values. API keys should be supplied through `.env` or the setup prompt, not command-line arguments.

Version-tagged releases publish native executables for supported platforms alongside the Docker images.
Tags containing `-alpha`, `-beta`, or `-rc` are published as GitHub prereleases. For example, push `v4.7.0-alpha.1` to publish the first alpha build for testing; use `v4.7.0-alpha.2` for the next candidate.

### **Standalone Mode (worker)**: 
Runs only the ingestion worker without the UI.
- Headless execution
- Ideal for servers or background processing
- No dashboard required

```bash
docker pull ghcr.io/shrestha-bishal/sure-sync-worker:latest
```

### Full Stack Mode (worker + web): 
Runs both worker and web dashboard via Docker Compose.
- Worker + UI together
- Includes easy file and transaction monitoring
- Includes account mapping interface

```bash
docker pull ghcr.io/shrestha-bishal/sure-sync
```
or 

```bash
docker pull ghcr.io/shrestha-bishal/sure-sync-worker:latest
docker pull ghcr.io/shrestha-bishal/sure-sync-web:latest
```

## Prerequisites
- Sure account with API access
- Exported OFX or QFX files from your bank
- Docker and Docker Compose for the Compose deployment
- Python 3.10+ and `pipx` for installing from a source checkout; published standalone binaries include Python

---
## Quick Start
- Create the directory 
```bash
mkdir ~/.docker-apps/sure-sync
cd ~/.docker-apps/sure-sync
```

- Download configuration files from the latest release:
> Download the `docker-compose.yml`
```bash
wget -O docker-compose.yml https://github.com/shrestha-bishal/sure-sync/releases/latest/download/docker-compose.yml
```
> Download the `example.env`
```bash
wget -O .env.example https://github.com/shrestha-bishal/sure-sync/releases/latest/download/example.env
```
> Download the account mapping template
```bash
wget -O config.example.yml https://github.com/shrestha-bishal/sure-sync/releases/latest/download/config.example.yml
cp config.example.yml config.yml
```

- Configure environment variables
```bash
mv example.env .env
```
or 
```bash
mv .env.example .env 
```
Edit `.env` to set your Sure API credentials and folder paths. The main `.env` variables are:
| Variable | Description | Example |
|---|---|---|
| `CONSUME_PATH` | Local folder to scan for OFX, QFX, and CSV files | `./consume/` |
| `DATA_PATH` | Host folder for persistent state and stats | `./data/` |
| `CONFIG_PATH` | Host path to the shared account-mapping file | `./config.yml` |
| `API_URL` | Sure API base URL | `http://host.docker.internal:3000/api/v1/` |
| `API_KEY` | Sure API key with read/write access | `your-api-key` |
| `WEB_BIND_ADDRESS` | Host IP to bind the dashboard to; `127.0.0.1` allows local access only | `127.0.0.1` |
| `WEB_USERNAME` | Optional dashboard sign-in username; requires `WEB_PASSWORD` | `admin` |
| `WEB_PASSWORD` | Optional dashboard sign-in password; requires `WEB_USERNAME` | `change-me` |
| `LOG_TRANSACTION_DETAILS` | Include transaction date, amount, merchant, and nature in worker logs; account IDs remain masked | `false` |
| `PUID` | Numeric host user ID used by Docker containers | `1000` |
| `PGID` | Numeric host group ID used by Docker containers | `1000` |

By default, transaction details are omitted from logs. Set `LOG_TRANSACTION_DETAILS=true` in `.env` only when needed for troubleshooting. Source and Sure account IDs are always masked; only the last four characters are shown when available.
API keys are redacted automatically from worker, CLI, web, HTTP, and traceback-style error text. This does not replace restricting file permissions or keeping `.env` private.

> To generate an API key in ~~Maybe~~ Sure, navigate to **Accounts > Settings > API Key**, select **Create New Key**, choose **Read / Write** permissions, and save the generated API key and copy the API base URL up to `/api/v1/`.

Edit `config.yml` to add account mappings before starting the worker. Get the Sure account ID from Sure's API (for example, with Postman) and set it as `sure_account_id`. An opening balance is optional; omit `opening_balance` or set it to `none` if you do not have one:

```yaml
accounts:
  - sure_account_id: "your-sure-account-id"
    bank_name: "Your bank"
    account_id: "your-bank-account-id"
    account_name: "Your account name"
    bank_id: null
    notes: null
    opening_balance: "none"
```

`bank_id` may be `null`; Sure Sync then identifies the source account as `:account_id`. Keep `config.yml` private and do not commit it. The web dashboard is optional and edits this same mounted file.

The web dashboard remains available when Sure is offline or not configured. In that case it displays configured Sure IDs and allows manual ID entry; the worker still needs Sure API access to create transactions.

### Account balances

Sure Sync stores bank balances locally in its database in both `push` and `simplefin` delivery modes; it never writes a changing balance back to `config.yml` or sends balances to Sure. OFX/QFX imports use the statement's ledger balance. CSV templates may optionally map a `columns.balance` column; when present, the balance associated with the newest transaction date is used, regardless of row order. Older statement balances do not replace newer saved balances.

An opening balance is optional for every account. Choose `none`, or omit the key, when no starting balance is available. To estimate balances from later transactions, provide the account's actual closing balance and its date:

```yaml
accounts:
  - sure_account_id: "your-sure-account-id"
    bank_name: "Your bank"
    account_id: "your-bank-account-id"
    account_name: "Checking"
    bank_id: "your-bank-id"
    opening_balance:
      amount: "1000.00"
      date: "2026-11-30" # Closing balance through the end of this date
```

The opening-balance date represents a completed day's closing balance. Dashboard and CSV wizard saves require a date before today; config files with a today or future date still load, but `sure-sync config validate` warns about them. Sure Sync uses the saved bank balance when no later posted transactions exist. If there are later non-pending transactions, it adds them to the snapshot and labels the result `estimated` without changing the saved snapshot. If there is no bank snapshot, it estimates from an opening balance and later non-pending transactions, regardless of whether transactions were pushed or served through SimpleFIN. Transactions dated on the opening-balance date are excluded because that amount is the closing balance for that day. Pending transactions are excluded. Push-only accounts can use `none` without affecting imports. When switching an account to SimpleFIN, the dashboard prompts for an opening balance only if there is no bank-reported balance. A SimpleFIN account with `none` and no balance from imported files has an unknown balance, is not served, and is reported in `errlist`.

The CLI account list and dashboard show the amount, date, and source (`bank`, `estimated`, or `unknown`). The dashboard explains when a SimpleFIN account is not being served because no balance is available.

### SimpleFIN API (optional)

Set `delivery_mode: simplefin` on an account mapping to make its imported transactions available through Sure Sync's SimpleFIN-compatible API instead of pushing them to Sure. Existing mappings default to `push`. For example:

```yaml
accounts:
  - bank_name: "Your bank"
    account_id: "your-bank-account-id"
    account_name: "Checking"
    bank_id: "your-bank-id"
    delivery_mode: simplefin
    opening_balance:
      amount: "1000.00"
      date: "2026-11-30"
```

Run the API with the same home/configuration and data directory used by the worker:

```bash
sure-sync simplefin serve --public-base-url https://finance.example.com
```

The server binds to `127.0.0.1:9001` by default. For a remote SimpleFIN client, put it behind a TLS-enabled reverse proxy and route `/simplefin` to the server. Set `--public-base-url` to the externally reachable HTTPS origin (without a path). `SIMPLEFIN_BIND_ADDRESS`, `SIMPLEFIN_PORT`, and `SIMPLEFIN_PUBLIC_BASE_URL` can be used instead of the corresponding serve options.

Create a one-time setup token using that same public origin:

```bash
sure-sync simplefin token --public-base-url https://finance.example.com
```

For a Sure instance running in Docker on the same host, use the host's Docker-reachable address. Start the server and leave it running:

```bash
python -m sure_sync.cli simplefin serve --host 0.0.0.0 --port 9001 --public-base-url http://host.docker.internal:9001
```

In a separate terminal, generate the one-time token:

```bash
python -m sure_sync.cli simplefin token --public-base-url http://host.docker.internal:9001
```

Enter that token in Sure under **Bank Sync → SimpleFIN**. The server and token commands are separate; run `python -m sure_sync.cli worker watch` as well if Sure Sync needs to import statement files. Binding to `0.0.0.0` listens on all interfaces, so restrict access with your firewall. For access outside a trusted local Docker setup, use a TLS-enabled reverse proxy and a publicly reachable HTTPS `--public-base-url`.

Until Sure Sync is approved as a native provider in Sure, connect through Sure's built-in SimpleFIN provider: open **Bank Sync**, search for **SimpleFIN**, choose **Connect**, and enter the setup token printed by the command above. Treat the token as a secret and claim it only once.

The `/simplefin/info` endpoint advertises version 2. The `/simplefin/accounts` endpoint accepts `version=1` or `version=2`; both currently return the same account-set format. It only serves accounts configured with `delivery_mode: simplefin`. Accounts without a known balance are omitted from the response and included in `errlist`. The API currently reports account currency as `AUD`; make sure that matches your account before connecting. Automated endpoint tests pass, but verify connectivity with Sure and your reverse-proxy setup before relying on live sync.

### Upgrading from v3 to v4

Version 4 changes the account-mapping storage format and the database schema. Before upgrading, stop the services and back up both `config.yml` and the entire `data/` directory.

On startup, v4 migrates account mappings from the v3 SQLite `account` table into `config.yml`, then removes that table. Missing opening balances default to `none`; no config edits are needed for existing mappings. It also migrates account-history references to the `bank_id:account_id` format; a null bank ID becomes `:account_id`. The web UI and worker then use the same YAML configuration.

If `config.yml` already contains a mapping for a source account, that entry takes precedence. If the old database contains conflicting mappings for the same source account and no explicit mapping exists in `config.yml`, startup stops before removing the old account table. Add the intended mapping to `config.yml` and restart. Missing legacy account records are retained in history as `legacy-account-id:<id>`.

The v4 database schema is not compatible with v3. To roll back, stop the services and restore both backups before running v3.

### Upgrading to v4.7.0-alpha.1

Opening balances are optional. Missing, null, or empty `opening_balance` values are treated as undecided and produce a warning with `sure-sync config validate`; existing configs and v3 migrations continue without edits. Dashboard and CSV wizard saves require either a balance and date or the explicit “No opening balance” choice. The only blank exception is the prompt when switching Push to SimpleFIN without a bank-reported balance. Configs dated today or later still load, but `sure-sync config validate` warns; dashboard and wizard saves reject those dates. SimpleFIN accounts without a known balance are not served and are listed in `errlist`.

- Start the service
> Make sure the ~~Maybe~~ Sure is running before composing.
```bash
docker compose up -d
```
The service automatically processes OFX, QFX, and CSV files in the **consume/** folder. CSV files need a matching `csv_templates` entry in `config.yml`.

### Service behavior
- The worker service watches `CONSUME_PATH` for OFX, QFX, and CSV files.
- Each CSV template is associated with one configured account through `account.csv_import.template`. A unique `account.csv_import.filename_pattern` selects the template for unattended worker-folder imports. Patterns are unique case-insensitively; overlapping patterns may still be rejected if a file matches more than one. Every template requires a top-level three-letter `currency` value, applied to all its rows. If `columns.account` is configured, its values must match that account's configured `account_id`; the importer rejects mismatches rather than routing rows to other accounts.
- Processed files are moved to `processed/` and failures to `failed/`.
- Account mappings are loaded from `config.yml`; the web dashboard can edit the shared file, but is not required for setup.

### Web Dashboard (optional)
- Access the dashboard on the Docker host at `http://localhost:9000`.
- Drag and drop OFX, QFX, or CSV files anywhere on the dashboard to add them to the consume folder; CSV uploads open a mapping wizard. If the CSV has no account identifier, choose the configured Sure account that should receive all rows. Uploads are limited to 25 MB, and unsupported formats or upload errors are shown in the dashboard.
- The default `WEB_BIND_ADDRESS=127.0.0.1` restricts access to the Docker host. To allow remote access, set `WEB_BIND_ADDRESS=0.0.0.0` or a specific host IP in `.env`. Exposing it on other interfaces may make it reachable to your network; use an appropriate firewall or trusted network.
- Use **Accounts** to edit mappings in `config.yml` (optional)
- Dashboard also shows processing statistics and current app state

For network exposure, set both `WEB_USERNAME` and `WEB_PASSWORD` to enable the sign-in page for the dashboard and protected `/api` routes. If `WEB_BIND_ADDRESS=0.0.0.0` is used without both values, the web server refuses to start. Leave authentication unset only when binding to `127.0.0.1` or another trusted loopback interface.

<img width="1680" height="881" alt="image" src="https://github.com/user-attachments/assets/0a9b6ad1-4d56-4b05-96fe-a0663deb44e4" />
<img width="1920" height="959" alt="Sure-Sync-Web-05-28-2026_03_23_PM" src="https://github.com/user-attachments/assets/5bac5e64-591e-4a7f-92a1-5229a31a1219" />
<img width="1920" height="959" alt="image" src="https://github.com/user-attachments/assets/456ae7ba-5b36-4a21-9089-661a7b879de5" />
<img width="1920" height="959" alt="image" src="https://github.com/user-attachments/assets/277b877f-c54f-434b-8e33-3a92b81305ca" />
<img width="1920" height="959" alt="image" src="https://github.com/user-attachments/assets/5234203e-1414-4cc8-a1eb-97eac032f8c2" />
<img width="1920" height="959" alt="image" src="https://github.com/user-attachments/assets/ffd6db08-b433-493c-88e3-0099cad37f5c" />
<img width="1920" height="1080" alt="Sure-05-28-2026_03_29_PM" src="https://github.com/user-attachments/assets/8fa10b17-83c0-4700-a91f-898e82666b0b" />

The worker reloads mappings before processing each OFX or QFX file, so account mapping edits apply without restarting the stack.

### Logs
- Provides real-time visibility into system activity, including transaction processing, errors, and background job execution.
  
<img width="773" height="369" alt="image" src="https://github.com/user-attachments/assets/b9c31b96-5539-4c9c-98dc-edaf2a9fff22" />
<img width="614" height="48" alt="image" src="https://github.com/user-attachments/assets/80d7c0bb-4dc3-4bf3-91b6-d8578ac891ae" />

### Contributing
- Fork the repo, make changes, and submit a pull request.
- Report bugs or feature requests via GitHub issues.

## License
MIT License. See [LICENSE](./LICENSE) for details.

### Funding & Sponsorship
Sure Sync is an open-source tool developed and maintained to automate the import of bank transactions into the Sure finance platform. It simplifies financial data workflows and ensures reliable, localised syncing for users without public bank APIs.

If you or your organisation find this project valuable, please consider supporting its ongoing development. Your sponsorship helps sustain long-term maintenance, improve features, enhance documentation, and maintain compatibility with future Sure API updates while keeping the project free and open for the community.

As a token of appreciation, sponsors may have their logo and link featured in the project README and documentation. Priority support, early access to new features, or custom enhancements may also be offered where appropriate.

### Support Options
[![GitHub Sponsors](https://img.shields.io/badge/GitHub%20Sponsors-Become%20a%20Sponsor-blueviolet?logo=githubsponsors&style=flat-square)](https://github.com/sponsors/shrestha-bishal)  
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support%20Developer-yellow?logo=buymeacoffee&style=flat-square)](https://www.buymeacoffee.com/shresthabishal)  
[![Thanks.dev](https://img.shields.io/badge/Thanks.dev-Appreciate%20Open%20Source-29abe0?logo=github&style=flat-square)](https://thanks.dev/gh/shrestha-bishal)  

---

### Author
**Bishal Shrestha**  

[![GitHub](https://img.shields.io/badge/GitHub-Profile-black?logo=github)](https://github.com/shrestha-bishal)  
[![Repo](https://img.shields.io/badge/Repository-GitHub-black?logo=github)](https://github.com/shrestha-bishal/sure-sync)

© 2026 Bishal Shrestha, All rights reserved  
