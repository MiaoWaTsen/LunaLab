/**
 * The lobby, drawn by hand as it arrives.
 *
 *   - The headline is written out line by line, left to right, as if with a
 *     pen; the pitch and the buttons settle in as the pen reaches the end.
 *   - Each drawing further down sketches itself, stroke by stroke, the first
 *     time it scrolls into view.
 *
 * None of it runs for prefers-reduced-motion: the inline script in
 * index.html's <head> then never adds .lobby-writing, and the page is still.
 * The headline is revealed with a mask over the text, never by splitting it
 * into spans, so i18n.js keeps translating it as one piece.
 */
(() => {
    'use strict';

    const root = document.documentElement;
    const EASE = 'cubic-bezier(0.22, 1, 0.36, 1)';
    const PEN_SPEED = 1.15;      // px of headline per millisecond
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced || !('animate' in Element.prototype)) {
        root.classList.remove('lobby-writing');
        return;
    }

    const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

    // -----------------------------------------------------------------------
    // The headline
    // -----------------------------------------------------------------------

    /** The headline's lines, as boxes relative to the element itself. */
    function lineBoxes(element) {
        const range = document.createRange();
        range.selectNodeContents(element);
        const origin = element.getBoundingClientRect();
        const lines = [];
        for (const rect of range.getClientRects()) {
            if (!rect.width) continue;
            const last = lines[lines.length - 1];
            if (last && Math.abs(last.top - rect.top) < rect.height / 2) {
                last.left = Math.min(last.left, rect.left);
                last.right = Math.max(last.right, rect.right);
                last.bottom = Math.max(last.bottom, rect.bottom);
            } else {
                lines.push({ left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom });
            }
        }
        return lines.map((line) => ({
            x: line.left - origin.left,
            y: line.top - origin.top,
            w: line.right - line.left,
            h: line.bottom - line.top,
        }));
    }

    /**
     * One mask layer per line, each a band with a soft right edge (the pen's
     * nib); the bands widen in turn, so line two starts when line one ends.
     */
    function writeOut(title) {
        const fontSize = parseFloat(getComputedStyle(title).fontSize);
        const pad = fontSize * 0.18;            // Caveat's loops reach past the line box
        const nib = Math.round(fontSize * 0.5); // width of the soft edge
        // Bands meet halfway between lines (the line boxes overlap at this
        // line-height), so line two does not peek out while line one is written
        const boxes = lineBoxes(title);
        const centre = (line) => line.y + line.h / 2;
        const lines = boxes.map((line, i) => {
            const top = i === 0 ? line.y - pad : (centre(boxes[i - 1]) + centre(line)) / 2;
            const bottom = i === boxes.length - 1 ? line.y + line.h + pad : (centre(line) + centre(boxes[i + 1])) / 2;
            return { x: line.x - pad, y: top, w: line.w + 2 * pad + nib, h: bottom - top };
        });
        if (!lines.length) return Promise.resolve(0);

        const band = `linear-gradient(90deg, #000 calc(100% - ${nib}px), transparent)`;
        const sizes = (filled) => lines.map((line, i) => `${i < filled ? line.w : 0}px ${line.h}px`).join(', ');
        Object.assign(title.style, {
            maskImage: lines.map(() => band).join(', '),
            maskRepeat: 'no-repeat',
            maskPosition: lines.map((line) => `${line.x}px ${line.y}px`).join(', '),
            maskSize: sizes(0),
        });
        title.style.webkitMaskImage = title.style.maskImage;
        title.style.webkitMaskRepeat = 'no-repeat';
        title.style.webkitMaskPosition = title.style.maskPosition;

        // A keyframe where each line is done; linear in between, so the pen
        // moves at one speed and a short line takes less time than a long one
        const total = lines.reduce((sum, line) => sum + line.w, 0);
        let done = 0;
        const frames = lines.map((line, i) => {
            const frame = { offset: done / total, maskSize: sizes(i), webkitMaskSize: sizes(i) };
            done += line.w;
            return frame;
        });
        frames.push({ offset: 1, maskSize: sizes(lines.length), webkitMaskSize: sizes(lines.length) });

        const duration = Math.min(1900, Math.max(800, total / PEN_SPEED));
        const animation = title.animate(frames, { duration, delay: 120, easing: 'linear', fill: 'both' });
        return animation.finished.then(() => {
            animation.cancel();
            for (const property of ['maskImage', 'maskRepeat', 'maskPosition', 'maskSize',
                                    'webkitMaskImage', 'webkitMaskRepeat', 'webkitMaskPosition']) {
                title.style[property] = '';
            }
        }).then(() => duration);
    }

    async function arrive() {
        const title = document.querySelector('.lobby-intro__title');
        if (!title || !root.classList.contains('lobby-writing')) return;
        // Measure the lines in the handwriting font and the reader's language,
        // not in the fallback a moment before they arrive; give up waiting
        // after a while rather than keep the headline hidden
        const fontsIn = document.fonts
            ? document.fonts.load(`700 ${getComputedStyle(title).fontSize} Caveat, "LXGW WenKai TC"`, title.textContent)
            : Promise.resolve();
        const translated = window.LunaI18n ? window.LunaI18n.ready : Promise.resolve();
        await Promise.race([Promise.all([fontsIn, translated]).catch(() => {}), wait(2000)]);

        const rest = document.querySelectorAll('.lobby-intro__pitch, .lobby-intro__actions');
        const writing = writeOut(title);
        // The pitch and the buttons settle in as the pen nears the end
        const settled = writing.then(() => Promise.all(Array.from(rest, (element, i) =>
            element.animate(
                [{ opacity: 0, transform: 'translateY(10px)' }, { opacity: 1, transform: 'none' }],
                { duration: 650, delay: i * 120, easing: EASE, fill: 'backwards' },
            ).finished,
        )));
        // Hand the headline back to the stylesheet as soon as it is written,
        // and let the pitch go from .lobby-writing's hidden state to its own
        writing.then(() => root.classList.remove('lobby-writing'));
        await settled;
    }

    // -----------------------------------------------------------------------
    // The drawings
    // -----------------------------------------------------------------------

    const SHAPES = 'path, line, rect, circle, ellipse, polyline, polygon';
    let serial = 0;

    /** The drawing behind an <img>, as inline SVG with its ids made unique. */
    async function inlineDrawing(img) {
        const response = await fetch(img.currentSrc || img.src);
        if (!response.ok) return null;
        const doc = new DOMParser().parseFromString(await response.text(), 'image/svg+xml');
        const svg = doc.documentElement;
        if (svg.nodeName !== 'svg' || doc.querySelector('parsererror')) return null;
        // Every drawing has its own #hand filter: keep them apart
        const prefix = `drawing${++serial}-`;
        for (const element of svg.querySelectorAll('[id]')) element.id = prefix + element.id;
        for (const element of svg.querySelectorAll('*')) {
            for (const name of ['filter', 'clip-path', 'mask', 'fill', 'stroke']) {
                const value = element.getAttribute(name);
                if (value && value.includes('url(#')) element.setAttribute(name, value.replaceAll('url(#', `url(#${prefix}`));
            }
        }
        // Decorative, as the <img alt=""> was
        svg.removeAttribute('role');
        svg.setAttribute('aria-hidden', 'true');
        svg.setAttribute('focusable', 'false');
        svg.setAttribute('class', img.className);
        svg.style.cssText = 'display:block;width:100%;height:auto';
        return document.importNode(svg, true);
    }

    const hasStroke = (element) => {
        const stroke = element.getAttribute('stroke');
        return stroke && stroke !== 'none';
    };
    const hasFill = (element) => element.getAttribute('fill') !== 'none';

    /** Hide every shape, ready to be drawn. */
    function blank(svg) {
        for (const shape of svg.querySelectorAll(SHAPES)) {
            if (shape.closest('defs')) continue;
            if (hasStroke(shape)) {
                const length = shape.getTotalLength();
                shape.style.strokeDasharray = `${length}`;
                shape.style.strokeDashoffset = `${length}`;
                if (hasFill(shape)) shape.style.fillOpacity = '0';
            } else {
                shape.style.opacity = '0';
            }
        }
    }

    /** Lines drawn with the pen, filled shapes inked in, in the order drawn. */
    function sketch(svg) {
        const shapes = Array.from(svg.querySelectorAll(SHAPES)).filter((shape) => !shape.closest('defs'));
        const step = Math.min(60, 1500 / Math.max(shapes.length, 1));
        const runs = shapes.map((shape, i) => {
            const delay = i * step;
            const parts = [];
            if (hasStroke(shape)) {
                const length = parseFloat(shape.style.strokeDasharray) || shape.getTotalLength();
                const duration = Math.min(700, Math.max(260, length * 1.1));
                parts.push(shape.animate(
                    [{ strokeDashoffset: length }, { strokeDashoffset: 0 }],
                    { duration, delay, easing: EASE, fill: 'forwards' },
                ));
                if (hasFill(shape)) {
                    parts.push(shape.animate(
                        [{ fillOpacity: 0 }, { fillOpacity: 1 }],
                        { duration: 320, delay: delay + duration * 0.6, easing: EASE, fill: 'forwards' },
                    ));
                }
            } else {
                shape.style.transformBox = 'fill-box';
                shape.style.transformOrigin = 'center';
                parts.push(shape.animate(
                    [{ opacity: 0, transform: 'scale(0.9)' }, { opacity: 1, transform: 'none' }],
                    { duration: 280, delay, easing: EASE, fill: 'forwards' },
                ));
            }
            return Promise.all(parts.map((part) => part.finished)).then(() => {
                parts.forEach((part) => part.cancel());
                shape.removeAttribute('style');
            });
        });
        return Promise.all(runs);
    }

    function drawOnSight() {
        const images = document.querySelectorAll('.chapter__drawing img, .stop__thumb');
        if (!images.length || !('IntersectionObserver' in window)) return;
        const watcher = new IntersectionObserver((entries) => {
            for (const entry of entries) {
                if (!entry.isIntersecting) continue;
                watcher.unobserve(entry.target);
                sketch(entry.target);
            }
        }, { threshold: 0.3 });
        for (const img of images) {
            inlineDrawing(img).then((svg) => {
                if (!svg) return;
                img.replaceWith(svg);
                blank(svg);
                watcher.observe(svg);
            }).catch(() => { /* the <img> stays: still, but there */ });
        }
    }

    arrive();
    drawOnSight();
})();
