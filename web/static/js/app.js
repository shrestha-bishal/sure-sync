const pollingInterval = 3000
let editingAccountRef = null;
let editingAccountCsvTemplate = null;
let editingSureAccountId = null;
let editingAccountDeliveryMode = null;
let editingHasBankReportedBalance = false;
let csvTemplateBeingEdited = null;
let csvTemplateSettingsLoad = Promise.resolve();
let csvWizardFile = null;
let csvWizardTemplates = {};
let csvWizardAccounts = [];
let csvWizardFilenamePatternsByAccountRef = new Map();
let csvWizardPreview = null;
let csvWizardValidation = null;
let csvWizardAccountRef = '';
let csvWizardStep = 1;
let csvWizardResolve = null;

function csvCurrencyOptions() {
    const sureCurrencies = (allSureAccounts || [])
        .map(account => String(account.currency || '').trim().toUpperCase());
    return [...new Set(
        sureCurrencies.filter(currency => /^[A-Z]{3}$/.test(currency))
    )].sort();
}

function populateCsvCurrencySelect(selectId, selectedValue = '') {
    const select = document.getElementById(selectId);
    select.replaceChildren(new Option('Choose a currency', ''));
    const options = csvCurrencyOptions();
    options.forEach(currency => {
        select.appendChild(new Option(currency, currency));
    });

    const selected = String(selectedValue || '').trim().toUpperCase();
    if (selected && !options.includes(selected)) {
        select.appendChild(new Option(`Saved value (${selected})`, selected));
    }
    select.value = selected;
}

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

let transactionCursor = null;
let loadingTransactions = false;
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

function updateTransactionRow(tx, shouldAnimate) {
    const tbody = document.getElementById('uploads-tbody');
    let row = [...tbody.querySelectorAll('tr[data-transaction-id]')]
        .find(existing => existing.dataset.transactionId === String(tx.id));
    const isNew = !row;

    if (isNew) {
        row = document.createElement('tr');
    }

    let statusClass = '';
    let iconStatus = 'pending';
    let icon = '';

    if (tx.delivery_status === 'sent') {
        statusClass = 'success-row';
        icon = 'fa-circle-check';
        iconStatus = 'success';
    } else if (tx.delivery_status === 'duplicate') {
        statusClass = 'duplicate-row';
        icon = 'fa-circle-xmark';
        iconStatus = 'duplicate';
    } else if (tx.delivery_status === 'failed') {
        statusClass = 'failed-row';
        icon = 'fa-circle-xmark';
        iconStatus = 'failed';
    } else if (tx.delivery_mode === 'simplefin') {
        statusClass = 'simplefin-row';
        icon = 'fa-cloud-arrow-up';
        iconStatus = 'available';
    } else {
        statusClass = 'pending-row';
        icon = 'fa-clock';
    }

    row.className = statusClass;
    row.dataset.transactionId = String(tx.id);
    row.dataset.status = iconStatus;
    if (isNew && shouldAnimate) {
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
        <td class="status ${iconStatus}" title="${tx.message || tx.delivery_status || 'Available via SimpleFIN'}">
            <i class="fa-solid ${icon}"></i>
        </td>
    `;

    if (isNew) {
        tbody.prepend(row);
    }
}

function updateTransactionCounts() {
    const rows = [...document.querySelectorAll(
        '#uploads-tbody tr[data-transaction-id]'
    )];
    document.getElementById('uploads-total').innerText = rows.length;
    document.getElementById('uploads-success').innerText =
        rows.filter(row => row.dataset.status === 'success').length;
    document.getElementById('uploads-failed').innerText =
        rows.filter(row => row.dataset.status === 'failed').length;
    document.getElementById('uploads-duplicate').innerText =
        rows.filter(row => row.dataset.status === 'duplicate').length;
}

async function loadTransactions(shouldAnimate) {
    if (loadingTransactions) return;
    loadingTransactions = true;

    try {
        const url = transactionCursor
            ? `/api/transactions/updates?since=${encodeURIComponent(transactionCursor)}`
            : '/api/transactions/snapshot';

        const response = await fetch(url);

        if (!response.ok)
            throw new Error(`HTTP error! status: ${response.status}`);

        const data = await response.json();
        if (!Array.isArray(data.transactions) || !data.cursor) {
            throw new Error('Invalid transaction update response');
        }

        for (const tx of data.transactions) {
            updateTransactionRow(tx, shouldAnimate);
            if (shouldAnimate) {
                await new Promise(r => setTimeout(r, 120));
            }
        }

        transactionCursor = data.cursor;
        applyUploadFilter();
        updateTransactionCounts();
    } catch (error) {
        console.error('Failed to load transactions', error);
    } finally {
        loadingTransactions = false;
    }
}

async function saveAccount() {
    const form = document.getElementById('accountForm');
    updateOpeningBalanceFields();
    const openingBalanceAmount = String(
        form.elements.opening_balance_amount.value || ''
    ).trim();
    const openingBalanceDate = String(
        form.elements.opening_balance_date.value || ''
    ).trim();
    const formAccountRef = `${form.elements.bank_id.value || ''}:` +
        form.elements.account_id.value;
    const hasBankBalance = editingHasBankReportedBalance
        && formAccountRef === editingAccountRef;
    const mayLeaveOpeningBalanceBlank = editingAccountRef !== null
        && editingAccountDeliveryMode === "push"
        && form.elements.delivery_mode.value === "simplefin"
        && !hasBankBalance;
    if (
        !form.elements.opening_balance_none.checked
        && !openingBalanceAmount
        && !openingBalanceDate
        && !mayLeaveOpeningBalanceBlank
    ) {
        alert("Enter a balance and date, or tick No opening balance");
        return;
    }
    if (!form.reportValidity()) return;

    const formData = new FormData(form);

    const data = Object.fromEntries(formData.entries());
    if (form.elements.opening_balance_none.checked) {
        data.opening_balance = "none";
    } else if (openingBalanceAmount || openingBalanceDate) {
        data.opening_balance = {
            amount: openingBalanceAmount,
            date: openingBalanceDate
        };
    } else {
        delete data.opening_balance;
    }
    delete data.opening_balance_none;
    delete data.opening_balance_amount;
    delete data.opening_balance_date;
    if (data.delivery_mode === "simplefin") {
        data.sure_account_id = null;
    }
    const csvImportEnabled = form.elements.csv_import_enabled.checked;
    const csvTemplate = String(data.csv_import_template || '').trim();
    const csvFilenamePattern = String(data.csv_import_filename_pattern || '').trim();
    delete data.csv_import_enabled;
    delete data.csv_import_template;
    delete data.csv_import_filename_pattern;
    if (csvImportEnabled) {
        if (!csvTemplate) {
            alert("Enter a CSV template name.");
            return;
        }
        if (!csvFilenamePattern) {
            alert("Enter a filename pattern for CSV imports.");
            return;
        }
        data.csv_import = {
            template: csvTemplate,
            filename_pattern: csvFilenamePattern
        };
    } else {
        data.csv_import = null;
    }

    const isEditing = editingAccountRef !== null;
    const saveButtons = document.querySelectorAll(
        '#account-modal-content .save-account-btn'
    );
    saveButtons.forEach(button => {
        button.disabled = true;
    });

    try {
        let response;
        if (csvImportEnabled) {
            if (editingAccountCsvTemplate) {
                await csvTemplateSettingsLoad;
                if (!csvTemplateBeingEdited) {
                    throw new Error(
                        'Unable to load the existing CSV template settings.'
                    );
                }
            }
            const template = buildCsvTemplateSettings(
                data.csv_import.template,
                data.csv_import.filename_pattern,
                data
            );
            response = await fetch('/api/accounts/save-with-csv-template', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    account: data,
                    previous_account_ref: editingAccountRef,
                    template
                })
            });
        } else {
            response = await fetch(
                isEditing
                    ? `/api/accounts/${encodeURIComponent(editingAccountRef)}`
                    : '/api/accounts',
                {
                    method: isEditing ? 'PUT' : 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(data)
                }
            );
        }

        if (!response.ok) {
            throw new Error(await responseErrorMessage(response, isEditing
                ? "Failed to update account."
                : "Failed to save account."));
        }
        closeModal();
        location.reload();
    } catch (error) {
        alert(error.message || "Failed to save account.");
    } finally {
        saveButtons.forEach(button => {
            button.disabled = false;
        });
    }
}

function buildCsvTemplateSettings(templateName, filenamePattern, accountData) {
    if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(templateName)) {
        throw new Error(
            'Template name must use letters, numbers, hyphens, or underscores.'
        );
    }
    if (!filenamePattern) {
        throw new Error('Enter a filename pattern for CSV imports.');
    }
    const currency = document.getElementById('csv-editor-currency').value;
    if (!currency) {
        throw new Error('Choose a currency for this CSV template.');
    }

    const skipRows = Number(
        document.getElementById('csv-editor-skip-rows').value
    );
    if (!Number.isInteger(skipRows) || skipRows < 0) {
        throw new Error('Rows to skip must be a non-negative whole number.');
    }

    const dateColumn = document.getElementById('csv-editor-column-date').value.trim();
    const descriptionColumn = document
        .getElementById('csv-editor-column-description')
        .value
        .trim();
    const amountColumn = document
        .getElementById('csv-editor-column-amount')
        .value
        .trim();
    if (!dateColumn || !descriptionColumn || !amountColumn) {
        throw new Error('Enter the date, description, and amount columns.');
    }

    const template = csvTemplateBeingEdited
        ? JSON.parse(JSON.stringify(csvTemplateBeingEdited))
        : {};
    template.account = `${accountData.bank_id || ''}:${accountData.account_id}`;
    template.delimiter = document.getElementById('csv-editor-delimiter').value;
    template.encoding = document.getElementById('csv-editor-encoding').value;
    template.skip_rows = skipRows;
    template.date_format =
        document.getElementById('csv-editor-date-format').value;
    template.decimal_separator =
        document.getElementById('csv-editor-decimal-separator').value;
    template.currency = currency;

    const thousandsSeparator = document
        .getElementById('csv-editor-thousands-separator')
        .value;
    if (thousandsSeparator === 'auto') {
        delete template.thousands_separator;
    } else {
        template.thousands_separator = thousandsSeparator;
    }

    template.columns = {
        ...(template.columns || {}),
        date: dateColumn,
        description: descriptionColumn,
        balance: document
            .getElementById('csv-editor-column-balance')
            .value
            .trim() || null,
        account: document
            .getElementById('csv-editor-column-account')
            .value
            .trim() || null
    };
    delete template.columns.currency;
    template.amount = {
        ...(template.amount || {}),
        column: amountColumn,
        positive_is: document.getElementById('csv-editor-positive-is').value
    };
    return template;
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

    const csvImportEnabled = document.getElementById('csv-import-enabled');
    if (csvImportEnabled) {
        csvImportEnabled.addEventListener('change', updateCsvAccountFields);
    }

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
    document.getElementById('csv-template-existing').addEventListener(
        'change',
        event => {
            loadCsvTemplate(event.target.value).catch(error => {
                showCsvImportError(error.message || 'Unable to load CSV template.');
            });
        }
    );
    document.getElementById('csv-column-account').addEventListener(
        'change',
        event => {
            event.target.classList.toggle(
                'csv-placeholder',
                !event.target.value
            );
            refreshCsvPreview();
        }
    );
    document.getElementById('csv-template-account-options').addEventListener(
        'change',
        event => {
            if (event.target.name === 'csv-template-account') {
                csvWizardAccountRef = event.target.value;
                populateCsvWizardOpeningBalanceFields();
                csvWizardValidation = {error_count: 0, errors: []};
                document.getElementById('csv-account-validation-summary')
                    .replaceChildren();
                document.getElementById('csv-validation-summary')
                    .replaceChildren();
                renderCsvPreview(csvWizardPreview);
                updateCsvWizardNextButton();
            }
        }
    );
    document.getElementById('csv-opening-balance-none').addEventListener(
        'change',
        updateCsvWizardOpeningBalanceFields
    );
    [
        'csv-opening-balance-amount',
        'csv-opening-balance-date'
    ].forEach(id => {
        document.getElementById(id).addEventListener(
            'input',
            updateCsvWizardNextButton
        );
        document.getElementById(id).addEventListener(
            'change',
            updateCsvWizardNextButton
        );
    });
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
    csvWizardValidation = null;
    csvWizardAccountRef = '';
    csvWizardStep = 1;
    document.getElementById('csv-import-filename').textContent = file.name;
    document.getElementById('csv-import-error').hidden = true;
    document.getElementById('csv-import-form').reset();
    populateCsvWizardOpeningBalanceFields();
    document.getElementById('csv-template-existing').innerHTML =
        '<option value="">Create a new template</option>';
    document.getElementById('csv-template-account-options').replaceChildren();
    document.getElementById('csv-preview').replaceChildren();
    document.getElementById('csv-validation-summary').replaceChildren();
    document.getElementById('csv-account-validation-summary').replaceChildren();
    document.getElementById('csv-template-name').value =
        file.name.replace(/\.csv$/i, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-');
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
        2: 'Map your columns',
        3: 'Clean your CSV',
        4: 'Select Sure Account',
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
    updateCsvWizardNextButton();
    document.getElementById('csv-import-error').hidden = true;
    if (csvWizardStep === 5) renderCsvImportSummary();
}

function updateCsvWizardNextButton() {
    const nextButton = document.getElementById('csv-import-next');
    const validationRequired = csvWizardStep === 3 || csvWizardStep === 4;
    const validationBlocked = validationRequired && (
        !csvWizardValidation || csvWizardValidation.error_count > 0
    );
    const amount = document.getElementById('csv-opening-balance-amount');
    const date = document.getElementById('csv-opening-balance-date');
    const balanceChoiceMissing = !document.getElementById(
        'csv-opening-balance-none'
    ).checked && !amount.value.trim() && !date.value;
    const balanceChoiceBlocked = csvWizardStep === 4
        && !balanceChoiceMissing
        && !csvWizardOpeningBalanceIsValid();
    nextButton.disabled = validationBlocked || balanceChoiceBlocked;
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
            if (!document.getElementById('csv-filename-pattern').value.trim()) {
                throw new Error('Enter a unique filename pattern for this account.');
            }
            if (!document.getElementById('csv-currency').value) {
                throw new Error('Choose a currency for this CSV template.');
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
            validateCsvColumnMapping();
            await validateCsvWizardImport();
        } else if (csvWizardStep === 3) {
            if (!csvWizardValidation || csvWizardValidation.error_count > 0) {
                throw new Error(
                    'Fix the highlighted CSV errors before continuing.'
                );
            }
        } else if (csvWizardStep === 4) {
            validateCsvAccountMapping();
            validateCsvWizardOpeningBalance();
            await validateCsvWizardImport(
                true,
                'csv-account-validation-summary'
            );
            if (csvWizardValidation.error_count > 0) {
                throw new Error(
                    'Fix the account errors before continuing to Confirm.'
                );
            }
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

    if (!document.getElementById('csv-column-amount').value) {
        throw new Error('Choose the amount column.');
    }

}

function validateCsvAccountMapping() {
    const account = csvWizardAccounts.find(
        item => item.ref === csvWizardAccountRef
    );
    if (!account) {
        throw new Error('Choose the Sure account for this CSV template.');
    }
}

function populateCsvWizardOpeningBalanceFields() {
    const account = csvWizardAccounts.find(
        item => item.ref === csvWizardAccountRef
    );
    const openingBalance = account?.openingBalance;
    document.getElementById('csv-opening-balance-none').checked = false;
    document.getElementById('csv-opening-balance-amount').value =
        openingBalance && openingBalance !== 'none'
            ? openingBalance.amount
            : '';
    document.getElementById('csv-opening-balance-date').value =
        openingBalance && openingBalance !== 'none'
            ? openingBalance.date
            : '';
    updateCsvWizardOpeningBalanceFields();
}

function updateCsvWizardOpeningBalanceFields() {
    const noOpeningBalance = document.getElementById(
        'csv-opening-balance-none'
    ).checked;
    const amountInput = document.getElementById('csv-opening-balance-amount');
    const dateInput = document.getElementById('csv-opening-balance-date');
    if (noOpeningBalance) {
        amountInput.value = '';
        dateInput.value = '';
    }
    const hasAnyValue = Boolean(amountInput.value.trim() || dateInput.value);

    setOpeningBalanceDateMax(dateInput);
    amountInput.required = hasAnyValue && !noOpeningBalance;
    dateInput.required = hasAnyValue && !noOpeningBalance;
    amountInput.disabled = noOpeningBalance;
    dateInput.disabled = noOpeningBalance;
    updateCsvWizardNextButton();
}

function csvWizardOpeningBalanceIsValid() {
    if (document.getElementById('csv-opening-balance-none').checked) return true;
    const amount = document.getElementById('csv-opening-balance-amount');
    const date = document.getElementById('csv-opening-balance-date');
    if (amount.value.trim() === '' && date.value === '') return false;
    return amount.value !== ''
        && amount.checkValidity()
        && date.value !== ''
        && date.checkValidity();
}

function validateCsvWizardOpeningBalance() {
    const noOpeningBalance = document.getElementById(
        'csv-opening-balance-none'
    ).checked;
    const amount = document.getElementById('csv-opening-balance-amount').value;
    const date = document.getElementById('csv-opening-balance-date').value;
    if (noOpeningBalance) return 'none';
    if (!amount.trim() && !date) {
        throw new Error("Enter a balance and date, or tick No opening balance");
    }
    if (!csvWizardOpeningBalanceIsValid()) {
        throw new Error('Enter a valid opening balance amount and date.');
    }

    return {
        amount,
        date
    };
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

    const amountSummary =
        `${document.getElementById('csv-column-amount').value}; positive means ${document.getElementById('csv-positive-is').value}`;
    addRow('File', csvWizardFile?.name || '');
    addRow('Template', document.getElementById('csv-template-name').value.trim());
    addRow('Date', document.getElementById('csv-column-date').value);
    addRow('Description', document.getElementById('csv-column-description').value);
    addRow('Amount', amountSummary);
    addRow('Currency', document.getElementById('csv-currency').value);
    addRow(
        'Sure account',
        accountColumn
            ? `${accountRoute} (verified against ${accountColumn})`
            : accountRoute
    );
    const openingBalance = validateCsvWizardOpeningBalance();
    addRow(
        'Opening balance',
        openingBalance === 'none'
            ? 'None'
            : `${openingBalance.amount} through ${openingBalance.date}`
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
    const configuredAccounts = await accountsResponse.json();
    const pushAccounts = configuredAccounts.filter(
        account => account.delivery_mode === "push"
    );
    csvWizardFilenamePatternsByAccountRef = new Map(
        pushAccounts.map(account => [
            account.account_ref,
            account.csv_import?.filename_pattern || ''
        ])
    );
    pushAccounts.forEach(account => {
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
            accountId: String(account.account_id),
            currency: sureAccount?.currency || '',
            openingBalance: account.opening_balance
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
    placeholder.textContent = 'Choose a column';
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
    if (optional) {
        select.classList.toggle('csv-placeholder', !select.value);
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
        amount: [
            'amount', 'transaction amount', 'net amount', 'gross amount',
            'total', 'value'
        ],
        balance: [
            'balance', 'ledger balance', 'closing balance', 'current balance',
            'available balance', 'running balance'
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
    const selectValue = field => {
        const value = preferred[field];
        if (value === null || value === '') return '';
        if (value !== undefined) {
            const matchedHeader = headers.find(
                header => header.trim().toLowerCase()
                    === String(value).trim().toLowerCase()
            );
            if (matchedHeader) return matchedHeader;
        }
        return autoMatched[field] || '';
    };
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
        document.getElementById('csv-column-balance'),
        selectValue('balance'),
        true
    );
    setCsvSelectValue(
        document.getElementById('csv-column-amount'),
        selectValue('amount')
    );
}

function renderCsvPreview(preview, errors = []) {
    const container = document.getElementById('csv-preview');
    container.replaceChildren();
    const errorsByCell = new Map();
    errors.forEach(error => {
        const columnIndex = preview.columns.indexOf(error.column);
        if (!Number.isInteger(error.row) || columnIndex < 0) return;
        const cellErrors = errorsByCell.get(error.row) || new Map();
        const columnErrors = cellErrors.get(columnIndex) || [];
        columnErrors.push(error.message);
        cellErrors.set(columnIndex, columnErrors);
        errorsByCell.set(error.row, cellErrors);
    });

    const rowsByNumber = new Map();
    preview.sample_rows.forEach((values, index) => {
        const rowNumber = preview.sample_row_numbers?.[index] ?? index + 2;
        rowsByNumber.set(rowNumber, values);
    });
    errors.forEach(error => {
        if (
            Number.isInteger(error.row)
            && !rowsByNumber.has(error.row)
            && Array.isArray(error.values)
        ) {
            rowsByNumber.set(error.row, error.values);
        }
    });

    const table = document.createElement('table');
    const head = document.createElement('tr');
    const rowNumberHeader = document.createElement('th');
    rowNumberHeader.textContent = 'Row';
    head.appendChild(rowNumberHeader);
    preview.columns.forEach(column => {
        const cell = document.createElement('th');
        cell.textContent = column;
        head.appendChild(cell);
    });
    const thead = document.createElement('thead');
    thead.appendChild(head);
    table.appendChild(thead);

    const body = document.createElement('tbody');
    [...rowsByNumber.entries()]
        .sort(([left], [right]) => left - right)
        .forEach(([rowNumber, values]) => {
            const row = document.createElement('tr');
            const rowNumberCell = document.createElement('td');
            rowNumberCell.textContent = rowNumber;
            row.appendChild(rowNumberCell);
            preview.columns.forEach((column, index) => {
                const cell = document.createElement('td');
                cell.textContent = values[index] || '';
                const cellErrors = errorsByCell.get(rowNumber)?.get(index) || [];
                if (cellErrors.length) {
                    cell.classList.add('csv-preview-cell-error');
                    cell.title = cellErrors.join('\n');
                }
                row.appendChild(cell);
            });
            body.appendChild(row);
        });
    table.appendChild(body);
    container.appendChild(table);
}

function renderCsvValidation(
    validation,
    summaryId = 'csv-validation-summary'
) {
    const errorCount = validation.error_count || 0;
    const summaryIds = summaryId === 'csv-account-validation-summary'
        ? [summaryId, 'csv-validation-summary']
        : [summaryId];
    summaryIds.forEach(id => {
        const summary = document.getElementById(id);
        summary.replaceChildren();
        summary.classList.toggle('has-errors', errorCount > 0);

        const status = document.createElement('p');
        status.textContent = errorCount
            ? `${errorCount} row or configuration error(s) found.`
            : 'No validation errors found.';
        summary.appendChild(status);

        if (errorCount) {
            const details = document.createElement('details');
            const detailsSummary = document.createElement('summary');
            detailsSummary.textContent = 'Show errors';
            details.appendChild(detailsSummary);

            const list = document.createElement('ul');
            validation.errors.forEach(error => {
                const item = document.createElement('li');
                item.textContent = error.row
                    ? `Row ${error.row}: ${error.message}`
                    : error.message;
                list.appendChild(item);
            });
            details.appendChild(list);
            if (errorCount > validation.errors.length) {
                const limit = document.createElement('p');
                limit.textContent =
                    `Showing the first ${validation.errors.length} errors.`;
                details.appendChild(limit);
            }
            summary.appendChild(details);
        }
    });

    renderCsvPreview(csvWizardPreview, validation.errors);
    updateCsvWizardNextButton();
}

async function validateCsvWizardImport(
    validateAccount = false,
    summaryId = 'csv-validation-summary'
) {
    if (!csvWizardFile || !csvWizardPreview) {
        throw new Error('Preview the CSV before validating it.');
    }
    validateCsvColumnMapping();
    if (validateAccount) validateCsvAccountMapping();

    const accountColumn = document.getElementById('csv-column-account').value;
    const selectedAccountRef = validateAccount ? csvWizardAccountRef : '';
    const template = {
        filename_pattern:
            document.getElementById('csv-filename-pattern').value.trim(),
        delimiter: document.getElementById('csv-delimiter').value
            || csvWizardPreview.delimiter,
        encoding: document.getElementById('csv-encoding').value,
        skip_rows: Number(document.getElementById('csv-skip-rows').value),
        date_format: document.getElementById('csv-date-format').value,
        decimal_separator:
            document.getElementById('csv-decimal-separator').value,
        currency: document.getElementById('csv-currency').value,
        columns: {
            date: document.getElementById('csv-column-date').value,
            description: document.getElementById('csv-column-description').value,
            account: accountColumn || null,
            balance: document.getElementById('csv-column-balance').value || null
        },
        amount: {
            column: document.getElementById('csv-column-amount').value,
            positive_is: document.getElementById('csv-positive-is').value
        },
        account: selectedAccountRef
    };
    const thousandsSeparator =
        document.getElementById('csv-thousands-separator').value;
    if (thousandsSeparator !== 'auto') {
        template.thousands_separator = thousandsSeparator;
    }

    const params = new URLSearchParams({
        filename: csvWizardFile.name,
        template_name: document.getElementById('csv-template-name').value.trim(),
        selected_account_ref: selectedAccountRef,
        template: JSON.stringify(template)
    });
    const response = await fetch(`/api/csv-validation?${params}`, {
        method: 'POST',
        headers: {'Content-Type': 'application/octet-stream'},
        body: csvWizardFile
    });
    if (!response.ok) {
        const message = await responseErrorMessage(
            response,
            'Unable to validate CSV.'
        );
        if (response.status >= 500) throw new Error(message);
        csvWizardValidation = {
            error_count: 1,
            errors: [{row: null, message, values: []}]
        };
        renderCsvValidation(csvWizardValidation, summaryId);
        return;
    }

    csvWizardValidation = await response.json();
    renderCsvValidation(csvWizardValidation, summaryId);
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

function setCsvDateFormat(value) {
    const select = document.getElementById('csv-date-format');
    select.querySelectorAll('[data-saved-date-format]').forEach(option => {
        option.remove();
    });

    const format = value || '%d/%m/%Y';
    if (!Array.from(select.options).some(option => option.value === format)) {
        const option = document.createElement('option');
        option.value = format;
        option.textContent = `Saved format (${format})`;
        option.dataset.savedDateFormat = 'true';
        select.appendChild(option);
    }
    select.value = format;
}

async function refreshCsvPreview() {
    if (!csvWizardFile) return;
    const previousColumns = csvWizardPreview ? {
        date: document.getElementById('csv-column-date').value,
        description: document.getElementById('csv-column-description').value,
        account: document.getElementById('csv-column-account').value,
        balance: document.getElementById('csv-column-balance').value,
        amount: document.getElementById('csv-column-amount').value
    } : {};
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

        csvWizardPreview = await response.json();
        if (!document.getElementById('csv-delimiter').value) {
            document.getElementById('csv-delimiter').value = csvWizardPreview.delimiter;
        }
        populateCsvColumnSelects(previousColumns);
        csvWizardValidation = null;
        document.getElementById('csv-validation-summary').replaceChildren();
        document.getElementById('csv-account-validation-summary').replaceChildren();
        renderCsvPreview(csvWizardPreview);
        document.getElementById('csv-import-error').hidden = true;
        return true;
    } catch (error) {
        showCsvImportError(error.message || 'Unable to preview CSV.');
        return false;
    }
}

async function loadCsvTemplate(name) {
    const template = csvWizardTemplates[name];
    if (!template) {
        document.getElementById('csv-template-name').value =
            csvWizardFile.name.replace(/\.csv$/i, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-');
        csvWizardAccountRef = '';
        populateCsvWizardOpeningBalanceFields();
        document.getElementById('csv-filename-pattern').value = '';
        populateCsvCurrencySelect('csv-currency');
        document.getElementById('csv-delimiter').value = '';
        document.getElementById('csv-encoding').value = 'utf-8-sig';
        document.getElementById('csv-skip-rows').value = '0';
        setCsvDateFormat('%d/%m/%Y');
        document.getElementById('csv-decimal-separator').value = '.';
        document.getElementById('csv-thousands-separator').value = 'auto';
        document.getElementById('csv-positive-is').value = 'income';
        populateCsvColumnSelects();
        renderCsvTemplateAccount();
        await refreshCsvPreview();
        return;
    }

    document.getElementById('csv-template-name').value = name;
    document.getElementById('csv-filename-pattern').value =
        csvWizardFilenamePatternsByAccountRef.get(template.account) || '';
    const mappedAccount = csvWizardAccounts.find(
        account => account.ref === template.account
    );
    populateCsvCurrencySelect(
        'csv-currency',
        template.currency || mappedAccount?.currency
    );
    document.getElementById('csv-delimiter').value = template.delimiter || ',';
    document.getElementById('csv-encoding').value = template.encoding || 'utf-8-sig';
    document.getElementById('csv-skip-rows').value = String(template.skip_rows || 0);
    setCsvDateFormat(template.date_format);
    document.getElementById('csv-decimal-separator').value =
        template.decimal_separator || '.';
    document.getElementById('csv-thousands-separator').value =
        template.thousands_separator === undefined
            ? 'auto'
            : template.thousands_separator;
    const columns = template.columns || {};
    const amount = template.amount || {};
    document.getElementById('csv-positive-is').value =
        amount.positive_is || 'income';
    csvWizardAccountRef = template.account || '';
    populateCsvWizardOpeningBalanceFields();
    renderCsvTemplateAccount();
    if (!await refreshCsvPreview()) return;
    populateCsvColumnSelects({
        date: columns.date,
        description: columns.description,
        account: columns.account,
        balance: columns.balance,
        amount: amount.column
    });

    let mappingError;
    try {
        validateCsvColumnMapping();
    } catch (error) {
        mappingError = error;
    }
    if (mappingError) {
        csvWizardValidation = {
            error_count: 1,
            errors: [{
                row: null,
                message: mappingError.message,
                values: []
            }]
        };
        renderCsvValidation(csvWizardValidation);
    } else {
        await validateCsvWizardImport();
    }
    setCsvWizardStep(3);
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
        const openingBalance = validateCsvWizardOpeningBalance();
        if (!csvWizardValidation || csvWizardValidation.error_count > 0) {
            throw new Error('Validate the CSV and fix all errors before uploading.');
        }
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
            balance: document.getElementById('csv-column-balance').value || null
        };
        const amount = {
            column: document.getElementById('csv-column-amount').value,
            positive_is: document.getElementById('csv-positive-is').value
        };
        const delimiter = document.getElementById('csv-delimiter').value
            || csvWizardPreview.delimiter;
        const template = {
            filename_pattern:
                document.getElementById('csv-filename-pattern').value.trim(),
            delimiter,
            encoding: document.getElementById('csv-encoding').value,
            skip_rows: Number(document.getElementById('csv-skip-rows').value),
            date_format: document.getElementById('csv-date-format').value.trim(),
            decimal_separator:
                document.getElementById('csv-decimal-separator').value,
            currency: document.getElementById('csv-currency').value,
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
            body: JSON.stringify({name, template, opening_balance: openingBalance})
        });
        if (!saveResponse.ok) {
            throw new Error(await responseErrorMessage(
                saveResponse,
                'Unable to save CSV template.'
            ));
        }
        const savedTemplate = {...template};
        delete savedTemplate.filename_pattern;
        csvWizardTemplates[name] = savedTemplate;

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
    editingAccountCsvTemplate = null;
    editingSureAccountId = null;
    editingAccountDeliveryMode = null;
    editingHasBankReportedBalance = false;
    document.getElementById("modal").style.display = "flex";
    document.getElementById("account-modal-title").innerText = "Add Account";
    document.getElementById("accountForm").reset();
    populateSureAccounts();
    updateDeliveryModeFields();
    updateOpeningBalanceFields();
    updateCsvAccountFields();
}

function updateDeliveryModeFields() {
    const form = document.getElementById("accountForm");
    const isSimplefin = form.elements.delivery_mode.value === "simplefin";
    const sureAccountField = document.getElementById("sure-account-field");
    const sureAccountControl = form.elements.sure_account_id;

    sureAccountField.hidden = isSimplefin;
    sureAccountControl.required = !isSimplefin;
    updateSimplefinBalancePrompt();
}

function updateOpeningBalanceFields() {
    const form = document.getElementById("accountForm");
    const amountInput = form.elements.opening_balance_amount;
    const dateInput = form.elements.opening_balance_date;
    const noOpeningBalance = form.elements.opening_balance_none.checked;
    if (noOpeningBalance) {
        amountInput.value = '';
        dateInput.value = '';
    }
    const hasAnyValue = Boolean(
        amountInput.value.trim() || dateInput.value
    );

    setOpeningBalanceDateMax(dateInput);
    amountInput.required = hasAnyValue && !noOpeningBalance;
    dateInput.required = hasAnyValue && !noOpeningBalance;
    amountInput.disabled = noOpeningBalance;
    dateInput.disabled = noOpeningBalance;
    updateSimplefinBalancePrompt();
}

function setOpeningBalanceDateMax(input) {
    const latestClosedDate = new Date();
    latestClosedDate.setDate(latestClosedDate.getDate() - 1);
    const year = latestClosedDate.getFullYear();
    const month = String(latestClosedDate.getMonth() + 1).padStart(2, '0');
    const day = String(latestClosedDate.getDate()).padStart(2, '0');
    input.max = `${year}-${month}-${day}`;
}

function updateSimplefinBalancePrompt() {
    const form = document.getElementById("accountForm");
    const prompt = document.getElementById("simplefin-balance-prompt");
    if (!form || !prompt) return;

    const formAccountRef = `${form.elements.bank_id.value || ''}:` +
        form.elements.account_id.value;
    const hasBankBalance = editingHasBankReportedBalance
        && formAccountRef === editingAccountRef;
    const amountInput = form.elements.opening_balance_amount;
    const dateInput = form.elements.opening_balance_date;
    const hasValidOpeningBalance = !form.elements.opening_balance_none.checked
        && amountInput.value.trim() !== ''
        && dateInput.value !== ''
        && amountInput.checkValidity()
        && dateInput.checkValidity();
    prompt.hidden = form.elements.delivery_mode.value !== "simplefin"
        || hasBankBalance
        || hasValidOpeningBalance;
}

function closeModal() {
    document.getElementById("modal").style.display = "none";
}

function updateCsvAccountFields() {
    const enabled = document.getElementById('csv-import-enabled').checked;
    const panel = document.getElementById('csv-template-editor-panel');
    const accountModal = document.getElementById('account-modal-content');
    panel.setAttribute('aria-hidden', String(!enabled));
    panel.inert = !enabled;
    accountModal.classList.toggle('csv-editor-open', enabled);

    const templateName = document.getElementById('csv-import-template').value.trim();
    const hasExistingTemplate = Boolean(
        enabled
        && editingAccountRef
        && editingAccountCsvTemplate
    );

    if (hasExistingTemplate) {
        csvTemplateSettingsLoad = loadCsvTemplateEditorSettings();
    } else {
        csvTemplateSettingsLoad = Promise.resolve();
        clearCsvTemplateEditorSettings();
    }
}

function setCsvEditorSelectValue(selectId, value) {
    const select = document.getElementById(selectId);
    select.querySelectorAll('[data-saved-option]').forEach(option => option.remove());
    const selectedValue = String(value ?? '');
    if (!Array.from(select.options).some(option => option.value === selectedValue)) {
        const option = document.createElement('option');
        option.value = selectedValue;
        option.textContent = `Saved value (${selectedValue})`;
        option.dataset.savedOption = 'true';
        select.appendChild(option);
    }
    select.value = selectedValue;
}

function clearCsvTemplateEditorSettings() {
    csvTemplateBeingEdited = null;
    setCsvEditorSelectValue('csv-editor-delimiter', ',');
    setCsvEditorSelectValue('csv-editor-encoding', 'utf-8-sig');
    document.getElementById('csv-editor-skip-rows').value = '0';
    setCsvEditorSelectValue('csv-editor-date-format', '%d/%m/%Y');
    setCsvEditorSelectValue('csv-editor-decimal-separator', '.');
    setCsvEditorSelectValue('csv-editor-thousands-separator', 'auto');
    setCsvEditorSelectValue('csv-editor-positive-is', 'income');
    document.getElementById('csv-editor-column-date').value = '';
    document.getElementById('csv-editor-column-description').value = '';
    document.getElementById('csv-editor-column-amount').value = '';
    document.getElementById('csv-editor-column-account').value = '';
    document.getElementById('csv-editor-column-balance').value = '';
    populateCsvCurrencySelect('csv-editor-currency');
    document.getElementById('csv-template-editor-error').hidden = true;
}

async function loadCsvTemplateEditorSettings() {
    const error = document.getElementById('csv-template-editor-error');
    error.hidden = true;
    error.textContent = '';
    csvTemplateBeingEdited = null;

    try {
        const templateName = editingAccountCsvTemplate;
        if (!editingAccountRef || !templateName) {
            throw new Error('Save the account and its CSV mapping before editing the template.');
        }

        const response = await fetch('/api/csv-templates');
        if (!response.ok) {
            throw new Error(await responseErrorMessage(
                response,
                'Unable to load CSV templates.'
            ));
        }
        const result = await response.json();
        csvTemplateBeingEdited = result.templates?.[templateName];
        if (!csvTemplateBeingEdited) {
            throw new Error(`CSV template '${templateName}' was not found.`);
        }

        const template = csvTemplateBeingEdited;
        const columns = template.columns || {};
        const amount = template.amount || {};
        const linkedAccount = (allSureAccounts || []).find(
            account => String(account.id) === String(editingSureAccountId)
        );
        populateCsvCurrencySelect(
            'csv-editor-currency',
            template.currency || linkedAccount?.currency
        );
        setCsvEditorSelectValue('csv-editor-delimiter', template.delimiter || ',');
        setCsvEditorSelectValue('csv-editor-encoding', template.encoding || 'utf-8-sig');
        document.getElementById('csv-editor-skip-rows').value =
            String(template.skip_rows || 0);
        setCsvEditorSelectValue(
            'csv-editor-date-format',
            template.date_format || '%d/%m/%Y'
        );
        setCsvEditorSelectValue(
            'csv-editor-decimal-separator',
            template.decimal_separator || '.'
        );
        setCsvEditorSelectValue(
            'csv-editor-thousands-separator',
            template.thousands_separator === undefined
                ? 'auto'
                : template.thousands_separator
        );
        document.getElementById('csv-editor-column-date').value =
            columns.date || '';
        document.getElementById('csv-editor-column-description').value =
            columns.description || '';
        document.getElementById('csv-editor-column-amount').value =
            amount.column || '';
        setCsvEditorSelectValue(
            'csv-editor-positive-is',
            amount.positive_is || 'income'
        );
        document.getElementById('csv-editor-column-account').value =
            columns.account || '';
        document.getElementById('csv-editor-column-balance').value =
            columns.balance || '';
    } catch (editorError) {
        error.textContent = editorError.message || 'Unable to open CSV template editor.';
        error.hidden = false;
    }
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
    editingSureAccountId = account.sure_account_id;
    editingAccountCsvTemplate = account.csv_import?.template || null;
    editingAccountDeliveryMode = account.delivery_mode || "push";

    const form = document.getElementById("accountForm");
    populateSureAccounts(account.sure_account_id);
    form.bank_name.value = account.bank_name || "";
    form.bank_id.value = account.bank_id || "";
    form.account_name.value = account.account_name || "";
    form.account_id.value = account.account_id || "";
    form.delivery_mode.value = account.delivery_mode || "push";
    editingHasBankReportedBalance = Boolean(
        account.has_bank_reported_balance
    );
    if (account.opening_balance === "none") {
        form.opening_balance_amount.value = "";
        form.opening_balance_date.value = "";
        form.elements.opening_balance_none.checked = false;
    } else {
        form.opening_balance_amount.value = account.opening_balance.amount;
        form.opening_balance_date.value = account.opening_balance.date;
        form.elements.opening_balance_none.checked = false;
    }
    updateOpeningBalanceFields();
    form.notes.value = account.notes || "";
    form.csv_import_template.value = account.csv_import?.template || "";
    form.csv_import_filename_pattern.value =
        account.csv_import?.filename_pattern || "";
    form.elements.csv_import_enabled.checked = Boolean(account.csv_import);
    updateDeliveryModeFields();
    updateCsvAccountFields();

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
