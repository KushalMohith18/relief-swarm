import { useEffect, useRef, type ReactNode } from "react";
import { Icon } from "./Icon";

interface Props { title: string; onClose: () => void; children: ReactNode; label?: string }

/** Side drawer (bottom sheet on phones). Non-modal so the map stays usable; Escape closes and focus returns. */
export function Drawer({ title, onClose, children, label }: Props) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus({ preventScroll: true });
    return () => { if (prev && document.contains(prev)) prev.focus({ preventScroll: true }); };
  }, []);
  return (
    <section ref={ref} className="drawer" role="dialog" aria-label={label ?? title} tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === "Escape") { e.stopPropagation(); onClose(); return; }
        if (e.key !== "Tab" || !ref.current) return;
        const f = Array.from(ref.current.querySelectorAll<HTMLElement>("a[href],button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),summary"));
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1], cur = document.activeElement;
        if (e.shiftKey && (cur === first || cur === ref.current)) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && cur === last) { e.preventDefault(); first.focus(); }
      }}>
      <header role="group">
        <h2>{title}</h2>
        <button type="button" className="icon-btn" aria-label={`Close ${title}`} onClick={onClose}><Icon name="x" /></button>
      </header>
      <div className="drawer-body">{children}</div>
    </section>
  );
}
