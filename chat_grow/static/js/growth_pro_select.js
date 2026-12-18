(function () {
    if (window.__growthProSelectInit) return;
    window.__growthProSelectInit = true;

    const style = document.createElement('style');
    style.textContent = `
        #growthProSelectPopover {
            position: fixed;
            z-index: 999999;
            background: #ffffff;
            border: 1px solid #e5e7eb;
            border-radius: 14px;
            box-shadow: 0 16px 40px rgba(17, 15, 16, 0.14), 0 4px 12px rgba(17, 15, 16, 0.06);
            padding: 6px;
            max-height: 260px;
            overflow-y: auto;
            overscroll-behavior: contain;
            font-family: inherit;
            animation: growthSelPop 0.14s cubic-bezier(0.16, 1, 0.3, 1);
        }
        @keyframes growthSelPop {
            from { opacity: 0; transform: translateY(-4px) scale(0.98); }
            to { opacity: 1; transform: translateY(0) scale(1); }
        }
        .growth-pro-sel-opt {
            width: 100%;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            padding: 8px 11px;
            border: none;
            background: transparent;
            border-radius: 9px;
            font-size: 12.5px;
            font-weight: 600;
            color: #110f10;
            text-align: left;
            cursor: pointer;
            transition: background 0.12s ease, color 0.12s ease;
        }
        .growth-pro-sel-opt:hover {
            background: #f5f6f8;
            color: #110f10;
        }
        .growth-pro-sel-opt.selected {
            background: #fff7ed;
            color: #c2410c;
            font-weight: 800;
        }
        .growth-pro-sel-chk {
            font-size: 11px;
            color: #c2410c;
            flex-shrink: 0;
        }
        html.growth-dark #growthProSelectPopover {
            background: #1f1f23;
            border-color: #2e2e34;
            box-shadow: 0 16px 40px rgba(0, 0, 0, 0.45);
        }
        html.growth-dark .growth-pro-sel-opt {
            color: #f4f4f5;
        }
        html.growth-dark .growth-pro-sel-opt:hover {
            background: #2a2a30;
            color: #ffffff;
        }
        html.growth-dark .growth-pro-sel-opt.selected {
            background: rgba(194, 65, 12, 0.22);
            color: #fb923c;
        }
    `;
    document.head.appendChild(style);

    let activeSelect = null;
    let popoverEl = null;

    function closePopover() {
        if (popoverEl) {
            popoverEl.remove();
            popoverEl = null;
        }
        activeSelect = null;
    }

    function openPopover(sel) {
        if (!sel || sel.disabled || sel.multiple || (sel.size && sel.size > 1)) return;
        if (activeSelect === sel && popoverEl) {
            closePopover();
            return;
        }
        closePopover();
        activeSelect = sel;

        const rect = sel.getBoundingClientRect();
        const pop = document.createElement('div');
        pop.id = 'growthProSelectPopover';
        pop.setAttribute('role', 'listbox');

        const opts = Array.from(sel.options || []);
        opts.forEach((opt) => {
            if (opt.hidden) return;
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'growth-pro-sel-opt' + (opt.selected ? ' selected' : '');
            if (opt.disabled) {
                btn.disabled = true;
                btn.style.opacity = '0.45';
                btn.style.cursor = 'not-allowed';
            }
            const lbl = document.createElement('span');
            lbl.textContent = opt.textContent || opt.label || opt.value;
            lbl.style.overflow = 'hidden';
            lbl.style.textOverflow = 'ellipsis';
            lbl.style.whiteSpace = 'nowrap';
            btn.appendChild(lbl);

            if (opt.selected) {
                const chk = document.createElement('span');
                chk.className = 'growth-pro-sel-chk';
                chk.innerHTML = '&#10003;';
                btn.appendChild(chk);
            }

            btn.addEventListener('mousedown', (ev) => {
                ev.preventDefault();
                ev.stopPropagation();
            });
            btn.addEventListener('click', (ev) => {
                ev.preventDefault();
                ev.stopPropagation();
                if (opt.disabled) return;
                const changed = sel.value !== opt.value;
                sel.value = opt.value;
                closePopover();
                if (changed) {
                    sel.dispatchEvent(new Event('input', { bubbles: true }));
                    sel.dispatchEvent(new Event('change', { bubbles: true }));
                }
            });
            pop.appendChild(btn);
        });

        pop.style.minWidth = Math.max(rect.width, 136) + 'px';
        pop.style.maxWidth = Math.min(window.innerWidth - 24, 320) + 'px';
        document.body.appendChild(pop);
        popoverEl = pop;

        const popRect = pop.getBoundingClientRect();
        const spaceBelow = window.innerHeight - rect.bottom - 10;
        const spaceAbove = rect.top - 10;
        let topPos = rect.bottom + 6;
        if (spaceBelow < popRect.height && spaceAbove > spaceBelow) {
            topPos = Math.max(8, rect.top - popRect.height - 6);
        }
        let leftPos = rect.left;
        if (leftPos + popRect.width > window.innerWidth - 10) {
            leftPos = Math.max(10, window.innerWidth - popRect.width - 10);
        }
        pop.style.top = topPos + 'px';
        pop.style.left = leftPos + 'px';

        const selBtn = pop.querySelector('.growth-pro-sel-opt.selected');
        if (selBtn) selBtn.scrollIntoView({ block: 'nearest' });
    }

    document.addEventListener('mousedown', (e) => {
        if (popoverEl && popoverEl.contains(e.target)) return;
        const sel = e.target && e.target.closest ? e.target.closest('select') : null;
        if (sel) {
            if (sel.hasAttribute('data-native-select')) return;
            e.preventDefault();
            e.stopPropagation();
            try { sel.blur(); } catch (_) { }
            openPopover(sel);
            return;
        }
        closePopover();
    }, true);

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') closePopover();
    });
    window.addEventListener('scroll', closePopover, true);
    window.addEventListener('resize', closePopover);
})();
