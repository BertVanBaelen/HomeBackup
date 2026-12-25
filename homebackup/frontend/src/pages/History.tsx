import { ArchiveRestore, ChevronRight, History as HistoryIcon, SearchX } from 'lucide-react'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { type Result, type RunSummary, type Status, useItems, useRuns, useSettings, useStatus, useTargets } from '@/api/client'
import { EmptyState } from '@/components/hb/EmptyState'
import { RestoreSheet } from '@/components/hb/RestoreSheet'
import { Segmented } from '@/components/hb/Segmented'
import { Select } from '@/components/hb/Select'
import { StatusPill } from '@/components/hb/Status'
import { archivePct, bytes, dayLabel, duration, isArchive, number } from '@/lib/format'
import { msg } from '@/lib/messages'
import { cn } from '@/lib/utils'

const PAGE = 12
const FILTERS = ['all', 'success', 'warning', 'failure', 'running'] as const
const GRID = 'grid-cols-[136px_minmax(0,1fr)_140px_110px_150px_minmax(0,1.2fr)_20px] gap-4'

export function History() {
  const { t } = useTranslation()
  const [itemId, setItemId] = useState<string>()
  const [result, setResult] = useState<Result>()
  const [limit, setLimit] = useState(PAGE)
  const items = useItems().data ?? []
  const settings = useSettings().data
  const status = useStatus().data
  const page = useRuns({ item_id: itemId, status: result, limit }).data
  const targets = useTargets().data ?? []
  const [restore, setRestore] = useState<{ target: { id: string; name: string }; itemId: string; open: boolean }>()
  // a restore record carries its target's id
  const names = Object.fromEntries([...targets, ...items].map((x) => [x.id, x.name]))
  const byId = Object.fromEntries(items.map((i) => [i.id, i]))
  const all = page ? Object.values(page.counts).reduce((a, b) => a + b, 0) : 0
  const filtered = !!itemId || !!result
  const pill = 'inline-flex min-h-11 items-center rounded-full border border-line2 bg-transparent px-5 font-semibold text-foreground no-underline'

  return (
    <>
      <div className="flex flex-col gap-1">
        <h1 className="m-0 font-heading text-[26px] font-semibold tracking-[-0.01em]">{t('history.title')}</h1>
        {settings && (
          <span className="text-faint">
            {t('history.retention', { runs: settings.keep_runs, days: settings.keep_days })}{' '}
            <Link to="/settings" className="font-semibold text-accent-ink">{t('history.change')}</Link>
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <Select label={t('history.item')} hideLabel value={itemId ?? null} className="flex-[0_1_240px]"
          onChange={(v) => { setItemId(v ?? undefined); setLimit(PAGE) }}
          options={[{ value: null, label: t('history.all_items') }, ...items.map((i) => ({ value: i.id, label: i.name }))]} />
        <Segmented label={t('history.filter')} value={result ?? 'all'}
          onChange={(f) => { setResult(f === 'all' ? undefined : f); setLimit(PAGE) }}
          options={FILTERS.map((f) => ({
            value: f,
            label: `${f === 'all' ? t('history.all') : t(`result.${f}`)} ${f === 'all' ? all : page?.counts[f] ?? ''}`.trim(),
          }))} />
      </div>

      {page?.runs.length === 0 && (filtered ? (
        <EmptyState icon={SearchX} title={t('history.none_match')} action={
          <button type="button" className={pill} onClick={() => { setItemId(undefined); setResult(undefined); setLimit(PAGE) }}>
            {t('history.show_all')}
          </button>}>
          {t('history.none_match_body')}
        </EmptyState>
      ) : (
        <EmptyState icon={HistoryIcon} title={t('history.none_yet')} action={<Link to="/" className={pill}>{t('history.to_dashboard')}</Link>}>
          {t('history.none_yet_body')}
        </EmptyState>
      ))}

      {!!page?.runs.length && <div className="overflow-hidden rounded-2xl border border-line bg-panel">
        {/* the right padding leaves the room the rows give their Restore button */}
        <div aria-hidden className={`${GRID} hidden border-b border-line py-3 pr-[152px] pl-5 text-xs font-semibold tracking-[0.04em] text-faint uppercase lg:grid`}>
          <span>{t('history.col_result')}</span><span>{t('history.col_item')}</span><span>{t('history.col_started')}</span>
          <span>{t('history.col_duration')}</span><span>{t('history.col_copied')}</span><span>{t('history.col_detail')}</span><span />
        </div>
        <ul className="m-0 flex list-none flex-col gap-px bg-line p-0">
          {page.runs.map((r) => {
            const item = r.kind === 'restore' ? undefined : byId[r.item_id] // none for a deleted item either
            return status && (
              <RunRow key={r.id} r={r} name={names[r.item_id] ?? r.item_id} status={status}
                restorable={page.restorable.includes(r.id)}
                onRestore={item && (() => setRestore({
                  target: { id: item.target_id, name: names[item.target_id] ?? item.target_id }, itemId: item.id, open: true,
                }))} />
            )
          })}
        </ul>
      </div>}

      {!!page?.runs.length && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-faint">{t('history.showing', { shown: page.runs.length, total: page.total })}</span>
          {page.runs.length < page.total && (
            <button type="button" onClick={() => setLimit((l) => l + PAGE)} className={pill}>
              {t('history.more')}
            </button>
          )}
        </div>
      )}

      {restore && <RestoreSheet target={restore.target} itemId={restore.itemId} open={restore.open}
        onClose={() => setRestore({ ...restore, open: false })} />}
    </>
  )
}

function RunRow({ r, name, status, restorable, onRestore }: {
  r: RunSummary; name: string; status: Status; restorable: boolean; onRestore?: () => void
}) {
  const { t } = useTranslation()
  const [why, setWhy] = useState(false)
  const reason = useId()
  const now = new Date(status.now)
  const started = new Date(r.started)
  const live = status.running.find((p) => p.run_id === r.id)
  const secs = ((r.ended ? +new Date(r.ended) : +now) - +started) / 1000
  const dur = live ? t('history.so_far', { d: duration(secs) }) : duration(secs)
  const pct = archivePct(r)
  const copied = live ? `${bytes(live.bytes_done)} / ${bytes(live.bytes_total)}`
    : isArchive(r) ? t(pct == null ? 'history.archive' : 'history.archive_ratio', { size: bytes(r.bytes!), pct })
    : r.bytes == null || r.files == null ? t('history.nothing')
    : t('history.files_size', { files: number(r.files), size: bytes(r.bytes) })
  const detail = live ? `${Math.floor(live.percent)}%` : msg(r.message) || '—'
  const when = dayLabel(started, now, status.time_zone)
  const trigger = r.kind === 'restore' ? t(r.trigger === 'dry_run' ? 'restore.kind_dry' : 'restore.kind') : t(`trigger.${r.trigger}`)

  return (
    <li className="flex flex-wrap items-center bg-panel">
      <Link to={`/runs/${r.id}`} className={`${GRID} hidden min-h-14 min-w-0 flex-1 items-center px-5 py-2.5 text-inherit no-underline lg:grid`}>
        <StatusPill status={r.status} />
        <span className="flex min-w-0 flex-col">
          <span className="font-semibold">{name}</span>
          <span className="text-[12.5px] text-faint">{trigger}</span>
        </span>
        <span className="text-soft">{when}</span>
        <span className="text-soft">{dur}</span>
        <span className="text-soft">{copied}</span>
        <span className="text-soft">{detail}</span>
        <ChevronRight aria-hidden className="size-[18px] text-faint" />
      </Link>
      <Link to={`/runs/${r.id}`} className="flex min-h-14 w-full flex-col gap-1.5 px-4 py-3.5 text-inherit no-underline lg:hidden">
        <span className="flex items-center justify-between gap-2">
          <span className="min-w-0 text-[15px] font-semibold [overflow-wrap:anywhere]">{name}</span>
          <StatusPill status={r.status} />
        </span>
        <span className="text-[13px] text-faint">{when} · {trigger} · {dur}</span>
        <span className="text-soft">{r.message ? detail : copied}</span>
      </Link>
      {/* beside the link, never inside it; the column stays on rows without a button */}
      <span className={cn('shrink-0 lg:block lg:w-[132px]', onRestore ? 'px-4 pb-3 lg:p-0' : 'hidden')}>
        {onRestore && (
          <button type="button" aria-label={t('restore.button_row', { name, when })} aria-disabled={!restorable || undefined}
            aria-describedby={why && !restorable ? reason : undefined} onClick={() => (restorable ? onRestore() : setWhy(true))}
            className={cn('inline-flex min-h-11 items-center gap-2 rounded-full border border-line2 bg-transparent px-4 font-semibold',
              restorable ? 'text-foreground' : 'border-dashed text-faint')}>
            <ArchiveRestore aria-hidden className="size-[18px]" />{t('restore.button')}
          </button>
        )}
      </span>
      {onRestore && !restorable && (
        <p id={reason} role="status" className={cn('m-0 w-full px-4 text-[13px] text-soft lg:px-5', why && 'pb-3')}>
          {why && t('restore.only_newest')}
        </p>
      )}
    </li>
  )
}
