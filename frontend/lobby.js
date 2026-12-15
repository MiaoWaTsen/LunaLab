/**
 * The lobby, drawn by hand as it arrives.
 *
 *   - A rock falls out of the night sky and hits the far ridge of the
 *     background: a flash, a ring of dust, debris.  Then the headline is
 *     written out line by line, left to right, as if with a pen; the pitch
 *     and the buttons settle in as the pen reaches the end.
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
    // The impact
    // -----------------------------------------------------------------------

    const SVG_NS = 'http://www.w3.org/2000/svg';
    const svgEl = (name, attrs) => {
        const element = document.createElementNS(SVG_NS, name);
        for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
        return element;
    };

    /**
     * The far ridge of the background (scripts/build_background.py) as
     * [x, y] points in the drawing's own 1600 x 1000 units, read from the
     * file itself so the rock lands on the hills whatever they look like.
     */
    async function farRidge() {
        const response = await fetch('/static/background.svg?v=1');
        if (!response.ok) return null;
        const doc = new DOMParser().parseFromString(await response.text(), 'image/svg+xml');
        const path = doc.querySelector('path[fill="url(#far)"]');
        if (!path) return null;
        const points = Array.from(path.getAttribute('d').matchAll(/L(-?[\d.]+) (-?[\d.]+)/g), (m) => [+m[1], +m[2]]);
        // Drop the two corners that close the shape down to the bottom
        return points.filter(([, y]) => y < 1000);
    }

    /** Where on screen the rock should land: on the ridge, in the clear. */
    function landingPoint(ridge) {
        const vw = window.innerWidth;
        const vh = window.innerHeight;
        // body::before draws the background as "center bottom / cover"
        const scale = Math.max(vw / 1600, vh / 1000);
        const ox = (vw - 1600 * scale) / 2;
        const oy = vh - 1000 * scale;
        const ridgeAt = (sx) => {
            for (let i = 1; i < ridge.length; i++) {
                const [x0, y0] = ridge[i - 1];
                const [x1, y1] = ridge[i];
                if (sx >= x0 && sx <= x1) return y0 + (y1 - y0) * ((sx - x0) / (x1 - x0 || 1));
            }
            return null;
        };
        const covered = Array.from(document.querySelectorAll('.lobby-photo, .navbar, main'), (element) => element.getBoundingClientRect());
        for (const fraction of [0.5, 0.44, 0.58, 0.38, 0.66, 0.3]) {
            const x = vw * fraction;
            const sy = ridgeAt((x - ox) / scale);
            if (sy === null) continue;
            const y = oy + sy * scale;
            const hidden = covered.some((r) => x > r.left - 30 && x < r.right + 30 && y > r.top - 30 && y < r.bottom + 30);
            if (!hidden && y > 0 && y < vh) return { x, y };
        }
        return null;     // every spot is behind the panel: no impact, just the writing
    }

    /**
     * The rock: it streaks in from the upper left, accelerating, and hits.
     * Resolves at the moment of impact; the flash and dust play on and
     * tidy themselves away.
     */
    async function strike() {
        const ridge = await farRidge().catch(() => null);
        const hit = ridge && landingPoint(ridge);
        if (!hit) return;

        // Above the background (body::before), below the page itself
        const stage = svgEl('svg', { class: 'lobby-impact', 'aria-hidden': 'true', focusable: 'false' });
        const angle = 27;                                   // degrees below the horizontal
        const run = Math.min(window.innerWidth * 0.55, 760);
        const rad = (angle * Math.PI) / 180;
        const from = { x: hit.x - run * Math.cos(rad), y: hit.y - run * Math.sin(rad) };
        stage.innerHTML = `
            <defs>
                <linearGradient id="impact-trail" gradientUnits="userSpaceOnUse" x1="-150" y1="0" x2="0" y2="0">
                    <stop offset="0" stop-color="#ffd7ad" stop-opacity="0"/>
                    <stop offset="0.7" stop-color="#ffc58c" stop-opacity="0.55"/>
                    <stop offset="1" stop-color="#ffffff" stop-opacity="1"/>
                </linearGradient>
                <radialGradient id="impact-flash">
                    <stop offset="0" stop-color="#ffffff"/>
                    <stop offset="0.25" stop-color="#ffe2c2"/>
                    <stop offset="0.6" stop-color="#f07d2a" stop-opacity="0.55"/>
                    <stop offset="1" stop-color="#f07d2a" stop-opacity="0"/>
                </radialGradient>
                <filter id="impact-glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="2.4"/></filter>
            </defs>`;
        const rock = svgEl('g', {});
        rock.append(
            svgEl('line', { x1: -150, y1: 0, x2: 0, y2: 0, stroke: 'url(#impact-trail)', 'stroke-width': 3, 'stroke-linecap': 'round' }),
            svgEl('circle', { r: 6, fill: '#ffc58c', opacity: 0.6, filter: 'url(#impact-glow)' }),
            svgEl('circle', { r: 2.4, fill: '#ffffff' }),
        );
        const flash = svgEl('circle', { cx: hit.x, cy: hit.y, r: 70, fill: 'url(#impact-flash)', opacity: 0 });
        const glow = svgEl('ellipse', { cx: hit.x, cy: hit.y, rx: 46, ry: 9, fill: '#f07d2a', opacity: 0, filter: 'url(#impact-glow)' });
        const ring = svgEl('ellipse', {
            cx: hit.x, cy: hit.y, rx: 130, ry: 22, fill: 'none', stroke: '#e9e2d6',
            'stroke-width': 2, 'vector-effect': 'non-scaling-stroke', opacity: 0,
        });
        const debris = Array.from({ length: 11 }, () => svgEl('circle', {
            cx: hit.x, cy: hit.y, r: (1.2 + Math.random() * 1.6).toFixed(1), fill: '#f3e6d6', opacity: 0,
        }));
        stage.append(glow, ring, ...debris, flash, rock);
        document.body.prepend(stage);
        for (const element of [flash, ring]) {
            element.style.transformBox = 'fill-box';
            element.style.transformOrigin = 'center';
        }

        const FALL = 620;
        const at = (point) => `translate(${point.x}px, ${point.y}px) rotate(${angle}deg)`;
        const fall = rock.animate(
            [{ transform: at(from), opacity: 0 }, { opacity: 1, offset: 0.15 }, { transform: at(hit), opacity: 1 }],
            // Falling: it gathers speed all the way down
            { duration: FALL, easing: 'cubic-bezier(0.55, 0, 0.9, 0.45)', fill: 'forwards' },
        );
        await fall.finished;
        rock.remove();

        const after = [
            flash.animate([{ opacity: 1, transform: 'scale(0.15)' }, { opacity: 0, transform: 'scale(1.5)' }],
                { duration: 650, easing: EASE }),
            glow.animate([{ opacity: 0.95 }, { opacity: 0 }], { duration: 1600, easing: EASE }),
            ring.animate([{ opacity: 0.9, transform: 'scale(0.04)' }, { opacity: 0, transform: 'scale(1)' }],
                { duration: 1300, easing: EASE }),
            ...debris.map((bit) => {
                // Thrown up and out, falling back under (roughly) gravity
                const dx = (Math.random() - 0.5) * 150;
                const up = 25 + Math.random() * 55;
                return bit.animate([
                    { opacity: 1, transform: 'translate(0, 0)' },
                    { opacity: 1, transform: `translate(${dx * 0.55}px, ${-up}px)`, offset: 0.45 },
                    { opacity: 0, transform: `translate(${dx}px, ${up * 0.15}px)` },
                ], { duration: 800 + Math.random() * 400, easing: 'cubic-bezier(0.2, 0.6, 0.4, 1)' });
            }),
        ];
        Promise.all(after.map((animation) => animation.finished)).finally(() => stage.remove());
    }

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
        const ready = Promise.race([Promise.all([fontsIn, translated]).catch(() => {}), wait(2000)]);
        // The rock falls while the fonts come in; the pen starts at the impact
        await Promise.all([ready, strike().catch(() => {})]);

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
