(() => {
    const tableBody = document.querySelector('.transactions-table tbody');
    const panel = document.getElementById('transaction-details-panel');
    const backdrop = document.getElementById('transaction-details-backdrop');
    const closeButton = document.getElementById('transaction-details-close');
    const searchForm = document.querySelector('.transactions-toolbar');
    const searchInput = document.getElementById('transactions-search');
    if (!tableBody || !panel || !backdrop || !closeButton) return;

    if (searchForm && searchInput) {
        let searchTimeout;
        searchInput.addEventListener('input', () => {
            window.clearTimeout(searchTimeout);
            searchTimeout = window.setTimeout(() => {
                searchForm.requestSubmit();
            }, 500);
        });
    }

    function formatTransactionAmounts() {
        const numericPartTypes = new Set(['integer', 'group', 'decimal', 'fraction']);

        tableBody.querySelectorAll('[data-transaction-row]').forEach(row => {
            const amountElement = row.querySelector('.transaction-amount');
            const formattedAmount = row.dataset.formattedAmount;
            const currency = (row.dataset.currency || '').toUpperCase();
            if (!amountElement || !formattedAmount) return;

            if (!/^[A-Z]{3}$/.test(currency)) {
                amountElement.textContent = currency
                    ? `${currency} ${formattedAmount}`
                    : formattedAmount;
                return;
            }

            const isNegative = formattedAmount.startsWith('-');
            const formatter = new Intl.NumberFormat('en-US', {
                style: 'currency',
                currency,
                currencyDisplay: 'symbol',
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
            });
            const parts = formatter.formatToParts(isNegative ? -1 : 1);
            const firstNumericIndex = parts.findIndex(part => part.type === 'integer');
            let lastNumericIndex = firstNumericIndex;
            parts.forEach((part, index) => {
                if (numericPartTypes.has(part.type)) lastNumericIndex = index;
            });

            const number = isNegative ? formattedAmount.slice(1) : formattedAmount;
            const prefix = parts.slice(0, firstNumericIndex).map(part => part.value).join('');
            const suffix = parts.slice(lastNumericIndex + 1).map(part => part.value).join('');
            amountElement.textContent = `${prefix}${number}${suffix}`;
        });
    }

    formatTransactionAmounts();

    const statusLabels = {
        sent: 'Sent',
        failed: 'Failed',
        duplicate: 'Duplicate',
        pending: 'Pending',
        available: 'Available',
        unknown: 'Not recorded',
    };
    let activeTrigger = null;

    function setField(name, value) {
        const field = panel.querySelector(`[data-detail-field="${name}"]`);
        if (field) field.textContent = value || '-';
    }

    function showDetails(row) {
        const fields = {
            description: row.dataset.description,
            amount: row.dataset.formattedAmount,
            currency: row.dataset.currency,
            date: row.dataset.date,
            account: row.dataset.account,
            pending: row.dataset.pending,
            source: row.dataset.source,
            sourceTransactionId: row.dataset.sourceTransactionId,
            createdAt: row.dataset.createdAt,
            recordId: row.dataset.recordId,
            accountRef: row.dataset.detailAccountRef,
            fingerprint: row.dataset.fingerprint,
            deliveryMode: row.dataset.deliveryMode === 'push'
                ? 'Push'
                : row.dataset.deliveryMode === 'simplefin'
                    ? 'SimpleFIN'
                    : row.dataset.deliveryMode,
            externalId: row.dataset.externalId,
            lastAttempt: row.dataset.lastAttempt,
            message: row.dataset.message,
        };

        Object.entries(fields).forEach(([name, value]) => setField(name, value));

        const amount = Number(row.dataset.amount);
        const type = Number.isFinite(amount) && amount !== 0
            ? amount > 0 ? 'Income' : 'Expense'
            : '-';
        const typeField = panel.querySelector('[data-detail-field="type"]');
        typeField.textContent = type;
        typeField.classList.toggle('transaction-type-income', type === 'Income');
        typeField.classList.toggle('transaction-type-expense', type === 'Expense');

        const payee = panel.querySelector('[data-detail-field="payee"]');
        const payeeValue = row.dataset.payee;
        payee.textContent = payeeValue;
        payee.hidden = !payeeValue || payeeValue === row.dataset.description;

        const status = row.dataset.status;
        const statusBadge = panel.querySelector('[data-detail-status]');
        statusBadge.textContent = statusLabels[status] || statusLabels.unknown;
        statusBadge.className = `transaction-status status-${statusLabels[status] ? status : 'unknown'}`;

        activeTrigger = row;
        backdrop.classList.add('is-open');
        backdrop.setAttribute('aria-hidden', 'false');
        panel.classList.add('is-open');
        panel.removeAttribute('inert');
        panel.setAttribute('aria-hidden', 'false');
        document.body.classList.add('transaction-details-open');
        closeButton.focus();
    }

    function closeDetails() {
        if (!panel.classList.contains('is-open')) return;

        panel.classList.remove('is-open');
        panel.setAttribute('aria-hidden', 'true');
        panel.setAttribute('inert', '');
        backdrop.classList.remove('is-open');
        backdrop.setAttribute('aria-hidden', 'true');
        document.body.classList.remove('transaction-details-open');
        if (activeTrigger) activeTrigger.focus();
    }

    tableBody.addEventListener('click', event => {
        const row = event.target.closest('[data-transaction-row]');
        if (row) showDetails(row);
    });

    tableBody.addEventListener('keydown', event => {
        const row = event.target.closest('[data-transaction-row]');
        if (!row || (event.key !== 'Enter' && event.key !== ' ')) return;
        event.preventDefault();
        showDetails(row);
    });

    closeButton.addEventListener('click', closeDetails);
    backdrop.addEventListener('click', closeDetails);

    document.addEventListener('keydown', event => {
        if (!panel.classList.contains('is-open')) return;

        if (event.key === 'Escape') {
            event.preventDefault();
            closeDetails();
            return;
        }

        if (event.key !== 'Tab') return;

        const focusable = [...panel.querySelectorAll(
            'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        )];
        if (!focusable.length) {
            event.preventDefault();
            closeButton.focus();
            return;
        }

        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    });
})();
