const pollingInterval = 3000
let editingAccountRef = null;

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
