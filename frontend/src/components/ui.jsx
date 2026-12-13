import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, X } from "lucide-react";

export function Orb({ size = 22, state, level = 0, className = "" }) {
  return (
    <span
      aria-hidden="true"
      className={`orb ${state || ""} ${className}`}
      style={{ width: size, height: size, "--level": level }}
    />
  );
}

export function Switch({ checked, onChange, label }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label}
      className={`switch ${checked ? "on" : ""}`} onClick={() => onChange(!checked)} />
  );
}

export function Notice({ kind = "error", children, onClose }) {
  if (!children) return null;
  return (
    <div className={`notice ${kind}`} role={kind === "error" ? "alert" : "status"}>
      <AlertCircle />
      <span>{children}</span>
      {onClose && <button className="close" onClick={onClose} aria-label="Dismiss"><X size={15} /></button>}
    </div>
  );
}

export function Empty({ title, children, action }) {
  return (
    <div className="empty">
      <Orb size={34} />
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

/* ---------------- Dialog ---------------- */

export function Dialog({ open, onClose, children, labelledBy }) {
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement;
    const onKey = e => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    setTimeout(() => ref.current?.querySelector("input, textarea, select, button.btn-primary")?.focus(), 30);
    return () => { window.removeEventListener("keydown", onKey); previous?.focus?.(); };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby={labelledBy} ref={ref}>{children}</div>
    </>
  );
}

/* ---------------- Toasts + confirmation (replaces window.confirm) ---------------- */

const FeedbackContext = createContext(null);
export const useFeedback = () => useContext(FeedbackContext);

export function FeedbackProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const [confirmState, setConfirmState] = useState(null);

  const toast = useCallback((message, kind = "good") => {
    const id = Math.random().toString(36).slice(2);
    setToasts(t => [...t, { id, message, kind }]);
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), 3200);
  }, []);

  const confirm = useCallback(({ title, message, action = "Delete", danger = true }) =>
    new Promise(resolve => setConfirmState({ title, message, action, danger, resolve })), []);

  const close = result => { confirmState?.resolve(result); setConfirmState(null); };

  return (
    <FeedbackContext.Provider value={{ toast, confirm }}>
      {children}
      <div className="toasts" aria-live="polite">
        {toasts.map(t => (
          <div key={t.id} className={`toast ${t.kind}`}>
            {t.kind === "bad" ? <AlertCircle /> : <CheckCircle2 />}
            <span>{t.message}</span>
          </div>
        ))}
      </div>
      <Dialog open={!!confirmState} onClose={() => close(false)} labelledBy="confirm-title">
        {confirmState && (
          <>
            <h3 id="confirm-title">{confirmState.title}</h3>
            <p className="lead">{confirmState.message}</p>
            <div className="actions">
              <button className="btn btn-secondary" onClick={() => close(false)}>Cancel</button>
              <button className={`btn ${confirmState.danger ? "btn-danger" : "btn-primary"}`} onClick={() => close(true)} autoFocus>
                {confirmState.action}
              </button>
            </div>
          </>
        )}
      </Dialog>
    </FeedbackContext.Provider>
  );
}
