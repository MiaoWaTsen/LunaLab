/*
 * Page titles drop in letter by letter, like small rocks landing.
 *
 * Every page but the lobby has one `.page-header__title`.  A head script
 * adds `title-drop-pending` to <html> (only when motion is allowed) so the
 * title stays hidden until it is split; this script removes it.
 *
 * i18n: the split waits for the translation, and the title carries
 * translate="no" while it is in pieces so the translator leaves the single
 * letters alone.  Afterwards the original text nodes go back, so switching
 * language later still works.  If a page script rewrites the title
 * mid-drop (experiment.html does, for a saved experiment), its text wins.
 */
(function () {
    const root = document.documentElement;
    const reveal = () => root.classList.remove('title-drop-pending');

    const DROP_MS = 560;      // one letter's fall and settle
    const STAGGER_MS = 38;    // between letters, for short titles
    const SPREAD_MS = 700;    // the last letter starts no later than this
    const CJK = /[　-鿿＀-￯]/;

    function split(title, text) {
        const chars = Array.from(text);
        const visible = chars.filter(c => c.trim()).length || 1;
        const step = Math.min(STAGGER_MS, SPREAD_MS / visible);
        const frag = document.createDocumentFragment();
        let index = 0;
        // Words stay unbroken; Chinese has no spaces, so it may break anywhere
        for (const word of text.split(/(\s+)/)) {
            if (!word) continue;
            if (!word.trim()) { frag.appendChild(document.createTextNode(' ')); continue; }
            const holder = CJK.test(word) ? frag : frag.appendChild(document.createElement('span'));
            if (holder !== frag) holder.className = 'title-drop__word';
            for (const c of Array.from(word)) {
                const span = document.createElement('span');
                span.className = 'title-drop__char';
                span.textContent = c;
                span.style.animationDelay = `${Math.round(index * step)}ms`;
                // A small tilt each, so the letters land like thrown stones
                span.style.setProperty('--tilt', `${(Math.random() * 16 - 8).toFixed(1)}deg`);
                holder.appendChild(span);
                index += 1;
            }
        }
        return { frag, total: Math.round((index - 1) * step) + DROP_MS };
    }

    async function drop() {
        const title = document.querySelector('.page-header__title');
        if (!title || title.closest('.intro') || !root.classList.contains('title-drop-pending')) {
            reveal();
            return;
        }
        const wait = ms => new Promise(r => setTimeout(r, ms));
        await Promise.race([
            Promise.all([window.LunaI18n?.ready, document.fonts?.ready].filter(Boolean)),
            wait(1500),
        ]);

        const text = title.textContent.replace(/\s+/g, ' ').trim();
        if (!text) { reveal(); return; }
        const saved = Array.from(title.childNodes);
        const { frag, total } = split(title, text);

        let done = false;
        const watcher = new MutationObserver(() => finish(false));
        function finish(restore) {
            if (done) return;
            done = true;
            watcher.disconnect();
            if (restore) title.replaceChildren(...saved);
            title.classList.remove('title-drop');
            title.removeAttribute('aria-label');
            title.removeAttribute('translate');
            if (!restore) {
                // A page script wrote new text while the translator was told
                // to skip it: hand the same nodes back so it notices
                title.replaceChildren(...Array.from(title.childNodes));
            }
            document.removeEventListener('lunalab:languagechange', onLanguage);
        }
        const onLanguage = () => finish(true);

        title.setAttribute('translate', 'no');
        title.setAttribute('aria-label', text);
        title.classList.add('title-drop');
        title.replaceChildren(frag);
        const subtitle = document.querySelector('.page-header__subtitle');
        if (subtitle) {
            subtitle.style.animationDelay = `${Math.round(total * 0.7)}ms`;
            subtitle.classList.add('title-drop-sub');
        }
        reveal();

        watcher.observe(title, { childList: true, characterData: true, subtree: true });
        document.addEventListener('lunalab:languagechange', onLanguage);
        setTimeout(() => finish(true), total + 80);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', drop);
    } else {
        drop();
    }
})();
