import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

/** An empty list: why it is empty and the next action. `level` keeps the heading in order inside a section. */
export function EmptyState({ icon: Icon, title, children, action, level = 2 }: {
  icon: LucideIcon; title: string; children: ReactNode; action?: ReactNode; level?: 2 | 3
}) {
  const H = level === 3 ? 'h3' : 'h2'
  return (
    <div className="flex flex-col items-center gap-3 rounded-2xl border border-dashed border-line2 bg-panel px-6 py-10 text-center">
      <Icon aria-hidden className="size-8 text-accent-ink" />
      <H className="m-0 text-lg font-semibold">{title}</H>
      <p className="m-0 max-w-[46ch] text-faint">{children}</p>
      {action}
    </div>
  )
}
