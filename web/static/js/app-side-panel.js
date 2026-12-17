(() => {
    const panel = document.getElementById('app-side-panel');
    const backdrop = document.getElementById('app-side-panel-backdrop');
    const title = document.getElementById('app-side-panel-title');
    const content = document.getElementById('app-side-panel-content');
    const closeButton = document.getElementById('app-side-panel-close');
    if (!panel || !backdrop || !title || !content || !closeButton) return;

    let activeTrigger = null;

    function open({title: panelTitle = 'Details', content: panelContent = '', trigger = document.activeElement} = {}) {
        if (typeof panelTitle !== 'string') {
            throw new TypeError('Side panel title must be a string');
        }
        if (typeof panelContent !== 'string' && !(panelContent instanceof Node)) {
            throw new TypeError('Side panel content must be a string or DOM node');
        }

        title.textContent = panelTitle;
        content.replaceChildren();
        if (typeof panelContent === 'string') {
            content.textContent = panelContent;
        } else {
            content.appendChild(panelContent);
        }
        activeTrigger = trigger instanceof HTMLElement ? trigger : null;
        backdrop.classList.add('is-open');
        backdrop.setAttribute('aria-hidden', 'false');
        panel.classList.add('is-open');
        panel.inert = false;
        panel.setAttribute('aria-hidden', 'false');
        document.body.classList.add('app-side-panel-open');
        closeButton.focus();
    }

    function close() {
        if (!panel.classList.contains('is-open')) return;

        panel.classList.remove('is-open');
        panel.setAttribute('aria-hidden', 'true');
        panel.inert = true;
        backdrop.classList.remove('is-open');
        backdrop.setAttribute('aria-hidden', 'true');
        document.body.classList.remove('app-side-panel-open');
        if (activeTrigger?.isConnected) activeTrigger.focus();
        activeTrigger = null;
    }

    closeButton.addEventListener('click', close);
    backdrop.addEventListener('click', close);

    document.addEventListener('keydown', event => {
        if (!panel.classList.contains('is-open')) return;

        if (event.key === 'Escape') {
            event.preventDefault();
            close();
            return;
        }
        if (event.key !== 'Tab') return;

        const focusable = [...panel.querySelectorAll(
            'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        )].filter(element => !element.hidden);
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

    window.AppSidePanel = {open, close};
})();
