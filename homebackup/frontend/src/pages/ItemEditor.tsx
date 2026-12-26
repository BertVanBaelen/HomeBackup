import { ArrowLeft, Package, Trash2 } from 'lucide-react'
import { type ReactNode, useEffect, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router'
import {
  type BackupType, type Item, type Message, type Result, type Settings, type TargetView,
  fieldErrors, useAcknowledge, useDeleteItem, useDryRun, useItem, useItemCheck, useSaveItem, useScripts, useSettings, useStatus,
  useTargets, useTypes,
} from '@/api/client'
import { EmptyState } from '@/components/hb/EmptyState'
import { SourceField } from '@/components/hb/FolderPicker'
import { HoldConfirm } from '@/components/hb/HoldConfirm'
import { LeavingBanner } from '@/components/hb/LeavingBanner'
import { SchedulePicker } from '@/components/hb/SchedulePicker'
import { Select } from '@/components/hb/Select'
import { StatusIcon } from '@/components/hb/Status'
import i18n from '@/i18n'
import { clock, scheduleText } from '@/lib/format'
import { msg } from '@/lib/messages'
import { cn } from '@/lib/utils'

const pill = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-[18px] font-semibold no-underline'
const section = 'flex flex-col gap-4 rounded-2xl border border-line bg-panel p-6'
const h2 = 'm-0 font-heading text-lg font-semibold'
const input = 'min-h-11 w-full rounded-[10px] border border-field-line bg-field px-3 text-foreground'
const mono = 'font-mono text-[13.5px]'
const hint = 'text-[13px] text-faint'
const err = 'text-[13px] text-fail'
const cardGrid = 'grid grid-cols-[repeat(auto-fit,minmax(min(170px,100%),1fr))] gap-3'
const LEVEL: Record<string, Result> = { ok: 'success', warning: 'warning', error: 'failure' }
const FS: Record<string, string> = { exfat: 'exFAT', ntfs: 'NTFS', vfat: 'FAT32' }
const HOOKS = [['on_success', 'hook_success'], ['on_warning', 'hook_warning'], ['on_failure', 'hook_failure']] as const

export function ItemEditor() {
  const { t } = useTranslation()
  const { id } = useParams()
  const item = useItem(id).data
  const types = useTypes().data
  const targets = useTargets().data
  const settings = useSettings().data
  const scripts = useScripts().data
  if ((id && !item) || !types || !targets || !settings || !scripts) return <p className="text-faint">{t('common.loading')}</p>
  const initial: Item = item ?? {
    id: '', name: '', enabled: true, type: 'rsync', source: '', target_id: targets[0]?.id ?? '', target_path: '',
    include_thumbs: false, delete: false, compress: false, schedule: '0 3 * * *', hooks: { on_success: null, on_warning: null, on_failure: null },
  }
  return <Editor key={id ?? 'new'} initial={initial} types={types} targets={targets} settings={settings} scripts={scripts} />
}

function Editor({ initial, types, targets, settings, scripts }: {
  initial: Item; types: BackupType[]
  targets: TargetView[]; settings: Settings; scripts: string[]
}) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [form, setForm] = useState(initial)
  const set = (patch: Partial<Item>) => setForm((f) => ({ ...f, ...patch }))
  const [checked, setChecked] = useState(initial)
  useEffect(() => {
    const h = setTimeout(() => setChecked(form), 400)
    return () => clearTimeout(h)
  }, [form])
  // the check endpoint validates like Save does: only ask once the required fields are filled in
  const complete = !!checked.name.trim() && checked.source.startsWith('/') && !!checked.target_path.trim() && !!checked.target_id
  const { data: check, isPlaceholderData } = useItemCheck(complete ? checked : undefined)
  // debounced and kept while refetching: the check on screen may still be about an earlier source or target
  const stale = isPlaceholderData || checked.source !== form.source || checked.target_id !== form.target_id
  const tz = useStatus().data?.time_zone ?? settings.time_zone
  const save = useSaveItem()
  const del = useDeleteItem()
  const dry = useDryRun()
  const accept = useAcknowledge()
  const errors = fieldErrors(save.error)
  const saved = !!initial.id
  const type = types.find((x) => x.id === form.type)
  const overlaps = check?.checks.filter((c) => c.message.code.startsWith('overlap_')) ?? []
  const blocked = overlaps.some((c) => c.level === 'error')
  // the same rules the server refuses a save for (compress_error), so the switch can say why it is off
  const target = targets.find((x) => x.id === form.target_id)
  const cloud = target?.kind === 'cloud'
  const compressWhy: Message | null = cloud ? { code: 'cloud_compress', params: {} }
    : form.type !== 'rsync' ? { code: 'compress_type', params: { type: form.type } }
    : form.delete ? { code: 'compress_delete', params: {} }
    : target?.kind === 'drive' && target.filesystem === 'vfat' ? { code: 'compress_vfat', params: { filesystem: 'vfat', target: target.name } }
    : null
  let when: string | null = null
  try { when = scheduleText(form.schedule) } catch { /* invalid cron: the check lists it */ }

  const describe = (name: string) => ({
    id: `ed-${name}`, 'aria-invalid': !!errors[name] || undefined, 'aria-describedby': `ed-${name}-hint ed-${name}-err`,
  })
  const targetLabel = (x: TargetView) => `${x.name} · ${x.kind === 'share'
    ? t('editor.share', { proto: (x.protocol ?? '').toUpperCase() })
    : x.kind === 'cloud' ? t(x.provider === 'cloudflare' ? 'editor.cloudflare' : 'editor.storagebox')
    : t('editor.drive', { fs: FS[x.filesystem ?? ''] ?? x.filesystem ?? '' })}`
  const runDay = (iso: string) => {
    const d = new Date(iso)
    const day = new Intl.DateTimeFormat(i18n.language === 'nl' ? 'nl-BE' : 'en-GB', {
      timeZone: tz, weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
    }).format(d).replace(/[.,]/g, '')
    return `${day} · ${clock(d, tz)}`
  }
  const pickType = (id: string) => set(id === 'immich'
    ? { type: id, immich_mode: form.immich_mode ?? 'recent', window: form.window ?? 2, window_unit: form.window_unit ?? 'months' }
    : { type: id })
  const store = (then: (item: Item) => void) => {
    accept.reset()
    save.mutate(form, { onSuccess: then })
  }
  // the yes is recorded on a saved item: save first, then accept what the banner showed
  const saveAndAccept = (where: string) => store((item) => {
    set({ id: item.id }) // a new item exists now: the next save must not create it again
    accept.mutate({ id: item.id, source: item.source, where }, { onSuccess: () => navigate('/') })
  })
  const startDry = () => dry.mutate(form.id, {
    onSuccess: (s) => {
      const run = s.running.find((r) => r.run_id.startsWith(`${form.id}-`))
      navigate(run ? `/runs/${run.run_id}` : '/')
    },
  })

  return (
    <>
      <div className="flex flex-col gap-1">
        <Link to="/" className="inline-flex min-h-11 items-center gap-1.5 self-start font-semibold text-accent-ink no-underline">
          <ArrowLeft aria-hidden className="size-[18px]" />{t('nav.dashboard')}
        </Link>
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h1 className="m-0 font-heading text-[26px] font-semibold tracking-[-0.01em]">
            {initial.name || t('editor.new')}
          </h1>
          <span className="text-faint">{saved ? `${t('editor.edit')} · ${type?.name ?? form.type}` : type?.name}</span>
        </div>
      </div>

      {overlaps.length > 0 && (
        <div role="status" className={cn('flex items-start gap-3 rounded-[14px] border px-4 py-3.5',
          blocked ? 'border-fail/40 bg-fail-bg text-fail' : 'border-warn-ic/40 bg-warn-bg text-warn')}>
          <StatusIcon status={blocked ? 'failure' : 'warning'} className="mt-px" />
          <div className="flex min-w-0 flex-col gap-0.5">
            <strong>{t('editor.overlap_title')}</strong>
            {overlaps.map((c, i) => <span key={i}>{msg(c.message)}</span>)}
            {blocked && <span>{t('editor.overlap_blocked')}</span>}
          </div>
        </div>
      )}

      {check?.leaving && (
        <LeavingBanner leaving={check.leaving} confirmLabel={t('leaving.accept_save')}
          disabled={stale || save.isPending || accept.isPending}
          onConfirm={() => saveAndAccept(check.leaving!.where)} />
      )}

      <div className="flex flex-wrap items-start gap-4">
        <div className="flex min-w-0 flex-[1_1_420px] flex-col gap-4">
          <section aria-labelledby="ed-basics" className={section}>
            <h2 id="ed-basics" className={h2}>{t('editor.basics')}</h2>
            <Field id="ed-name" label={t('editor.name')} hint={t('editor.name_hint')} error={errors.name}>
              <input type="text" value={form.name} onChange={(e) => set({ name: e.target.value })} className={input} {...describe('name')} />
            </Field>
            <div className="flex min-h-11 items-center justify-between gap-4">
              <span id="ed-enabled" className="font-semibold">{t('editor.enabled')}</span>
              <Switch on={form.enabled} labelledBy="ed-enabled" onClick={() => set({ enabled: !form.enabled })} />
            </div>
            {types.length === 0 && (
              <EmptyState level={3} icon={Package} title={t('settings.types_empty')}
                action={<Link to="/settings" className={cn(pill, 'border border-line2 text-foreground')}>{t('editor.to_settings')}</Link>}>
                {t('editor.types_empty_body')}
              </EmptyState>
            )}
            {types.length > 0 && <div role="group" aria-label={t('editor.type')} className={cardGrid}>
              {types.map((ty) => (
                <Card key={ty.id} on={ty.id === form.type} disabled={ty.state !== 'ok'} onClick={() => pickType(ty.id)}
                  title={ty.name} desc={ty.error ? msg(ty.error) : ty.state === 'needs_approval' ? t('settings.state_needs_approval') : ty.description || t(`editor.type_desc.${ty.id}`, { defaultValue: '' })} />
              ))}
            </div>}
            {type && !type.builtin && (
              <span className={hint}>
                <Trans i18nKey="editor.type_note" values={{ path: `types/${type.id}/` }}
                  components={{ code: <span className="font-mono text-[12.5px] [overflow-wrap:anywhere] text-soft" /> }} />
              </span>
            )}
          </section>

          <section aria-labelledby="ed-copy" className={section}>
            <h2 id="ed-copy" className={h2}>{t('editor.copy')}</h2>
            <SourceField label={t('editor.source')} hint={t(form.type === 'immich' ? 'editor.source_hint_immich' : 'editor.source_hint')} error={errors.source}
              value={form.source} onChange={(source) => set({ source })} />
            <div className="grid grid-cols-[repeat(auto-fit,minmax(min(200px,100%),1fr))] gap-4">
              <div className="flex min-w-0 flex-col gap-1.5">
                <Select id="ed-target_id" label={t('editor.target')} value={form.target_id} invalid={!!errors.target_id}
                  onChange={(v) => set({ target_id: v ?? '' })} options={targets.map((x) => ({ value: x.id, label: targetLabel(x) }))} />
                {errors.target_id && <span className={err}>{errors.target_id}</span>}
              </div>
              <Field id="ed-target_path" label={t('editor.target_path')} error={errors.target_path}>
                <input type="text" value={form.target_path} onChange={(e) => set({ target_path: e.target.value })} className={cn(input, mono)} {...describe('target_path')} />
              </Field>
            </div>
            {form.type === 'immich' && (
              <>
                <div className="flex flex-col gap-2">
                  <span id="ed-mode" className="font-semibold">{t('editor.immich_mode')}</span>
                  <div role="group" aria-labelledby="ed-mode" className={cardGrid}>
                    {(['recent', 'full'] as const).map((m) => (
                      <Card key={m} on={form.immich_mode === m} onClick={() => set(m === 'recent' ? { immich_mode: m, delete: false } : { immich_mode: m })}
                        title={t(`editor.mode.${m}`)} desc={t(`editor.mode.${m}_desc`)} />
                    ))}
                  </div>
                  <span className={hint}>{t('editor.mode_hint')}</span>
                </div>
                {form.immich_mode !== 'full' && (
                  <div className="flex flex-wrap items-end gap-3">
                    <Field id="ed-window" label={t('editor.window')} error={errors.window}>
                      <input type="number" min={1} value={form.window ?? ''} className={cn(input, 'w-22')} {...describe('window')}
                        onChange={(e) => set({ window: e.target.value ? Number(e.target.value) : null })} />
                    </Field>
                    <Select label={t('editor.window_unit')} hideLabel className="w-36" value={form.window_unit ?? 'months'}
                      onChange={(v) => set({ window_unit: v as Item['window_unit'] })}
                      options={(['months', 'days'] as const).map((u) => ({ value: u, label: t(`editor.unit.${u}`) }))} />
                    <span className="inline-flex min-h-11 items-center text-faint">{t('editor.back_from_today')}</span>
                  </div>
                )}
                <label className="flex min-h-11 items-start gap-3">
                  <input type="checkbox" checked={form.include_thumbs} onChange={(e) => set({ include_thumbs: e.target.checked })}
                    className="mt-0.5 size-5 shrink-0 accent-brand" />
                  <span className="flex flex-col gap-0.5">
                    <span className="font-semibold">{t('editor.thumbs')}</span>
                    <span className={hint}>{t('editor.thumbs_hint')}</span>
                  </span>
                </label>
              </>
            )}
          </section>

          <section aria-labelledby="ed-cleanup" className={cn(section, 'gap-3', form.delete && 'border-2 border-warn-ic')}>
            <h2 id="ed-cleanup" className={h2}>{t('editor.cleanup')}</h2>
            <div className="flex min-h-11 items-center justify-between gap-4">
              <span id="ed-delete" className="font-semibold">{t('editor.delete_label')}</span>
              {cloud // copy-only: one that is still on can be switched off
                ? <Switch on={form.delete} disabled={!form.delete} warn labelledBy="ed-delete" describedBy="ed-delete-note"
                    onClick={() => set({ delete: false })} />
                : form.type === 'immich' && form.immich_mode !== 'full'
                ? <Switch on={false} disabled labelledBy="ed-delete" />
                : form.delete
                ? <Switch on labelledBy="ed-delete" warn onClick={() => set({ delete: false })} />
                : <HoldConfirm variant="orange" icon={Trash2} label={t('editor.turn_on')} completeLabel={t('editor.turned_on')}
                    aria-describedby="ed-delete" className="shrink-0 px-4" onConfirm={() => set({ delete: true })} />}
            </div>
            <span id="ed-delete-note" className={cloud && form.delete ? err : hint}>
              {cloud ? msg({ code: 'cloud_delete', params: {} })
                : t(form.type === 'immich' && form.immich_mode !== 'full' ? 'editor.delete_full_only' : 'editor.delete_hint')}
            </span>
            <span className={cn('inline-flex h-[26px] items-center self-start rounded-full px-2.5 text-[12.5px] font-semibold',
              form.delete ? 'bg-warn-bg text-warn' : 'bg-ok-bg text-ok')}>
              {t(form.delete ? 'editor.mirror' : 'editor.safe')}
            </span>
          </section>

          <section aria-labelledby="ed-archive" className={cn(section, 'gap-3')}>
            <h2 id="ed-archive" className={h2}>{t('editor.archive')}</h2>
            <div className="flex min-h-11 items-center justify-between gap-4">
              <span id="ed-compress" className="font-semibold">{t('editor.compress_label')}</span>
              {/* an item that is already on can always be turned off, even when it stopped being eligible */}
              <Switch on={form.compress} disabled={!!compressWhy && !form.compress} labelledBy="ed-compress" describedBy="ed-compress-note"
                onClick={() => set({ compress: !form.compress })} />
            </div>
            <div id="ed-compress-note" className="flex flex-col gap-2">
              <span className={hint}>{t('editor.compress_hint')}</span>
              {compressWhy && <span className={form.compress ? err : hint}>{msg(compressWhy)}</span>}
              {form.compress && (
                <>
                  <span className={hint}>{t('editor.compress_latest')}</span>
                  <span className={hint}>{t('editor.compress_live')}</span>
                </>
              )}
            </div>
          </section>
        </div>

        <div className="flex min-w-0 flex-[1_1_300px] flex-col gap-4">
          <section aria-labelledby="ed-schedule-h" className={section}>
            <h2 id="ed-schedule-h" className={h2}>{t('editor.schedule')}</h2>
            <div className="flex flex-col gap-1.5">
              <SchedulePicker value={form.schedule} onChange={(schedule) => set({ schedule })} invalid={!!errors.schedule || !when} />
              {errors.schedule && <span className={err}>{errors.schedule}</span>}
              <span className="text-soft">{when ? `${when} · ${tz}` : t('msg.cron_invalid')}</span>
              <span className={hint}>{t('editor.tz_note')}</span>
            </div>
            {check?.schedule_valid && check.next_runs.length > 0 && (
              <div className="flex flex-col gap-2">
                <span id="ed-next" className="font-semibold">{t('editor.next_runs')}</span>
                <ol aria-labelledby="ed-next" className="m-0 flex list-none flex-col gap-1.5 p-0">
                  {check.next_runs.map((r) => (
                    <li key={r} className="flex items-center gap-2.5 text-soft tabular-nums">
                      <span aria-hidden className="size-1.5 rounded-full bg-accent-ink" />{runDay(r)}
                    </li>
                  ))}
                </ol>
              </div>
            )}
          </section>

          <section aria-labelledby="ed-hooks" className={section}>
            <div className="flex flex-col gap-2">
              <h2 id="ed-hooks" className={h2}>{t('editor.hooks')}</h2>
              <span className={hint}>{t('editor.hooks_hint')}</span>
            </div>
            {HOOKS.map(([key, setting]) => {
              const v = form.hooks[key]
              return (
                <div key={key} className="flex min-w-0 flex-col gap-1.5">
                  <Select id={`ed-${key}`} label={t(`editor.${key}`)} value={v ?? null} invalid={!!errors[key]}
                    onChange={(x) => set({ hooks: { ...form.hooks, [key]: x } })}
                    options={[
                      { value: null, label: t('editor.default', { script: settings[setting] || t('editor.none') }) },
                      { value: '', label: t('editor.none') },
                      ...[...new Set([...scripts, ...(v ? [v] : [])])].map((s) => ({ value: s, label: s })),
                    ]} />
                  {errors[key] && <span className={err}>{errors[key]}</span>}
                </div>
              )
            })}
          </section>

          <section aria-labelledby="ed-check" className={section}>
            <h2 id="ed-check" className={h2}>{t('editor.check')}</h2>
            {check && (
              <>
                <ul className="m-0 flex list-none flex-col gap-2 p-0">
                  {check.checks.map((c, i) => (
                    <li key={i} className="flex items-start gap-2.5">
                      <StatusIcon status={LEVEL[c.level]} size={18} className="mt-0.5" />
                      <span className="text-soft"><span className="sr-only">{t(`editor.level.${c.level}`)}: </span>{msg(c.message)}</span>
                    </li>
                  ))}
                </ul>
                <div className="flex flex-col gap-2">
                  <span id="ed-folders" className="font-semibold">{t('editor.folders')}</span>
                  <ul aria-labelledby="ed-folders" className="m-0 flex list-none flex-col gap-1 p-0 font-mono text-[12.5px]">
                    {check.folders.map((f) => (
                      <li key={f.path} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 rounded-lg bg-panel2 px-2.5 py-1.5 text-soft">
                        <span className="[overflow-wrap:anywhere]">{f.path}</span>
                        <span className="font-sans text-xs text-faint">{t(`editor.tag.${f.tag}`)}</span>
                      </li>
                    ))}
                  </ul>
                  <span className={hint}>{t('editor.folders_note')}</span>
                </div>
              </>
            )}
            {saved && (
              <div className="flex flex-wrap gap-2">
                <Link to={`/items/${form.id}/plan`} className={cn(pill, 'border border-line2 text-foreground')}>{t('editor.preview')}</Link>
                <button type="button" disabled={dry.isPending} onClick={startDry}
                  className={cn(pill, 'border border-line2 bg-transparent text-foreground disabled:opacity-50')}>
                  {t('editor.dry_run')}
                </button>
              </div>
            )}
          </section>
        </div>
      </div>

      <div data-sticky-bar className="sticky bottom-0 -mx-[clamp(16px,4vw,32px)] border-t border-line bg-background px-[clamp(16px,4vw,32px)] py-3">
        {save.error && !Object.keys(errors).length && (
          <p role="alert" className="mt-0 mb-2 text-fail">{t('editor.save_failed', { error: save.error.message })}</p>
        )}
        {accept.error && <p role="alert" className="mt-0 mb-2 text-fail">{t('leaving.failed_saved', { error: accept.error.message })}</p>}
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          {saved ? (
            <HoldConfirm icon={Trash2} label={t('editor.delete')} completeLabel={t('editor.deleted')}
              onConfirm={() => del.mutate(form.id, { onSuccess: () => navigate('/') })}
              className="border-alert-btn bg-transparent px-4 text-fail hover:bg-fail-bg" />
          ) : <span />}
          <div className="flex gap-2">
            <Link to="/" className={cn(pill, 'text-soft')}>{t('editor.cancel')}</Link>
            <button type="button" disabled={save.isPending || accept.isPending} onClick={() => store(() => navigate('/'))}
              className={cn(pill, 'border-0 bg-brand px-6 text-white disabled:opacity-50')}>
              {t('editor.save')}
            </button>
          </div>
        </div>
      </div>
    </>
  )
}

function Field({ id, label, hint: h, error, children }: { id: string; label: string; hint?: string; error?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-semibold text-soft">{label}</label>
      {children}
      {h && <span id={`${id}-hint`} className={hint}>{h}</span>}
      {error && <span id={`${id}-err`} className={err}>{error}</span>}
    </div>
  )
}

function Switch({ on, warn, disabled, labelledBy, describedBy, onClick }: {
  on: boolean; warn?: boolean; disabled?: boolean; labelledBy: string; describedBy?: string; onClick?: () => void
}) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-labelledby={labelledBy} aria-describedby={describedBy} onClick={onClick} disabled={disabled}
      className="inline-flex h-11 disabled:opacity-50 w-14 shrink-0 items-center justify-center border-0 bg-transparent p-0">
      <span className={cn('flex h-8 w-[52px] items-center rounded-full p-[3px]',
        on ? 'justify-end' : 'justify-start', on ? (warn ? 'bg-[#b45309]' : 'bg-brand') : 'bg-field-line')}>
        <span className="size-[26px] rounded-full bg-white" />
      </span>
    </button>
  )
}

function Card({ on, disabled, title, desc, onClick }: { on: boolean; disabled?: boolean; title: string; desc: string; onClick: () => void }) {
  return (
    <button type="button" aria-pressed={on} disabled={disabled} onClick={onClick}
      className={cn('flex min-h-11 flex-col gap-1 rounded-xl border-2 px-3.5 py-3 text-left text-foreground disabled:opacity-60',
        on ? 'border-accent-ink bg-accent' : 'border-line bg-panel')}>
      <span className="font-semibold">{title}</span>
      {desc && <span className="text-[13px] text-faint">{desc}</span>}
    </button>
  )
}
