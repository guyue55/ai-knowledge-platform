import type { ReactNode } from 'react';
import { workspaceHref } from '../../layouts/workspaceLocation';

export function WorkspaceDocumentLink({
  documentId, chunkId, onOpen, className, children, current,
}: {
  documentId: string;
  chunkId?: string;
  onOpen: (id: string, chunkId?: string) => void;
  className?: string;
  children: ReactNode;
  current?: boolean;
}) {
  return (
    <a
      href={workspaceHref({ view: 'wiki', documentId, chunkId })}
      aria-current={current ? 'page' : undefined}
      className={className}
      onClick={(event) => {
        // 保留浏览器的新标签页、复制地址和中键行为。
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        onOpen(documentId, chunkId);
      }}
    >
      {children}
    </a>
  );
}
