/*
 * Page titles drop in letter by letter, like small rocks landing.
 *
 * Every page but the lobby has one `.page-header__title`.  A head script
 * adds `title-drop-pending` to <html> (only when motion is allowed) so the
 * title, and the content below it, stay hidden until the title is split;
 * this script removes it.  The content then follows the title in, so the
 * page reads top to bottom: title, subtitle, content.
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

    const DROP_MS = 440;      // one letter's fall and settle
    const STAGGER_MS = 24;    // between letters, for short titles
    const SPREAD_MS = 260;    // the last letter starts no later than this
    const FOLLOW_MS = 200;    // the content below starts this long after the title
    const FOLLOW_PLAY_MS = 500; // its fade, as in styles.css (.title-drop-follow)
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

    /** What comes after the header: its later siblings, or the <main> after an intro. */
    function followers(title) {
        const header = title.closest('.page-header');
        if (!header) return [];
        const after = [];
        for (let el = header.nextElementSibling; el; el = el.nextElementSibling) {
            if (el.tagName !== 'SCRIPT') after.push(el);
            if (header.classList.contains('intro')) break;   // just the <main> that follows
        }
        return after;
    }

    function follow(title) {
        for (const el of followers(title)) {
            el.style.animationDelay = `${FOLLOW_MS}ms`;
            el.classList.add('title-drop-follow');
        }
        // The class goes once it has played: a transform left on <main> would
        // pin fixed-position dialogs inside it.  A timer, not animationend:
        // a hidden block (display: none) never plays, so never ends
        setTimeout(() => {
            for (const el of document.querySelectorAll('.title-drop-follow')) {
                el.classList.remove('title-drop-follow');
                el.style.animationDelay = '';
            }
        }, FOLLOW_MS + FOLLOW_PLAY_MS + 50);
    }

    async function drop() {
        const title = document.querySelector('.page-header__title');
        if (!title || !root.classList.contains('title-drop-pending')) {
            reveal();
            return;
        }
        // Start almost at once: an English title only waits briefly for the
        // web font (it falls in the fallback font otherwise); a translated
        // one waits a little longer for its translation, which is usually
        // cached and ready at once
        const wait = ms => new Promise(r => setTimeout(r, ms));
        const english = !window.LunaI18n || window.LunaI18n.language === 'en';
        const atMost = (promise, ms) => Promise.race([promise, wait(ms)]);
        await Promise.all([
            atMost(document.fonts?.ready, 300),
            english ? null : atMost(window.LunaI18n.ready, 800),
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
            subtitle.style.animationDelay = `${Math.round(total * 0.4)}ms`;
            subtitle.classList.add('title-drop-sub');
        }
        follow(title);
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
