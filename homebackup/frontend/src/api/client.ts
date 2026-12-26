import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { components } from './schema'
import { msg } from '@/lib/messages'

type S = components['schemas']
export type Item = S['Item']
export type ItemView = S['ItemView']
export type ItemCheck = S['ItemCheck']
export type RunSummary = S['RunSummary']
export type RunDetail = S['RunDetail']
export type RunWithLog = S['RunWithLog']
export type StepResult = S['StepResult']
export type Step = S['Step']
export type LogLine = S['LogLine']
export type Plan = S['Plan']
export type Status = S['Status']
export type Progress = S['Progress']
export type RunPage = S['RunPage']
export type Target = S['Target']
export type TargetIn = S['TargetIn']
export type TargetView = S['TargetView']
export type TargetTest = S['TargetTest']
export type Device = S['Device']
export type Settings = S['Settings']
export type ConfigStatus = S['ConfigStatus']
export type BackupType = S['BackupType']
export type Result = RunSummary['status']
export type Message = S['Message']
export type Listing = S['Listing']
export type Entry = S['Entry']
export type RestoreItem = S['RestoreItem']
export type RestoreSpace = S['RestoreSpace']
export type Leaving = S['Leaving']

const isMessage = (d: unknown): d is Message => typeof d === 'object' && d !== null && typeof (d as Message).code === 'string'

/** A failed API call; `detail` is FastAPI's error body (a string, or a list of field errors for 422). */
export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, detail: unknown) {
    // a 409 can carry a language-neutral message `{ code, params }` (for example target_busy): show it translated
    super(typeof detail === 'string' ? detail : isMessage(detail) ? msg(detail) : `HTTP ${status}`)
    this.status = status
    this.detail = detail
  }
}

// Relative URLs: the app lives under HA's Ingress token path, which we never need to know.
async function call<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {}
  const res = await fetch(`api/v1/${path}`, json === undefined ? rest : {
    ...rest, body: JSON.stringify(json), headers: { 'Content-Type': 'application/json' },
  })
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    throw new ApiError(res.status, body?.detail ?? body)
  }
  return (res.status === 204 ? undefined : res.json()) as Promise<T>
}

/** Field errors from a 422, keyed by field name: `{ schedule: 'Value error, ...' }`. */
export function fieldErrors(e: unknown): Record<string, string> {
  if (!(e instanceof ApiError) || !Array.isArray(e.detail)) return {}
  return Object.fromEntries(e.detail.map((d: { loc: (string | number)[]; msg: string }) => [String(d.loc.at(-1)), d.msg]))
}

// --- reads -----------------------------------------------------------------------------
// Polling, not a live stream: proxies between the browser and HA (e.g. corporate web gateways) break long-lived streams.
export const useStatus = () => useQuery({
  queryKey: ['status'], queryFn: () => call<Status>('status'),
  refetchInterval: (q) => (q.state.data?.running.length ? 2_000 : 10_000),
})
export const useItems = () => useQuery({ queryKey: ['items'], queryFn: () => call<ItemView[]>('items'), refetchInterval: 15_000 })
export const useItem = (id: string | undefined) =>
  useQuery({ queryKey: ['item', id], queryFn: () => call<Item>(`items/${id}`), enabled: !!id })
export const usePlan = (id: string | undefined) =>
  useQuery({ queryKey: ['plan', id], queryFn: () => call<Plan>(`items/${id}/plan`), enabled: !!id })
export const useTargets = (enabled = true) =>
  useQuery({ queryKey: ['targets'], queryFn: () => call<TargetView[]>('targets'), enabled })
export const useDevices = () => useQuery({ queryKey: ['devices'], queryFn: () => call<Device[]>('devices') })
export const useSettings = () => useQuery({ queryKey: ['settings'], queryFn: () => call<Settings>('settings') })
export const useConfigStatus = () => useQuery({ queryKey: ['config'], queryFn: () => call<ConfigStatus>('config') })
export const useTypes = () => useQuery({ queryKey: ['types'], queryFn: () => call<BackupType[]>('types') })
/** One folder of the source folders; no path = the list of source roots. */
export const useBrowse = (path: string | null, enabled = true) => useQuery({
  queryKey: ['browse', path], queryFn: () => call<Listing>(path ? `browse?path=${encodeURIComponent(path)}` : 'browse'), enabled,
})
export const useScripts = () => useQuery({ queryKey: ['scripts'], queryFn: () => call<string[]>('scripts') })

export function useRuns(params: { item_id?: string; status?: Result; limit: number }) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)]))
  return useQuery({ queryKey: ['runs', params], queryFn: () => call<RunPage>(`runs?${q}`), placeholderData: (prev) => prev })
}

/** A run with its steps and log; polls while it is still running. */
export const useRun = (id: string | undefined) => useQuery({
  queryKey: ['run', id], queryFn: () => call<RunWithLog>(`runs/${id}`), enabled: !!id,
  refetchInterval: (q) => (q.state.data?.run.status === 'running' ? 2_000 : false),
})

/** Every item of the target and why one cannot be restored; nothing is mounted. */
export const useRestoreItems = (targetId: string, enabled: boolean) => useQuery({
  queryKey: ['restore', targetId], queryFn: () => call<RestoreItem[]>(`targets/${targetId}/restore`), enabled,
})

/** Checks and schedule preview for unsaved editor values (nothing is stored). */
export const useItemCheck = (item: Item | undefined) => useQuery({
  queryKey: ['check', item], queryFn: () => call<ItemCheck>('items/check', { method: 'POST', json: item }),
  enabled: !!item, placeholderData: (prev) => prev,
})

// --- writes ------------------------------------------------------------------------------
function useInvalidating<V, R = unknown>(fn: (v: V) => Promise<R>) {
  const qc = useQueryClient()
  return useMutation({ mutationFn: fn, onSettled: () => qc.invalidateQueries() })
}

export const useRunNow = () => useInvalidating((itemId: string) => call<Status>(`items/${itemId}/run`, { method: 'POST' }))
export const useDryRun = () =>
  useInvalidating((itemId: string) => call<Status>(`items/${itemId}/run?dry_run=true`, { method: 'POST' }))
export const useCancelRun = () => useInvalidating((runId: string) => call<Status>(`runs/${runId}/cancel`, { method: 'POST' }))

// both answer with the run to follow with useRun
export const useRestoreDryRun = () => useInvalidating((targetId: string) =>
  call<S['RestoreStarted']>(`targets/${targetId}/restore/dry-run`, { method: 'POST' }))
export const useStartRestore = () => useInvalidating(({ targetId, ...body }: S['RestoreStart'] & { targetId: string }) =>
  call<S['RestoreStarted']>(`targets/${targetId}/restore`, { method: 'POST', json: body }))

export const useSaveItem = () => useInvalidating((item: Item) =>
  item.id ? call<Item>(`items/${item.id}`, { method: 'PUT', json: item }) : call<Item>('items', { method: 'POST', json: item }))
export const useDeleteItem = () => useInvalidating((id: string) => call<void>(`items/${id}`, { method: 'DELETE' }))
/** The yes to this source leaving for this destination; 409 when the item is no longer that. */
export const useAcknowledge = () => useInvalidating(({ id, ...body }: S['Acknowledge'] & { id: string }) =>
  call<Item>(`items/${id}/acknowledge`, { method: 'POST', json: body }))

export const useSaveTarget = () => useInvalidating((t: TargetIn) =>
  t.id ? call<Target>(`targets/${t.id}`, { method: 'PUT', json: t }) : call<Target>('targets', { method: 'POST', json: t }))
export const useDeleteTarget = () => useInvalidating((id: string) => call<void>(`targets/${id}`, { method: 'DELETE' }))
export const useTestTarget = () => useMutation({ mutationFn: (t: TargetIn) => call<TargetTest>('targets/test', { method: 'POST', json: t }) })

export const useSaveSettings = () => useInvalidating((s: Settings) => call<Settings>('settings', { method: 'PUT', json: s }))
export const useCheckConfig = () => useInvalidating(() => call<ConfigStatus>('config/check', { method: 'POST' }))
export const useRefreshTypes = () => useInvalidating(() => call<BackupType[]>('types/refresh', { method: 'POST' }))
export type TypeSource = S['TypeSource']
/** The exact bytes an approval covers; fetched only when the user opens "Show code". */
export const useTypeSource = (id: string, enabled: boolean) => useQuery({
  queryKey: ['type-source', id], queryFn: () => call<TypeSource>(`types/${id}/source`), enabled, staleTime: 0, gcTime: 0,
})
export const useApproveType = () => useInvalidating(({ id, fingerprint }: { id: string; fingerprint: string }) =>
  call<BackupType[]>(`types/${id}/approve`, { method: 'POST', json: { fingerprint } }))
export const useRevokeType = () => useInvalidating((id: string) => call<BackupType[]>(`types/${id}/approve`, { method: 'DELETE' }))

