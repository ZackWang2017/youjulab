import { analysisWeb, remoteJson, remoteStream } from '../remote/client';
import { office } from '../office-client/client';

export type ValuationView = 'analyses' | 'operations' | 'favorites';
export type IndicatorStatus = 'ok' | 'missing_inputs' | 'calc_error';

export interface IndicatorSourceItem {
  code: string;
  name: string;
  value: number;
}

export interface IndicatorInput {
  key: string;
  label: string;
  value: number | null;
  items: IndicatorSourceItem[];
}

export interface IndicatorValue {
  /** 多数指标是数值；现金流画像是企业类型的名称。 */
  value: number | string | null;
  status: IndicatorStatus;
  missing: string[];
  inputs: IndicatorInput[];
}

export interface Indicator {
  id: string;
  name: string;
  unit: string;
  formula: string;
  note: string;
  values: IndicatorValue[];
}

export interface Period {
  fiscal_year: number;
  report_period: string;
  label: string;
}

/** 初步分析结果；periods 新的在前，indicators[].values 与 periods 一一对应。 */
export interface Preliminary {
  ticker_code: string;
  security_name: string;
  market_code: string;
  market_class: string;
  market_label: string;
  currency: string;
  amount_unit: string;
  generated_at: string;
  data_note: string;
  periods: Period[];
  indicators: Indicator[];
}

export interface AiResult {
  rating: string;
  summary: string;
  analysis: string;
  highlights: string[];
  risks: string[];
  follow_up: string[];
  thinking?: string;
  model_name?: string;
  updated_at?: string;
}

export interface AnalysisHighlight {
  id: string;
  name: string;
  unit: string;
  value: number | null;
}

export interface AnalysisSummary {
  id: number;
  name: string;
  ticker_code: string;
  security_name: string;
  market_code: string;
  market_class: string;
  currency: string;
  status: 'draft' | 'preliminary' | string;
  summary: { period?: string; highlights?: AnalysisHighlight[] };
  favorite_group_id: number | null;
  favorited: boolean;
  in_pool: boolean;
  analyzed_at: string;
  created_at: string;
  updated_at: string;
}

export interface Analysis extends AnalysisSummary {
  preliminary: Partial<Preliminary>;
  ai: { overall?: AiResult; items?: Record<string, AiResult> };
}

export interface FavoriteGroup {
  id: number;
  name: string;
  is_default: boolean;
}

const base = '/api/analysis/tang/analyses';
const post = (body?: unknown): RequestInit => ({ method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) });

export const valuationApi = {
  list: (favoritesOnly = false) =>
    remoteJson<{ analyses: AnalysisSummary[]; groups: FavoriteGroup[] }>(`${base}${favoritesOnly ? '?favorite=1' : ''}`),
  get: (id: number) => remoteJson<Analysis>(`${base}/${id}`),
  create: (body: { name: string; ticker_code: string; security_name: string }) => remoteJson<Analysis>(base, post(body)),
  remove: (id: number) => remoteJson<{ ok: boolean }>(`${base}/${id}`, { method: 'DELETE' }),
  /** 第一步：初步分析。库里没有财报时会先下载，可能要几十秒。 */
  preliminary: (id: number) => remoteJson<Analysis>(`${base}/${id}/preliminary`, post()),
  dismissNote: (id: number, note: string) => remoteJson<Analysis>(`${base}/${id}/dismiss-note`, post({ note })),
  favorite: (id: number, favorited: boolean) => remoteJson<Analysis>(`${base}/${id}/favorite`, post({ favorited })),
  pool: (id: number, inPool: boolean) => remoteJson<Analysis>(`${base}/${id}/pool`, post({ in_pool: inPool })),
};

export const valuationSkills = {
  /** indicator_id 为空表示整体解析。 */
  analyze: (body: { analysis_id: number; indicator_id?: string }, onEvent: (event: Record<string, any>) => void) =>
    (analysisWeb() ? remoteStream('/api/assistant/valuation/tang/analyze', body, onEvent) : office.stream('/assistant/valuation/tang/analyze', body, onEvent)),
};
