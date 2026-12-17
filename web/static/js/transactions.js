(() => {
    const tableBody = document.querySelector('.transactions-table tbody');
    const detailsTemplate = document.getElementById('transaction-details-template');
    const searchForm = document.querySelector('.transactions-toolbar');
    const searchInput = document.getElementById('transactions-search');
    if (!tableBody || !detailsTemplate || !window.AppSidePanel) return;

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

    function setField(content, name, value) {
        const field = content.querySelector(`[data-detail-field="${name}"]`);
        if (field) field.textContent = value || '-';
    }

    function showDetails(row) {
        const fragment = detailsTemplate.content.cloneNode(true);
        const content = fragment.querySelector('.transaction-details-content');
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

        Object.entries(fields).forEach(([name, value]) => {
            setField(content, name, value);
        });

        const amount = Number(row.dataset.amount);
        const type = Number.isFinite(amount) && amount !== 0
            ? amount > 0 ? 'Income' : 'Expense'
            : '-';
        const typeField = content.querySelector('[data-detail-field="type"]');
        typeField.textContent = type;
        typeField.classList.toggle('transaction-type-income', type === 'Income');
        typeField.classList.toggle('transaction-type-expense', type === 'Expense');

        const payee = content.querySelector('[data-detail-field="payee"]');
        const payeeValue = row.dataset.payee;
        payee.textContent = payeeValue;
        payee.hidden = !payeeValue || payeeValue === row.dataset.description;

        const status = row.dataset.status;
        const statusBadge = content.querySelector('[data-detail-status]');
        statusBadge.textContent = statusLabels[status] || statusLabels.unknown;
        statusBadge.className = `app-badge transaction-status status-${statusLabels[status] ? status : 'unknown'}`;

        window.AppSidePanel.open({
            title: 'Transaction details',
            content: fragment,
            trigger: row,
        });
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

})();
