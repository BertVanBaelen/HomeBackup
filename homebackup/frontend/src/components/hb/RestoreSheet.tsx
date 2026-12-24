import { ArchiveRestore } from 'lucide-react'
import { useCallback, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { type RestoreItem, type Status, useRestoreDryRun, useRestoreItems, useRun, useStartRestore, useStatus } from '@/api/client'
import { HoldConfirm } from '@/components/hb/HoldConfirm'
import { Sheet } from '@/components/hb/Sheet'
import { StatusPill } from '@/components/hb/Status'
import { bytes, dayLabel, restoreCounts } from '@/lib/format'
import { msg } from '@/lib/messages'
import { cn } from '@/lib/utils'

type Props = { target: { id: string; name: string }; open: boolean; onClose: () => void; itemId?: string }

const pill = 'inline-flex min-h-11 items-center justify-center rounded-full px-[18px] font-semibold'
const quiet = `${pill} border border-line2 bg-transparent text-foreground`

/** Puts a target's latest backups back: the items, a dry run, then one hold-to-confirm. */
export function RestoreSheet(props: Props) {
  // every opening starts over: a restore may only follow a dry run that was seen in this dialog
  const [seen, setSeen] = useState({ open: props.open, n: 0 })
  if (props.open !== seen.open) setSeen({ open: props.open, n: seen.n + (props.open ? 1 : 0) })
  return <Dialog key={seen.n} {...props} />
}

function Dialog({ target, open, onClose, itemId }: Props) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const status = useStatus().data
  const list = useRestoreItems(target.id, open)
  const dryRun = useRestoreDryRun()
  const start = useStartRestore()
  const [ticks, setTicks] = useState<Record<string, boolean>>({})
  const dryId = dryRun.data?.run_id
  const poll = useRun(dryId)
  const dry = poll.data?.run
  const done = dry && dry.status !== 'running' ? dry : undefined
  const running = dryRun.isPending || (!!dryId && !done && !poll.error)

  const items = list.data ?? []
  const rows = new Map(done?.restore?.map((r) => [r.item_id, r]))
  // after a dry run only what it got through can be ticked
  const tickable = (i: RestoreItem) => !i.message && (!done || ['success', 'warning'].includes(rows.get(i.item_id)?.status ?? ''))
  const checked = (i: RestoreItem) => ticks[i.item_id] ?? i.ticked
  const ids = items.filter((i) => tickable(i) && checked(i)).map((i) => i.item_id)
  const any = items.some((i) => !i.message)
  const confirmable = !!done && items.some(tickable)
  const error = list.error ?? dryRun.error ?? poll.error ?? start.error
  // pending until the answer is in: a second start would drop the first one's navigation
  const busy = running || start.isPending
  const warnId = useId()
  const hintId = useId()

  const footer = (
    <div className="flex flex-col gap-2">
      {confirmable && (
        <div className="flex flex-col gap-1 text-[13px] text-soft">
          <p id={warnId} className="m-0">{t('restore.warning')} {t('restore.hold_note')}</p>
          <p id={hintId} className="m-0 font-semibold">{t('restore.hold_hint')}</p>
        </div>
      )}
      <p role="status" className="m-0 font-semibold text-soft">
        {running ? (dry?.message?.code === 'restore_waiting' ? msg(dry.message) : t('restore.dry_running'))
          : done ? t('restore.dry_done', { result: t(`result.${done.status}`) }) : ''}
      </p>
      {error && <p role="alert" className="m-0 text-fail">{error.message}</p>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <button type="button" onClick={onClose} className={`${pill} border-0 bg-transparent text-soft`}>{t('restore.close')}</button>
        {any && (
          // aria-disabled, not disabled: the button keeps the keyboard focus while the dry run goes
          <button type="button" aria-disabled={busy || undefined}
            onClick={() => { if (!busy) { start.reset(); dryRun.mutate(target.id) } }}
            className={cn(dryId ? quiet : `${pill} border-0 bg-brand px-6 text-white`, busy && 'opacity-60')}>
            {t(running ? 'restore.dry_running' : dryId ? 'restore.dry_again' : 'restore.dry_run')}
          </button>
        )}
        {confirmable && (
          <HoldConfirm variant="orange" icon={ArchiveRestore} label={t('restore.confirm', { count: ids.length })}
            completeLabel={t('restore.starting')} disabled={!ids.length} className={cn('px-5', start.isPending && 'opacity-60')}
            aria-disabled={start.isPending || undefined} aria-describedby={`${hintId} ${warnId}`}
            onConfirm={() => start.mutate({ targetId: target.id, dry_run_id: dryId!, item_ids: ids },
              { onSuccess: ({ run_id }) => { onClose(); void navigate(`/runs/${run_id}`) } })} />
        )}
      </div>
    </div>
  )

  return (
    <Sheet open={open} onOpenChange={(o) => { if (!o) onClose() }} footer={footer}
      title={t('restore.title', { name: target.name })} description={t('restore.intro')}>
      <div className="flex flex-col gap-3 pt-1">
        {list.isPending && <p className="m-0 text-faint">{t('common.loading')}</p>}
        {list.data && !any && <p className="m-0 font-semibold">{t('restore.none')}</p>}
        {done?.message && <p className="m-0 font-semibold text-fail">{msg(done.message)}</p>}
        {status && items.length > 0 && (
          <ul aria-label={t('restore.items')} className="m-0 flex list-none flex-col gap-3 p-0">
            {items.map((i) => (
              <Entry key={i.item_id} item={i} found={rows.get(i.item_id)} done={!!done} status={status}
                current={i.item_id === itemId} tickable={tickable(i)} checked={checked(i)}
                onTick={(v) => setTicks((cur) => ({ ...cur, [i.item_id]: v }))} />
            ))}
          </ul>
        )}
      </div>
    </Sheet>
  )
}

function Entry({ item, found, done, status, current, tickable, checked, onTick }: {
  item: RestoreItem; found?: RestoreItem; done: boolean; status: Status; current: boolean; tickable: boolean
  checked: boolean; onTick: (v: boolean) => void
}) {
  const { t } = useTranslation()
  const info = useId()
  // stable, so polling never scrolls the list back
  const show = useCallback((el: HTMLElement | null) => el?.scrollIntoView({ block: 'nearest' }), [])
  // an item the dry run did not cover changed since the list was read
  const why = item.message ?? (done ? (found ? found.message : { code: 'restore_stale', params: {} }) : null)
  const counts = found && restoreCounts(found)
  const name = (
    <span className="flex min-w-0 flex-col">
      <span className="font-semibold [overflow-wrap:anywhere]">{item.name}</span>
      <span className="font-mono text-[12.5px] text-soft [overflow-wrap:anywhere]">{item.source}</span>
    </span>
  )

  return (
    <li ref={current ? show : undefined} aria-current={current || undefined}
      className={cn('flex flex-col gap-1.5 rounded-2xl px-4 py-3', current ? 'border-2 border-accent-ink' : 'border border-line')}>
      {tickable ? (
        <label className="flex min-h-11 items-center gap-3">
          <input type="checkbox" aria-describedby={info} checked={checked} onChange={(e) => onTick(e.target.checked)}
            className="size-5 shrink-0 accent-brand" />
          {name}
        </label>
      ) : <div className="flex min-h-11 items-center">{name}</div>}
      <div id={info} className="flex flex-col gap-1 text-[13px] text-soft">
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          {item.backup_at && (
            <span>{t('restore.backup_of', { day: dayLabel(new Date(item.backup_at), new Date(status.now), status.time_zone, { time: false }) })}</span>
          )}
          {item.last_run && (
            <span className="inline-flex items-center gap-1.5">{t('restore.last_run')} <StatusPill status={item.last_run.status} /></span>
          )}
        </span>
        {item.notes.map((n) => <span key={n.code} className="[overflow-wrap:anywhere]">{msg(n)}</span>)}
        {counts && <span className="font-semibold text-foreground">{counts}</span>}
        {!!found?.space?.length && (
          <span className="flex flex-wrap gap-x-3 text-faint">
            {found.space.map((s) => <span key={s.folder}>{t(`restore.folder_${s.folder}`, { free: bytes(s.free) })}</span>)}
          </span>
        )}
        {why && (
          <span className={cn('font-semibold [overflow-wrap:anywhere]', found?.status === 'failure' ? 'text-fail' : 'text-warn')}>
            {msg(why)}
          </span>
        )}
      </div>
    </li>
  )
}
