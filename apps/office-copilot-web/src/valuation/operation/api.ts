import { analysisWeb, remoteJson, remoteStream } from '../../remote/client';
import { office } from '../../office-client/client';

export interface Period { id: string; year: number; quarter: number; label: string; reported: boolean }
export interface Cell { value: number | null; status?: string; note?: string; source?: string; [key: string]: unknown }
export interface Row { id: string; name: string; category: string; cells: Record<string, Cell>; original_name?: string; source_type?: 'standard' | 'company' | 'model'; hidden?: boolean }
export type DisplayMode = 'amount' | 'yoy' | 'qoq';
export interface Rate { value: number | null; base_period: string | null; base_value: number | null; note: string; forecast: boolean }
export interface Comparisons { version: number; unit: string; rows: Record<string, Record<string, { yoy: Rate; qoq: Rate }>> }
export interface Model { id: string; name: string; version: string; note: string; parameters: Array<{ id: string; label: string; unit: string; min?: number; max?: number }> }
export interface Point { row_id: string; period?: string; name?: string; value: number; formula?: string; origin?: Record<string, unknown>; inputs?: unknown }
export interface Forecast { id: number; created_at: string; comparisons?: Comparisons; snapshot: { mode: string; scenario: string; period: string; points: Point[]; assumptions: string; [key: string]: unknown } }
export interface OperationSummary { id: number; name: string; ticker_code: string; security_name: string; years: number; quarters: boolean; favorited: boolean; revision: number; updated_at: string }
export interface Operation extends OperationSummary {
  report_revision?: number;
  models: Model[]; forecasts: Forecast[];
  snapshot: { year?: number; periods?: Period[]; rows?: Row[]; currency?: string; notes?: string[]; targets?: Record<string, string>; updated_at?: string; basis?: string; comparisons?: Comparisons };
}
export interface Request {
  revision: number; mode: string; period: string; assumptions: string; scenario: string;
  model_id?: string; parameters?: Record<string, number>; points?: Point[];
  source?: { institution: string; url: string; published_at: string; kind: string };
}
export interface Preview { points: Point[]; [key: string]: unknown }
const base = '/api/analysis/company/operations';
const post = (body: unknown) => ({ method: 'POST', body: JSON.stringify(body) });
export const operationApi = {
  list: () => remoteJson<{ analyses: OperationSummary[] }>(base),
  get: (id: number) => remoteJson<Operation>(`${base}/${id}`),
  create: (body: unknown) => remoteJson<Operation>(base, post(body)),
  refresh: (id: number) => remoteJson<Operation>(`${base}/${id}/refresh`, post({})),
  dismissNotes: (id: number, notes: string[]) => remoteJson<Operation>(`${base}/${id}/dismiss-notes`, post({ notes })),
  reportItems: (id: number, body: { revision: number; report_revision: number; updates: Array<{ id: string; name: string; hidden: boolean }>; additions: Array<{ name: string; category: string }> }) => remoteJson<Operation>(`${base}/${id}/report-items`, post(body)),
  preview: (id: number, body: Request) => remoteJson<Preview>(`${base}/${id}/preview`, post(body)),
  commit: (id: number, body: Request) => remoteJson<Operation>(`${base}/${id}/commit`, post(body)),
  favorite: (id: number, favorited: boolean) => remoteJson<Operation>(`${base}/${id}/favorite`, post({ favorited })),
  remove: (id: number) => remoteJson(`${base}/${id}`, { method: 'DELETE' }),
  skill: (body: Record<string, unknown>, onEvent: (event: Record<string, any>) => void) =>
    analysisWeb() ? remoteStream('/api/assistant/company/operation', body, onEvent) : office.stream('/assistant/company/operation', body, onEvent),
};
