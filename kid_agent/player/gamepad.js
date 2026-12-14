// Top frame only. The player supplies either six key states or four axes and 17 buttons.
(standard => {
    'use strict';
    const freeze = Object.freeze;
    const keys = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Space', 'Enter'];
    const numbers = [38, 40, 37, 39, 32, 13];
    const held = new Map();
    let pad = null;

    for (const name of ['gamepadconnected', 'gamepaddisconnected']) {
        addEventListener(name, e => { if (e.isTrusted) e.stopImmediatePropagation(); }, true);
    }
    if (standard || 'getGamepads' in navigator) {
        const get = {value: () => freeze([pad]), writable: false, configurable: false};
        Object.defineProperty(navigator, 'getGamepads', get);
        if ('getGamepads' in Navigator.prototype)
            Object.defineProperty(Navigator.prototype, 'getGamepads', get);
    }

    function snapshot(values, connected) {
        const buttons = values.slice(4).map(value => freeze({value, pressed: value >= .5, touched: value > 0}));
        return freeze({id: 'Gamepad', index: 0, mapping: 'standard', connected,
            timestamp: performance.now(), axes: freeze(values.slice(0, 4)), buttons: freeze(buttons)});
    }
    function announce(type, gamepad) {
        dispatchEvent(Object.defineProperty(new Event(type), 'gamepad', {value: gamepad}));
    }
    function key(i, down, target) {
        const code = keys[i];
        if (down) held.set(i, target);
        else held.delete(i);
        const event = new KeyboardEvent(down ? 'keydown' : 'keyup', {
            code, key: i === 4 ? ' ' : code, bubbles: true, cancelable: true, view: window
        });
        Object.defineProperties(event, {which: {value: numbers[i]}, keyCode: {value: numbers[i]}});
        (target.isConnected ? target : document).dispatchEvent(event);
    }
    function clear() {
        for (const [i, target] of held) key(i, false, target);
        if (pad) {
            pad = null;
            announce('gamepaddisconnected', snapshot(Array(21).fill(0), false));
        }
    }
    function editable(el) {
        return el?.isContentEditable || el?.matches('input, textarea, select, [role="textbox"]');
    }
    function receive(values) {
        if (!values.length || document.hidden || !document.hasFocus()) return clear();
        if (standard) {
            const first = !pad;
            pad = snapshot(values, true);
            if (first) announce('gamepadconnected', pad);
        } else {
            for (const [i, target] of held) if (!values[i]) key(i, false, target);
            for (let i = 0; i < keys.length; ++i) {
                const target = document.activeElement || document.body;
                if (editable(target)) return clear();
                if (values[i] && !held.has(i)) key(i, true, target);
            }
        }
    }
    addEventListener('blur', clear);
    addEventListener('pagehide', clear);
    document.addEventListener('visibilitychange', () => { if (document.hidden) clear(); });
    document.addEventListener('focusin', e => { if (!standard && editable(e.target)) clear(); }, true);
    Object.defineProperty(window, '__kidPad', {value: receive});
})(STANDARD_MODE);
