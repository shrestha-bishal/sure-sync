const pollingInterval = 3000
let editingAccountRef = null;
let csvWizardFile = null;
let csvWizardTemplates = {};
let csvWizardAccounts = [];
let csvWizardPreview = null;
let csvWizardAccountRef = '';
let csvWizardStep = 1;
let csvWizardResolve = null;

async function updateStats() {
    try {
        const response = await fetch('/api/stats');
        
        if (!response.ok)
            throw new Error(`HTTP error! status: ${response.status}`);
        
        const stats = await response.json();
        document.getElementById('files-processed').innerText = stats.metrics.processed || 0
        document.getElementById('files-success').innerText = stats.metrics.success || 0
        document.getElementById('files-failed').innerText = stats.metrics.failed || 0
    } catch (error) {
    } finally {
        setTimeout(updateStats, pollingInterval);
    }
}

let lastFetchedDate = null;
const seenTransactions = new Set();

let total = 0;
let success = 0;
let failed = 0;
let duplicate = 0;
let activeUploadFilter = 'all';
const uploadFilterLabels = {
    all: 'All uploads',
    success: 'Successful uploads',
    failed: 'Failed uploads',
    duplicate: 'Duplicate uploads'
};

function applyUploadFilter() {
    const rows = document.querySelectorAll('#uploads-tbody tr[data-status]');

    rows.forEach(row => {
        row.hidden = activeUploadFilter !== 'all' && row.dataset.status !== activeUploadFilter;
    });

    const visibleRows = [...rows].some(row => !row.hidden);
    const emptyRow = document.getElementById('uploads-empty');
    const emptyLabel = document.getElementById('uploads-empty-label');
    const clearFilter = document.getElementById('uploads-clear-filter');

    emptyRow.hidden = visibleRows;
    emptyLabel.innerText = activeUploadFilter === 'all'
        ? 'No uploads yet'
        : `No ${activeUploadFilter} uploads found`;
    clearFilter.hidden = activeUploadFilter === 'all';
    document.getElementById('uploads-filter-label').innerText = uploadFilterLabels[activeUploadFilter];

    document.querySelectorAll('[data-upload-filter]').forEach(button => {
        const isActive = button.dataset.uploadFilter === activeUploadFilter;
        button.classList.toggle('is-active', isActive);
        button.setAttribute('aria-pressed', String(isActive));
    });
}

async function loadTransactions(shouldAnimate) {
    try {
        let url = '/api/transactions';

        if (lastFetchedDate) {
            url += `?start_date=${encodeURIComponent(lastFetchedDate)}`;
        }

        const response = await fetch(url);

        if (!response.ok)
            throw new Error(`HTTP error! status: ${response.status}`);

        const data = await response.json();

        if (!data.length) return;

        const tbody = document.getElementById('uploads-tbody');

        for (let i = 0; i < data.length; i++) {
            const tx = data[i];

            if (seenTransactions.has(tx.id)) continue;
            seenTransactions.add(tx.id);

            let statusClass = '';
            let iconStatus = 'failed';
            let icon = '';

            if (tx.is_successful && !tx.is_duplicate) {
                statusClass = 'success-row';
                icon = 'fa-circle-check';
                iconStatus = 'success';
                success++;
            } else if (tx.is_duplicate) {
                statusClass = 'duplicate-row';
                icon = 'fa-circle-xmark';
                iconStatus = 'duplicate';
                duplicate++;
            } else if (tx.is_failed) {
                statusClass = 'failed-row';
                icon = 'fa-circle-xmark';
                iconStatus = 'failed';
                failed++;
            }

            const row = document.createElement('tr');
            row.classList.add(statusClass);
            row.dataset.status = iconStatus;
            if (shouldAnimate) {
                row.classList.add('new-row');
            }

            const amount = new Intl.NumberFormat('en-AU', {
                style: 'currency',
                currency: 'AUD'
            }).format(tx.amount);

            row.innerHTML = `
                <td>${tx.date}</td>
                <td>${tx.description}</td>
                <td>${amount}</td>
                <td>${mapped_accounts.find(a => a.account_ref === tx.account_ref)?.name || 'Unknown'}</td>
                <td class="status ${iconStatus}" title="${tx.message || ''}">
                    <i class="fa-solid ${icon}"></i>
                </td>
            `;

            tbody.prepend(row);
            applyUploadFilter();

            total++;

            if (shouldAnimate) {
                await new Promise(r => setTimeout(r, 120));
            }
        }

        document.getElementById('uploads-total').innerText = total;
        document.getElementById('uploads-success').innerText = success;
        document.getElementById('uploads-failed').innerText = failed;
        document.getElementById('uploads-duplicate').innerText = duplicate;

        const newest = data.reduce((max, tx) => {
            return tx.created_at > max ? tx.created_at : max;
        }, lastFetchedDate || data[0].created_at);

        lastFetchedDate = newest;

    } catch (error) {
        console.error('Failed to load transactions', error);
    }
}

async function saveAccount() {
    const form = document.getElementById('accountForm');
    const formData = new FormData(form);

    const data = Object.fromEntries(formData.entries());

    const isEditing = editingAccountRef !== null;

    const response = await fetch(
        isEditing
            ? `/api/accounts/${encodeURIComponent(editingAccountRef)}`
            : '/api/accounts',
        {
            method: isEditing ? 'PUT' : 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(data)
        }
    );

    if (response.ok) {
        closeModal();
        location.reload();
    } else {
        alert(await responseErrorMessage(response, isEditing
            ? "Failed to update account."
            : "Failed to save account."));
    }
}

async function responseErrorMessage(response, fallback) {
    const body = await response.text();
    try {
        const error = JSON.parse(body);
        return error.detail || fallback;
    } catch (error) {
        if (!(error instanceof SyntaxError)) throw error;
        return body.trim().slice(0, 300) || fallback;
    }
}

document.addEventListener('DOMContentLoaded', () => {
    initializeDropUpload();
    initializeCsvImportWizard();

    if (document.getElementById('files-processed')) {
        updateStats();
    }

    document.querySelectorAll('[data-upload-filter]').forEach(button => {
        button.addEventListener('click', () => {
            const selectedFilter = button.dataset.uploadFilter;
            activeUploadFilter = selectedFilter === activeUploadFilter
                ? 'all'
                : selectedFilter;
            applyUploadFilter();
        });
    });

    const clearFilter = document.getElementById('uploads-clear-filter');
    if (clearFilter) {
        clearFilter.addEventListener('click', () => {
            activeUploadFilter = 'all';
            applyUploadFilter();
        });
    }

    if (document.getElementById('uploads-tbody')) {
        populateSureAccountNames();
        loadTransactions(false);
        setInterval(() => loadTransactions(true), pollingInterval);
    }

    if (document.querySelector('.sure-account-name')) {
        populateSureAccountNames();
    }

    if (document.querySelector('[data-account-ref]')) {
        loadAccountSync();
        setInterval(loadAccountSync, pollingInterval);
    }

    document.querySelectorAll('[data-edit-account]').forEach(button => {
        button.addEventListener('click', () => {
            editAccount(button.dataset.editAccount);
        });
    });

    document.querySelectorAll('[data-delete-account]').forEach(button => {
        button.addEventListener('click', () => {
            deleteAccount(button.dataset.deleteAccount);
        });
    });
});

function initializeDropUpload() {
    const overlay = document.getElementById('drop-overlay');
    const fileInput = document.getElementById('upload-file-input');
    const browseButton = document.getElementById('browse-upload-files');
    const cancelButton = document.getElementById('cancel-upload-drop');
    const openButton = document.getElementById('open-upload-files');

    if (!overlay || !fileInput || !browseButton || !cancelButton || !openButton) return;

    const hasFiles = event => (
        event.dataTransfer
        && Array.from(event.dataTransfer.types || []).includes('Files')
    );
    const setOverlayVisible = visible => {
        overlay.classList.toggle('is-visible', visible);
        overlay.setAttribute('aria-hidden', String(!visible));
        document.body.classList.toggle('drop-overlay-active', visible);
    };

    window.addEventListener('dragover', event => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = 'copy';
        setOverlayVisible(true);
    });

    window.addEventListener('dragleave', event => {
        if (
            hasFiles(event)
            && (event.clientX <= 0 || event.clientY <= 0
                || event.clientX >= window.innerWidth
                || event.clientY >= window.innerHeight)
        ) {
            setOverlayVisible(false);
        }
    });

    window.addEventListener('drop', event => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        setOverlayVisible(false);
        uploadDroppedFiles(Array.from(event.dataTransfer.files));
    });

    browseButton.addEventListener('click', () => fileInput.click());
    openButton.addEventListener('click', () => fileInput.click());
    cancelButton.addEventListener('click', () => setOverlayVisible(false));
    fileInput.addEventListener('change', () => {
        uploadDroppedFiles(Array.from(fileInput.files || []));
        fileInput.value = '';
    });

    window.addEventListener('keydown', event => {
        if (event.key === 'Escape') setOverlayVisible(false);
    });
}

async function uploadDroppedFiles(files) {
    const status = document.getElementById('upload-status');
    if (!files.length || !status) return;

    status.hidden = false;
    status.className = 'upload-status';
    status.textContent = `Uploading ${files.length} file${files.length === 1 ? '' : 's'}...`;

    const results = [];
    let hasErrors = false;

    for (const file of files) {
        try {
            if (file.name.toLowerCase().endsWith('.csv')) {
                const result = await openCsvImportWizard(file);
                if (result) {
                    results.push(
                        `${file.name}: uploaded using template ${result.csv_template}; ` +
                        'processing starts when the worker is running.'
                    );
                }
                continue;
            }

            const response = await fetch(
                `/api/uploads?filename=${encodeURIComponent(file.name)}`,
                {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/octet-stream'
                    },
                    body: file
                }
            );
            if (!response.ok) {
                throw new Error(await responseErrorMessage(
                    response,
                    'Upload failed.'
                ));
            }
            await response.json();
            results.push(`${file.name}: uploaded; processing starts when the worker is running.`);
        } catch (error) {
            hasErrors = true;
            results.push(`${file.name}: ${error.message || 'Upload failed.'}`);
        }
    }

    status.classList.add(hasErrors ? 'has-error' : 'has-success');
    status.textContent = results.join('\n');
}

function initializeCsvImportWizard() {
    const dialog = document.getElementById('csv-import-modal');
    const form = document.getElementById('csv-import-form');
    if (!dialog || !form) return;

    document.getElementById('csv-import-close').addEventListener(
        'click',
        () => finishCsvImportWizard(null)
    );
    document.getElementById('csv-refresh-preview').addEventListener(
        'click',
        refreshCsvPreview
    );
    document.getElementById('csv-template-existing').addEventListener(
        'change',
        event => loadCsvTemplate(event.target.value)
    );
    document.getElementById('csv-column-account').addEventListener(
        'change',
        refreshCsvPreview
    );
    document.getElementById('csv-template-account-options').addEventListener(
        'change',
        event => {
            if (event.target.name === 'csv-template-account') {
                csvWizardAccountRef = event.target.value;
            }
        }
    );
    document.getElementById('csv-amount-mode').addEventListener(
        'change',
        updateCsvAmountFields
    );
    document.getElementById('csv-import-next').addEventListener(
        'click',
        advanceCsvWizard
    );
    document.getElementById('csv-import-back').addEventListener(
        'click',
        () => setCsvWizardStep(csvWizardStep - 1)
    );
    form.addEventListener('submit', event => {
        if (csvWizardStep < 5) {
            event.preventDefault();
            advanceCsvWizard();
            return;
        }
        submitCsvImport(event);
    });
    dialog.addEventListener('click', event => {
        if (event.target === dialog) finishCsvImportWizard(null);
    });
}

function openCsvImportWizard(file) {
    const dialog = document.getElementById('csv-import-modal');
    if (!dialog) return Promise.reject(new Error('CSV import dialog is unavailable.'));

    csvWizardFile = file;
    csvWizardPreview = null;
    csvWizardAccountRef = '';
    csvWizardStep = 1;
    document.getElementById('csv-import-filename').textContent = file.name;
    document.getElementById('csv-import-error').hidden = true;
    document.getElementById('csv-import-form').reset();
    document.getElementById('csv-template-existing').innerHTML =
        '<option value="">Create a new template</option>';
    document.getElementById('csv-template-account-options').replaceChildren();
    document.getElementById('csv-preview').replaceChildren();
    document.getElementById('csv-template-name').value =
        file.name.replace(/\.csv$/i, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-');
    updateCsvAmountFields();
    setCsvWizardStep(1);
    dialog.style.display = 'flex';

    return new Promise(resolve => {
        csvWizardResolve = resolve;
        loadCsvWizardOptions().catch(error => showCsvImportError(error.message));
    });
}

function setCsvWizardStep(step) {
    csvWizardStep = Math.min(5, Math.max(1, step));
    const titles = {
        1: 'Configure your import',
        2: 'Clean your CSV',
        3: 'Map your columns',
        4: 'Select accounts',
        5: 'Confirm your import'
    };
    document.getElementById('csv-import-title').textContent = titles[csvWizardStep];
    document.querySelectorAll('[data-csv-step-panel]').forEach(panel => {
        panel.hidden = Number(panel.dataset.csvStepPanel) !== csvWizardStep;
    });
    document.querySelectorAll('[data-csv-step]').forEach(item => {
        const itemStep = Number(item.dataset.csvStep);
        item.classList.toggle('is-current', itemStep === csvWizardStep);
        item.classList.toggle('is-complete', itemStep < csvWizardStep);
        if (itemStep === csvWizardStep) {
            item.setAttribute('aria-current', 'step');
        } else {
            item.removeAttribute('aria-current');
        }
        item.querySelector('span').textContent =
            itemStep < csvWizardStep ? '✓' : String(itemStep + 1);
    });
    document.getElementById('csv-import-back').hidden = csvWizardStep === 1;
    document.getElementById('csv-import-next').hidden = csvWizardStep === 5;
    document.getElementById('csv-import-submit').hidden = csvWizardStep !== 5;
    document.getElementById('csv-import-error').hidden = true;
    if (csvWizardStep === 5) renderCsvImportSummary();
}

async function advanceCsvWizard() {
    try {
        if (csvWizardStep === 1) {
            const name = document.getElementById('csv-template-name').value.trim();
            if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(name)) {
                throw new Error(
                    'Template name must use letters, numbers, hyphens, or underscores.'
                );
            }
            const skipRows = Number(document.getElementById('csv-skip-rows').value);
            if (!Number.isInteger(skipRows) || skipRows < 0) {
                throw new Error('Rows to skip must be a non-negative whole number.');
            }
            if (!document.getElementById('csv-date-format').value.trim()) {
                throw new Error('Enter a date format.');
            }
            if (!await refreshCsvPreview()) {
                throw new Error('Update the CSV settings and refresh the preview.');
            }
        } else if (csvWizardStep === 2) {
            if (!csvWizardPreview) {
                throw new Error('Preview the CSV before continuing.');
            }
        } else if (csvWizardStep === 3) {
            validateCsvColumnMapping();
        } else if (csvWizardStep === 4) {
            validateCsvAccountMapping();
        }
        setCsvWizardStep(csvWizardStep + 1);
    } catch (error) {
        showCsvImportError(error.message || 'Unable to continue.');
    }
}

function validateCsvColumnMapping() {
    const dateColumn = document.getElementById('csv-column-date').value;
    const descriptionColumn =
        document.getElementById('csv-column-description').value;
    if (!dateColumn || !descriptionColumn) {
        throw new Error('Choose the date and description columns.');
    }

    const split = document.getElementById('csv-amount-mode').value === 'debit-credit';
    if (split) {
        if (
            !document.getElementById('csv-column-debit').value
            || !document.getElementById('csv-column-credit').value
        ) {
            throw new Error('Choose both debit and credit columns.');
        }
    } else if (!document.getElementById('csv-column-amount').value) {
        throw new Error('Choose the amount column.');
    }

    const currencyColumn = document.getElementById('csv-column-currency').value;
    const defaultCurrency =
        document.getElementById('csv-default-currency').value.trim();
    if (!currencyColumn && !defaultCurrency) {
        throw new Error('Choose a currency column or enter a default currency.');
    }

}

function validateCsvAccountMapping() {
    const account = csvWizardAccounts.find(
        item => item.ref === csvWizardAccountRef
    );
    if (!account) {
        throw new Error('Choose the Sure account for this CSV template.');
    }

    const accountColumn = document.getElementById('csv-column-account').value;
    if (accountColumn) {
        const accountValues = csvWizardPreview?.account_values || [];
        if (!accountValues.length) {
            throw new Error('No account identifiers were found in the selected column.');
        }
        if (accountValues.some(value => value !== account.accountId)) {
            throw new Error(
                `Values in "${accountColumn}" must match the selected account's identifier.`
            );
        }
    }
}

function renderCsvImportSummary() {
    const summary = document.getElementById('csv-import-summary');
    summary.replaceChildren();
    const addRow = (label, value) => {
        const term = document.createElement('dt');
        term.textContent = label;
        const detail = document.createElement('dd');
        detail.textContent = value;
        summary.append(term, detail);
    };

    const accountColumn = document.getElementById('csv-column-account').value;
    const accountRoute = csvWizardAccounts.find(
        account => account.ref === csvWizardAccountRef
    )?.label || '';

    const split = document.getElementById('csv-amount-mode').value === 'debit-credit';
    const amountSummary = split
        ? `Debit: ${document.getElementById('csv-column-debit').value}; Credit: ${document.getElementById('csv-column-credit').value}`
        : `${document.getElementById('csv-column-amount').value}; positive means ${document.getElementById('csv-positive-is').value}`;
    addRow('File', csvWizardFile?.name || '');
    addRow('Template', document.getElementById('csv-template-name').value.trim());
    addRow('Date', document.getElementById('csv-column-date').value);
    addRow('Description', document.getElementById('csv-column-description').value);
    addRow('Amount', amountSummary);
    addRow(
        'Currency',
        document.getElementById('csv-column-currency').value
            || document.getElementById('csv-default-currency').value.trim()
    );
    addRow(
        'Sure account',
        accountColumn
            ? `${accountRoute} (verified against ${accountColumn})`
            : accountRoute
    );
}

async function loadCsvWizardOptions() {
    const [templatesResponse, accountsResponse] = await Promise.all([
        fetch('/api/csv-templates'),
        fetch('/api/accounts')
    ]);
    if (!templatesResponse.ok) {
        throw new Error(await responseErrorMessage(
            templatesResponse,
            'Unable to load CSV templates.'
        ));
    }
    if (!accountsResponse.ok) {
        throw new Error(await responseErrorMessage(
            accountsResponse,
            'Unable to load configured accounts.'
        ));
    }

    const templateData = await templatesResponse.json();
    csvWizardTemplates = templateData.templates || {};
    const sureAccountsById = new Map();
    (await accountsResponse.json()).forEach(account => {
        const sureAccountId = String(account.sure_account_id);
        if (sureAccountsById.has(sureAccountId)) return;
        const sureAccount = (allSureAccounts || []).find(
            sure => String(sure.id) === sureAccountId
        );
        const configuredName = String(account.account_name || '').trim();
        const configuredNameIsIdentifier =
            /^\d+$/.test(configuredName)
            || /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
                .test(configuredName);
        const label = sureAccount?.name
            ? `${sureAccount.name}${sureAccount.currency ? ` (${sureAccount.currency})` : ''}`
            : configuredName && !configuredNameIsIdentifier
                ? configuredName
                : 'Sure account name unavailable';
        sureAccountsById.set(sureAccountId, {
            ref: account.account_ref,
            label,
            accountId: String(account.account_id)
        });
    });
    csvWizardAccounts = Array.from(sureAccountsById.values());

    const selector = document.getElementById('csv-template-existing');
    Object.keys(csvWizardTemplates).sort().forEach(name => {
        const option = document.createElement('option');
        option.value = name;
        option.textContent = name;
        selector.appendChild(option);
    });
    renderCsvTemplateAccount();

    if (!csvWizardAccounts.length) {
        throw new Error('Add account mappings before importing CSV files.');
    }
    await refreshCsvPreview();
}

function setCsvSelectValue(select, value, optional = false) {
    select.replaceChildren();
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = optional ? 'Not mapped' : 'Choose a column';
    select.appendChild(placeholder);
    (csvWizardPreview?.columns || []).forEach(header => {
        const option = document.createElement('option');
        option.value = header;
        option.textContent = header;
        select.appendChild(option);
    });
    if (value && Array.from(select.options).some(option => option.value === value)) {
        select.value = value;
    } else if (optional) {
        select.value = '';
    }
}

function autoMatchCsvColumns(headers) {
    const aliases = {
        date: [
            'date', 'transaction date', 'trans date', 'posting date',
            'posted date', 'booking date', 'value date'
        ],
        description: [
            'description', 'name', 'transaction name', 'transaction description',
            'memo', 'payee', 'merchant', 'narration', 'narrative', 'details',
            'transaction details', 'particulars', 'purpose'
        ],
        account: [
            'account', 'account number', 'account id', 'account name',
            'account identifier', 'source account', 'bank account', 'iban'
        ],
        currency: ['currency', 'currency code', 'ccy'],
        id: [
            'transaction id', 'transaction identifier', 'reference id',
            'record id', 'unique id', 'fitid'
        ],
        amount: [
            'amount', 'transaction amount', 'net amount', 'gross amount',
            'total', 'value'
        ],
        debit: ['debit', 'debit amount', 'withdrawal', 'withdrawals', 'money out'],
        credit: ['credit', 'credit amount', 'deposit', 'deposits', 'money in']
    };
    const normalize = value => String(value)
        .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, ' ')
        .trim();
    const candidates = [];

    Object.entries(aliases).forEach(([field, fieldAliases], fieldOrder) => {
        headers.forEach((header, headerOrder) => {
            const normalizedHeader = normalize(header);
            const paddedHeader = ` ${normalizedHeader} `;
            const score = Math.max(0, ...fieldAliases.map(alias => {
                const normalizedAlias = normalize(alias);
                if (normalizedHeader === normalizedAlias) {
                    return 100 + normalizedAlias.split(' ').length * 10;
                }
                return paddedHeader.includes(` ${normalizedAlias} `)
                    ? 60 + normalizedAlias.split(' ').length * 10
                    : 0;
            }));
            if (score) candidates.push({
                field, header, headerOrder, fieldOrder, score
            });
        });
    });

    candidates.sort((left, right) =>
        right.score - left.score
        || left.fieldOrder - right.fieldOrder
        || left.headerOrder - right.headerOrder
    );
    const matches = {};
    const usedHeaders = new Set();
    candidates.forEach(({field, header}) => {
        if (matches[field] || usedHeaders.has(header)) return;
        matches[field] = header;
        usedHeaders.add(header);
    });
    return matches;
}

function populateCsvColumnSelects(preferred = {}) {
    const headers = csvWizardPreview?.columns || [];
    const autoMatched = autoMatchCsvColumns(headers);
    const selectValue = field =>
        headers.includes(preferred[field]) ? preferred[field] : autoMatched[field];
    const hasPreferredAmountMapping = ['amount', 'debit', 'credit'].some(
        field => headers.includes(preferred[field])
    );
    if (
        !hasPreferredAmountMapping
        && !autoMatched.amount
        && autoMatched.debit
        && autoMatched.credit
    ) {
        document.getElementById('csv-amount-mode').value = 'debit-credit';
        updateCsvAmountFields();
    }

    setCsvSelectValue(
        document.getElementById('csv-column-date'),
        selectValue('date')
    );
    setCsvSelectValue(
        document.getElementById('csv-column-description'),
        selectValue('description')
    );
    setCsvSelectValue(
        document.getElementById('csv-column-account'),
        selectValue('account'),
        true
    );
    setCsvSelectValue(
        document.getElementById('csv-column-currency'),
        selectValue('currency'),
        true
    );
    setCsvSelectValue(
        document.getElementById('csv-column-id'),
        selectValue('id'),
        true
    );
    setCsvSelectValue(
        document.getElementById('csv-column-amount'),
        selectValue('amount')
    );
    setCsvSelectValue(
        document.getElementById('csv-column-debit'),
        selectValue('debit')
    );
    setCsvSelectValue(
        document.getElementById('csv-column-credit'),
        selectValue('credit')
    );
}

function renderCsvPreview(preview) {
    const container = document.getElementById('csv-preview');
    container.replaceChildren();
    const table = document.createElement('table');
    const head = document.createElement('tr');
    preview.columns.forEach(column => {
        const cell = document.createElement('th');
        cell.textContent = column;
        head.appendChild(cell);
    });
    const thead = document.createElement('thead');
    thead.appendChild(head);
    table.appendChild(thead);

    const body = document.createElement('tbody');
    preview.sample_rows.forEach(values => {
        const row = document.createElement('tr');
        preview.columns.forEach((column, index) => {
            const cell = document.createElement('td');
            cell.textContent = values[index] || '';
            row.appendChild(cell);
        });
        body.appendChild(row);
    });
    table.appendChild(body);
    container.appendChild(table);
}

function renderCsvTemplateAccount() {
    const container = document.getElementById('csv-template-account-options');
    if (!container) return;
    container.replaceChildren();
    csvWizardAccounts.forEach(account => {
        const label = document.createElement('label');
        label.className = 'csv-template-account-option';
        const input = document.createElement('input');
        input.type = 'radio';
        input.name = 'csv-template-account';
        input.value = account.ref;
        input.checked = account.ref === csvWizardAccountRef;
        label.append(input, document.createTextNode(account.label));
        container.appendChild(label);
    });
}

async function refreshCsvPreview() {
    if (!csvWizardFile) return;
    const params = new URLSearchParams({
        filename: csvWizardFile.name,
        encoding: document.getElementById('csv-encoding').value,
        delimiter: document.getElementById('csv-delimiter').value,
        skip_rows: document.getElementById('csv-skip-rows').value || '0'
    });
    const accountColumn = document.getElementById('csv-column-account').value;
    if (accountColumn) params.set('account_column', accountColumn);

    try {
        const response = await fetch(`/api/csv-preview?${params}`, {
            method: 'POST',
            headers: {'Content-Type': 'application/octet-stream'},
            body: csvWizardFile
        });
        if (!response.ok) {
            throw new Error(await responseErrorMessage(
                response,
                'Unable to preview CSV.'
            ));
        }

        const previousColumns = {
            date: document.getElementById('csv-column-date').value,
            description: document.getElementById('csv-column-description').value,
            account: accountColumn,
            currency: document.getElementById('csv-column-currency').value,
            id: document.getElementById('csv-column-id').value,
            amount: document.getElementById('csv-column-amount').value,
            debit: document.getElementById('csv-column-debit').value,
            credit: document.getElementById('csv-column-credit').value
        };
        csvWizardPreview = await response.json();
        if (!document.getElementById('csv-delimiter').value) {
            document.getElementById('csv-delimiter').value = csvWizardPreview.delimiter;
        }
        populateCsvColumnSelects(previousColumns);
        renderCsvPreview(csvWizardPreview);
        document.getElementById('csv-import-error').hidden = true;
        return true;
    } catch (error) {
        showCsvImportError(error.message || 'Unable to preview CSV.');
        return false;
    }
}

function loadCsvTemplate(name) {
    const template = csvWizardTemplates[name];
    if (!template) {
        document.getElementById('csv-template-name').value =
            csvWizardFile.name.replace(/\.csv$/i, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-');
        csvWizardAccountRef = '';
        document.getElementById('csv-filename-pattern').value = '';
        document.getElementById('csv-delimiter').value = '';
        document.getElementById('csv-encoding').value = 'utf-8-sig';
        document.getElementById('csv-skip-rows').value = '0';
        document.getElementById('csv-date-format').value = '%d/%m/%Y';
        document.getElementById('csv-default-currency').value = '';
        document.getElementById('csv-decimal-separator').value = '.';
        document.getElementById('csv-thousands-separator').value = 'auto';
        document.getElementById('csv-amount-mode').value = 'single';
        document.getElementById('csv-positive-is').value = 'income';
        populateCsvColumnSelects();
        updateCsvAmountFields();
        renderCsvTemplateAccount();
        refreshCsvPreview();
        return;
    }

    document.getElementById('csv-template-name').value = name;
    document.getElementById('csv-filename-pattern').value =
        template.filename_pattern || '';
    document.getElementById('csv-delimiter').value = template.delimiter || ',';
    document.getElementById('csv-encoding').value = template.encoding || 'utf-8-sig';
    document.getElementById('csv-skip-rows').value = String(template.skip_rows || 0);
    document.getElementById('csv-date-format').value = template.date_format || '';
    document.getElementById('csv-default-currency').value = template.currency || '';
    document.getElementById('csv-decimal-separator').value =
        template.decimal_separator || '.';
    document.getElementById('csv-thousands-separator').value =
        template.thousands_separator === undefined
            ? 'auto'
            : template.thousands_separator;
    const columns = template.columns || {};
    const amount = template.amount || {};
    const isSplitAmount = Boolean(amount.debit_column || amount.credit_column);
    document.getElementById('csv-amount-mode').value =
        isSplitAmount ? 'debit-credit' : 'single';
    document.getElementById('csv-positive-is').value =
        amount.positive_is || 'income';
    csvWizardAccountRef = template.account || '';
    populateCsvColumnSelects({
        date: columns.date,
        description: columns.description,
        account: columns.account,
        currency: columns.currency,
        id: columns.id,
        amount: amount.column,
        debit: amount.debit_column,
        credit: amount.credit_column
    });
    updateCsvAmountFields();
    renderCsvTemplateAccount();
    refreshCsvPreview();
}

function updateCsvAmountFields() {
    const split = document.getElementById('csv-amount-mode')?.value === 'debit-credit';
    const singleFields = document.getElementById('csv-single-amount-fields');
    const splitFields = document.getElementById('csv-split-amount-fields');
    if (!singleFields || !splitFields) return;
    singleFields.hidden = split;
    splitFields.hidden = !split;
    document.getElementById('csv-column-amount').required = !split;
    document.getElementById('csv-column-debit').required = split;
    document.getElementById('csv-column-credit').required = split;
}

function showCsvImportError(message) {
    const error = document.getElementById('csv-import-error');
    error.textContent = message;
    error.hidden = false;
}

function finishCsvImportWizard(result) {
    const dialog = document.getElementById('csv-import-modal');
    if (dialog) dialog.style.display = 'none';
    const resolve = csvWizardResolve;
    csvWizardResolve = null;
    csvWizardFile = null;
    if (resolve) resolve(result);
}

async function submitCsvImport(event) {
    event.preventDefault();
    const submitButton = document.getElementById('csv-import-submit');
    submitButton.disabled = true;
    try {
        validateCsvColumnMapping();
        validateCsvAccountMapping();
        const name = document.getElementById('csv-template-name').value.trim();
        if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(name)) {
            throw new Error('Template name must use letters, numbers, hyphens, or underscores.');
        }
        if (!csvWizardPreview) {
            throw new Error('Preview the CSV before saving the template.');
        }
        const accountColumn = document.getElementById('csv-column-account').value;

        const columns = {
            date: document.getElementById('csv-column-date').value,
            description: document.getElementById('csv-column-description').value,
            account: accountColumn || null,
            currency: document.getElementById('csv-column-currency').value || null,
            id: document.getElementById('csv-column-id').value || null
        };
        const currency = document.getElementById('csv-default-currency').value.trim();
        if (!columns.currency && !currency) {
            throw new Error('Choose a currency column or enter a default currency.');
        }

        const split = document.getElementById('csv-amount-mode').value === 'debit-credit';
        const amount = split
            ? {
                debit_column: document.getElementById('csv-column-debit').value,
                credit_column: document.getElementById('csv-column-credit').value
            }
            : {
                column: document.getElementById('csv-column-amount').value,
                positive_is: document.getElementById('csv-positive-is').value
            };
        const delimiter = document.getElementById('csv-delimiter').value
            || csvWizardPreview.delimiter;
        const template = {
            filename_pattern:
                document.getElementById('csv-filename-pattern').value.trim() || null,
            delimiter,
            encoding: document.getElementById('csv-encoding').value,
            skip_rows: Number(document.getElementById('csv-skip-rows').value),
            date_format: document.getElementById('csv-date-format').value.trim(),
            decimal_separator:
                document.getElementById('csv-decimal-separator').value,
            currency: currency || null,
            columns,
            amount,
            account: csvWizardAccountRef
        };
        const thousandsSeparator =
            document.getElementById('csv-thousands-separator').value;
        if (thousandsSeparator !== 'auto') {
            template.thousands_separator = thousandsSeparator;
        }

        const saveResponse = await fetch('/api/csv-templates', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({name, template})
        });
        if (!saveResponse.ok) {
            throw new Error(await responseErrorMessage(
                saveResponse,
                'Unable to save CSV template.'
            ));
        }
        csvWizardTemplates[name] = template;

        const uploadParams = new URLSearchParams({
            filename: csvWizardFile.name,
            csv_template: name
        });
        const uploadResponse = await fetch(`/api/uploads?${uploadParams}`, {
            method: 'POST',
            headers: {'Content-Type': 'application/octet-stream'},
            body: csvWizardFile
        });
        if (!uploadResponse.ok) {
            throw new Error(await responseErrorMessage(
                uploadResponse,
                'CSV upload failed.'
            ));
        }
        finishCsvImportWizard(await uploadResponse.json());
    } catch (error) {
        showCsvImportError(error.message || 'Unable to import CSV.');
    } finally {
        submitButton.disabled = false;
    }
}

function openModal() {
    editingAccountRef = null;
    document.getElementById("modal").style.display = "flex";
    document.querySelector(".modal-header").innerText = "Add Account";
    document.getElementById("accountForm").reset();
    populateSureAccounts();
}

function closeModal() {
    document.getElementById("modal").style.display = "none";
}

async function deleteAccount(id) {
    if (!confirm("Are you sure you want to delete this account?")) return;

    const response = await fetch(`/api/accounts/${encodeURIComponent(id)}`, {
        method: 'DELETE'
    });

    if (response.ok) {
        location.reload();
    } else {
        alert(await responseErrorMessage(response, "Failed to delete account."));
    }
}

// click outside modal closes it
var modal = document.getElementById("modal");
if(modal) {
    modal.addEventListener("click", function(e) {
        if (e.target === this) closeModal();
    });
}

async function editAccount(id) {
    const response = await fetch(`/api/accounts/${encodeURIComponent(id)}`);

    if (!response.ok) {
        alert("Failed to load account.");
        return;
    }

    const account = await response.json();

    editingAccountRef = id;

    const form = document.getElementById("accountForm");
    populateSureAccounts(account.sure_account_id);
    form.bank_name.value = account.bank_name || "";
    form.bank_id.value = account.bank_id || "";
    form.account_name.value = account.account_name || "";
    form.account_id.value = account.account_id || "";
    form.notes.value = account.notes || "";

    document.querySelector(".modal-header").innerText = "Edit Account";
    document.getElementById("modal").style.display = "flex";
}

function populateSureAccounts(selectedId = null) {
    const control = document.querySelector('[name="sure_account_id"]');
    if (!control) return;

    if (control.tagName !== "SELECT") {
        if (selectedId !== null) {
            control.value = String(selectedId);
        }
        return;
    }

    control.innerHTML = `
        <option value="" disabled selected hidden>
            Mapped Sure Account
        </option>
    `;

    allSureAccounts.forEach(account => {
        const isMapped = mappedSureAccountIds.includes(String(account.id));

        if (!isMapped || String(account.id) === String(selectedId)) {
            const option = document.createElement("option");

            option.value = account.id;

            option.textContent =
                `${account.name} (${account.currency}) ` +
                `[${account.classification}/${account.account_type}]`;

            control.appendChild(option);
        }
    });

    if (selectedId) {
        control.value = String(selectedId);
    }
}

let syncMap = {};

async function loadAccountSync() {
    try {
        const res = await fetch('/api/accounts-sync');

        if (!res.ok) throw new Error('Failed to load account sync');

        const data = await res.json();

        syncMap = Object.fromEntries(
            data.map(a => [String(a.account_ref), a.last_synced_at])
        );

        renderSyncTimes();
    } catch (err) {
        console.error('account sync error', err);
    }
}

function populateSureAccountNames() {
    document
        .querySelectorAll(".sure-account-name")
        .forEach(el => {
            const id = String(el.dataset.sureAccountId);

            const account = allSureAccounts.find(
                a => String(a.id) === id
            );

            if (account) {
                el.textContent =
                    `${account.name} (${account.currency})`;
            }
        });
}

function parseUTC(utcString) {
    if (!utcString) return null;
    const cleaned = utcString.replace(/\.(\d{3})\d+/, '.$1');
    const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/.test(cleaned);
    return new Date(hasTimezone ? cleaned : cleaned + "Z");
}

function formatLastSync(utcString) {
    if (!utcString) return "Never";

    const utcDate = parseUTC(utcString);
    const now = new Date();

    const diffMs = now - utcDate;
    const diffSec = Math.floor(diffMs / 1000);
    const diffMin = Math.floor(diffSec / 60);
    const diffHr = Math.floor(diffMin / 60);
    const diffDay = Math.floor(diffHr / 24);

    if (diffSec < 60) {
        return `${diffSec}s ago`;
    }

    if (diffMin < 60) {
        return `${diffMin}m ago`;
    }

    if (diffHr < 24) {
        return `${diffHr}h ago`;
    }

    if (diffDay === 1) {
        return "Yesterday";
    }

    return utcDate.toLocaleDateString(undefined, {
        weekday: 'long',
        year: 'numeric',
        month: 'long',
        day: 'numeric'
    });
}

function renderSyncTimes() {
    document.querySelectorAll("[data-account-ref]").forEach(el => {
        const ref = String(el.dataset.accountRef);
        const utc = syncMap[ref];

        el.textContent = formatLastSync(utc);
    });
}
const sureSyncNativeFetch = window.fetch.bind(window);

window.fetch = async function (...args) {
    const response = await sureSyncNativeFetch(...args);
    if (
        response.status === 401
        && window.location.pathname !== "/login"
    ) {
        window.location.assign("/login");
    }
    return response;
};
