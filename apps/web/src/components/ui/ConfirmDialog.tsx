import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { AlertTriangle, HelpCircle } from 'lucide-react';

export interface ConfirmOptions {
  title: string;
  description: string;
  confirmText?: string;
  cancelText?: string;
  tone?: 'danger' | 'primary';
}

type ConfirmFn = (options: ConfirmOptions) => Promise<boolean>;

const ConfirmContext = createContext<ConfirmFn | null>(null);

interface PendingRequest {
  options: ConfirmOptions;
  resolve: (value: boolean) => void;
}

/**
 * 全站统一二次确认弹窗 Provider（替代浏览器原生阻塞式 window.confirm）。
 * 默认聚焦取消按钮、支持 Escape 与遮罩关闭，避免误触发高危操作。
 */
export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [pending, setPending] = useState<PendingRequest | null>(null);
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);
  const titleId = useId();
  const descId = useId();

  const settle = useCallback((value: boolean) => {
    setPending((cur) => {
      if (cur) cur.resolve(value);
      return null;
    });
  }, []);

  const confirm = useCallback<ConfirmFn>((options) => {
    return new Promise<boolean>((resolve) => {
      setPending((prev) => {
        // 若上一条确认尚未结束，先安全取消，避免 Promise 悬挂
        if (prev) prev.resolve(false);
        return { options, resolve };
      });
    });
  }, []);

  useEffect(() => {
    if (!pending) return;
    cancelBtnRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        settle(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [pending, settle]);

  const tone = pending?.options.tone ?? 'danger';
  const isDanger = tone === 'danger';

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {pending && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[2px]"
          onClick={() => settle(false)}
        >
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby={titleId}
            aria-describedby={descId}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl"
          >
            <div className="flex items-start gap-3">
              <div
                className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
                  isDanger ? 'bg-rose-50 text-rose-600' : 'bg-indigo-50 text-indigo-600'
                }`}
              >
                {isDanger ? <AlertTriangle className="h-4.5 w-4.5" /> : <HelpCircle className="h-4.5 w-4.5" />}
              </div>
              <div className="min-w-0 flex-1">
                <h2 id={titleId} className="text-sm font-semibold text-slate-900">
                  {pending.options.title}
                </h2>
                <p id={descId} className="mt-1.5 text-xs leading-relaxed text-slate-600">
                  {pending.options.description}
                </p>
              </div>
            </div>
            <div className="mt-5 flex items-center justify-end gap-2">
              <button
                ref={cancelBtnRef}
                type="button"
                onClick={() => settle(false)}
                className="h-8 rounded-lg border border-slate-200 bg-white px-3.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-200"
              >
                {pending.options.cancelText ?? '取消'}
              </button>
              <button
                type="button"
                onClick={() => settle(true)}
                className={`h-8 rounded-lg px-3.5 text-xs font-medium text-white shadow-xs transition focus:outline-none focus:ring-2 ${
                  isDanger
                    ? 'bg-rose-600 hover:bg-rose-700 focus:ring-rose-200'
                    : 'bg-indigo-600 hover:bg-indigo-700 focus:ring-indigo-200'
                }`}
              >
                {pending.options.confirmText ?? (isDanger ? '确认删除' : '确认')}
              </button>
            </div>
          </div>
        </div>
      )}
    </ConfirmContext.Provider>
  );
}

export function useConfirm(): ConfirmFn {
  const ctx = useContext(ConfirmContext);
  if (!ctx) {
    throw new Error('useConfirm must be used within ConfirmProvider');
  }
  return ctx;
}
