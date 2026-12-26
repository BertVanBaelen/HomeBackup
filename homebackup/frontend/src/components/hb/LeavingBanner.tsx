import { ShieldCheck } from 'lucide-react'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { type Leaving, useStatus } from '@/api/client'
import { HoldConfirm } from '@/components/hb/HoldConfirm'
import { StatusIcon } from '@/components/hb/Status'
import i18n from '@/i18n'
import { msg } from '@/lib/messages'
import { cn } from '@/lib/utils'

/** Data that leaves the network: the warnings (strongest first), whether the user agreed, and the hold that records it. */
export function LeavingBanner({ leaving, onConfirm, confirmLabel, disabled }:
  { leaving: Leaving; onConfirm?: () => void; confirmLabel?: string; disabled?: boolean }) {
  const { t } = useTranslation()
  const heading = useId()
  const tz = useStatus().data?.time_zone
  const { state, at, warnings } = leaving
  const open = state === 'needed' || state === 'pending'
  const strong = warnings.some((w) => w.level === 'error')
  const date = at && new Intl.DateTimeFormat(i18n.language === 'nl' ? 'nl-BE' : 'en-GB',
    { timeZone: tz, day: 'numeric', month: 'long', year: 'numeric' }).format(new Date(at))
  return (
    <section aria-labelledby={heading}
      className={cn('flex flex-col gap-3 rounded-[14px] border px-4 py-3.5', strong ? 'border-alert-line bg-alert-bg' : 'border-line bg-panel2')}>
      <div role="status" className="flex items-start gap-3">
        <StatusIcon status={strong ? 'failure' : 'warning'} className="mt-px" />
        <div className="flex min-w-0 flex-col gap-1.5">
          <h2 id={heading} className="m-0 text-base font-semibold">{t('leaving.title')}</h2>
          {warnings.map((w) => <span key={w.message.code}>{msg(w.message)}</span>)}
          {/* the "not encrypted" marker of a share is for the server: the warning above already says so */}
          <span className="font-mono text-[12.5px] [overflow-wrap:anywhere] text-soft">
            {t('leaving.to', { where: leaving.where.replace(/^not encrypted: /, '') })}
          </span>
          {state !== 'note' && <span className="font-semibold">{t(`leaving.state_${state}`, { date })}</span>}
        </div>
      </div>
      {open && onConfirm && (
        <HoldConfirm variant="orange" icon={ShieldCheck} label={confirmLabel ?? t('leaving.accept')} completeLabel={t('leaving.recording')}
          disabled={disabled} className="h-auto max-w-full self-start px-4 py-1.5 [&_span]:whitespace-normal" onConfirm={onConfirm} />
      )}
    </section>
  )
}
