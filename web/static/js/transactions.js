(() => {
    const tableBody = document.getElementById('transactions-tbody');
    if (!tableBody) return;

    const rows = [...tableBody.querySelectorAll('[data-transaction-row]')];
    const searchInput = document.getElementById('transactions-search');
    const statusFilter = document.getElementById('transactions-status-filter');
    const modeFilter = document.getElementById('transactions-mode-filter');
    const emptyState = document.getElementById('transactions-empty-state');
    const visibleCount = document.getElementById('transactions-visible-count');

    function filterTransactions() {
        const searchTerm = searchInput.value.trim().toLocaleLowerCase();
        const selectedStatus = statusFilter.value;
        const selectedMode = modeFilter.value;
        let visibleRows = 0;

        rows.forEach(row => {
            const matchesSearch = row.textContent.toLocaleLowerCase().includes(searchTerm);
            const matchesStatus = selectedStatus === 'all' || row.dataset.status === selectedStatus;
            const matchesMode = selectedMode === 'all' || row.dataset.mode === selectedMode;
            row.hidden = !(matchesSearch && matchesStatus && matchesMode);
            if (!row.hidden) visibleRows += 1;
        });

        emptyState.hidden = visibleRows > 0;
        visibleCount.textContent = String(visibleRows);
    }

    searchInput.addEventListener('input', filterTransactions);
    statusFilter.addEventListener('change', filterTransactions);
    modeFilter.addEventListener('change', filterTransactions);
})();
