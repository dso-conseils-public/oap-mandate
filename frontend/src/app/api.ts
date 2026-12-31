import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export type LineKind = 'workflow' | 'action';
export type SourceKind = 'free' | 'list' | 'action' | 'catalog';
export type Widget = 'text' | 'textarea' | 'password' | 'number' | 'toggle' | 'datetime' | 'keyvalue' | 'object'
  | 'composite' | 'file' | 'list' | 'none';

export interface TypeInfo {
  raw: string;
  kind: string;
  widget: Widget;
  is_array: boolean;
  item: TypeInfo | null;
  sdk_type: string | null;
  namespace: string | null;
  composite_name: string | null;
  fields: { name: string; type: TypeInfo }[];
  supported: boolean;
}

export interface ValueSource {
  kind: SourceKind;
  values: unknown[];
  action_id?: string | null;
  action_name?: string | null;
  action_params: Record<string, unknown>;
  catalog_type?: string | null;
  catalog_filter?: string | null;
}

export interface InputField {
  name: string;
  type: string;
  label: string;
  description: string;
  required: boolean;
  default: unknown;
  group?: string | null;
  source: ValueSource;
  type_info?: TypeInfo;
}

export interface OutputField {
  name: string;
  type: string;
  label: string;
  description: string;
  type_info?: TypeInfo;
}

export interface ExecutionLine {
  id: string;
  kind: LineKind;
  target_id: string;
  target_name: string;
  target_path: string;
  name: string;
  description: string;
  enabled: boolean;
  inputs: InputField[];
  outputs: OutputField[];
  show_system_logs: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface LineSummary {
  id: string;
  kind: LineKind;
  name: string;
  description: string;
  target_name: string;
  target_path: string;
  enabled: boolean;
  inputs: number;
  updated_at: string;
}

export interface LogEntry {
  time: string | null;
  severity: string;
  origin?: string;
  message: string;
  detail?: unknown;
}

export interface ExecutionRecord {
  id: string;
  line_id: string;
  line_name: string;
  kind: LineKind;
  target_id: string;
  target_name: string;
  vcfa_execution_id: string | null;
  state: string;
  business_state: string | null;
  current_item: string | null;
  inputs: Record<string, unknown>;
  outputs?: { name: string; type: string; value: unknown }[];
  logs?: LogEntry[];
  error: ApiErrorBody | null;
  started_by: string;
  started_at: string;
  ended_at: string | null;
  refreshed_at: string | null;
}

export interface OptionItem { value: unknown; label: string }
export interface OptionsResult { items: OptionItem[]; complete: boolean; waiting_for?: string[] }

export interface SessionInfo {
  role: 'admin' | 'anonymous';
  username: string | null;
  admin_enabled: boolean;
  application: { name: string; version: string };
  vcfa_configured: boolean;
  storage: 'volume' | 'memory';
}

export interface ApiErrorBody {
  code: string;
  message: string;
  step?: string | null;
  hint?: string | null;
  details?: Record<string, unknown> | null;
}

export interface TestStep { name: string; ok: boolean; message?: string; error?: ApiErrorBody; duration_ms?: number }
export interface TestResult { ok: boolean; steps: TestStep[]; about?: Record<string, unknown> }

export interface AdminStatus {
  application: { name: string; version: string };
  admin: { username: string; hashed_password: boolean; session_minutes: number };
  vcfa: {
    url: string | null; org: string | null; api_url: string | null; token_url: string | null;
    refresh_token_defined: boolean; verify_tls: boolean; timeouts: { connect: number; read: number };
    properties_key: string; missing: string[];
    token: { cached: boolean; obtained_at: string | null; remaining_seconds: number | null };
  };
  storage: {
    mode: string; data_dir: string | null; config_file: string | null; loaded_from: string | null;
    lines: number; executions: number; history_max: number; unsaved_changes: boolean; warnings: string[];
  };
  sources: Record<string, string>;
}

export interface TraceEntry {
  time: string; step: string; method: string; url: string; status: number | null; duration_ms: number; error: string | null;
}

export interface WorkflowItem {
  id: string; name: string; description?: string; category?: string; category_id?: string; version?: string;
}
export interface CategoryListing {
  category: { id: string; name: string; path?: string } | null;
  categories: { id: string; name: string; path?: string }[];
  workflows: WorkflowItem[];
}
export interface ActionItem { id: string; name: string; module: string; fqn: string; description?: string; version?: string }
export interface ActionSearch { total: number; items: ActionItem[]; modules: string[] }
export interface Introspection { line: ExecutionLine; warnings: string[]; sources: Record<string, boolean> }
export interface Comparison { added: string[]; removed: string[]; type_changed: string[]; definition: Introspection }
export interface ImportResult { added: number; updated: number; removed: number; total: number }

/** Erreur normalisée : corps {"error": {...}} du backend, ou panne réseau / proxy. */
export function toApiError(error: unknown): ApiErrorBody {
  if (error instanceof HttpErrorResponse) {
    const body = error.error;
    if (body && typeof body === 'object' && 'error' in body && body.error && typeof body.error === 'object') {
      return body.error as ApiErrorBody;
    }
    if (error.status === 0) {
      return {
        code: 'network', message: 'Le serveur OAP-MANDATE ne répond pas.',
        hint: 'Vérifier que le backend est démarré (port 3000) ou le port-forward Kubernetes.',
        details: { url: error.url },
      };
    }
    return {
      code: `http_${error.status}`, message: `Réponse HTTP ${error.status} inattendue.`,
      details: { url: error.url, body: typeof body === 'string' ? body.slice(0, 500) : body },
    };
  }
  return { code: 'client', message: error instanceof Error ? error.message : String(error) };
}

@Injectable({ providedIn: 'root' })
export class Api {
  private readonly http = inject(HttpClient);

  session(): Observable<SessionInfo> { return this.http.get<SessionInfo>('/api/session'); }
  login(username: string, password: string) { return this.http.post<{ role: string; username: string }>('/api/session/login', { username, password }); }
  logout() { return this.http.post<{ role: string }>('/api/session/logout', {}); }

  lines(kind?: LineKind): Observable<LineSummary[]> {
    return this.http.get<LineSummary[]>('/api/lines', { params: kind ? { kind } : {} });
  }
  line(id: string): Observable<ExecutionLine> { return this.http.get<ExecutionLine>(`/api/lines/${encodeURIComponent(id)}`); }
  execute(id: string, inputs: Record<string, unknown>): Observable<ExecutionRecord> {
    return this.http.post<ExecutionRecord>(`/api/lines/${encodeURIComponent(id)}/execute`, { inputs });
  }
  options(lineId: string, input: string, values: Record<string, unknown>, query = ''): Observable<OptionsResult> {
    return this.http.post<OptionsResult>(
      `/api/lines/${encodeURIComponent(lineId)}/inputs/${encodeURIComponent(input)}/options`, { values, query });
  }
  executions(ids: string[], lineId?: string): Observable<ExecutionRecord[]> {
    let params = new HttpParams().set('ids', ids.join(','));
    if (lineId) params = params.set('line_id', lineId);
    return this.http.get<ExecutionRecord[]>('/api/executions', { params });
  }
  execution(id: string, refresh = true): Observable<ExecutionRecord> {
    return this.http.get<ExecutionRecord>(`/api/executions/${encodeURIComponent(id)}`, { params: { refresh } });
  }
  cancel(id: string): Observable<ExecutionRecord> {
    return this.http.post<ExecutionRecord>(`/api/executions/${encodeURIComponent(id)}/cancel`, {});
  }

  // ------------------------------------------------------------ administration
  status(): Observable<AdminStatus> { return this.http.get<AdminStatus>('/api/admin/status'); }
  testVcfa(): Observable<TestResult> { return this.http.post<TestResult>('/api/admin/vcfa/test', {}); }
  diagnostics(): Observable<TraceEntry[]> { return this.http.get<TraceEntry[]>('/api/admin/diagnostics'); }
  workflows(q: string, category = ''): Observable<WorkflowItem[]> {
    return this.http.get<WorkflowItem[]>('/api/admin/vro/workflows', { params: { q, category } });
  }
  categories(parent = ''): Observable<CategoryListing> {
    return this.http.get<CategoryListing>('/api/admin/vro/categories', { params: { parent } });
  }
  actions(q: string, module = '', refresh = false): Observable<ActionSearch> {
    return this.http.get<ActionSearch>('/api/admin/vro/actions', { params: { q, module, refresh } });
  }
  catalog(type: string, q = ''): Observable<OptionItem[]> {
    return this.http.get<OptionItem[]>('/api/admin/vro/catalog', { params: { type, q } });
  }
  introspect(kind: LineKind, reference: string): Observable<Introspection> {
    return this.http.post<Introspection>('/api/admin/vro/introspect', { kind, reference });
  }
  describeType(type: string): Observable<TypeInfo> {
    return this.http.get<TypeInfo>('/api/admin/types/describe', { params: { type } });
  }
  adminLines(): Observable<ExecutionLine[]> { return this.http.get<ExecutionLine[]>('/api/admin/lines'); }
  createLine(line: ExecutionLine): Observable<ExecutionLine> { return this.http.post<ExecutionLine>('/api/admin/lines', line); }
  updateLine(line: ExecutionLine): Observable<ExecutionLine> {
    return this.http.put<ExecutionLine>(`/api/admin/lines/${encodeURIComponent(line.id)}`, line);
  }
  deleteLine(id: string) { return this.http.delete<void>(`/api/admin/lines/${encodeURIComponent(id)}`); }
  compareLine(id: string): Observable<Comparison> {
    return this.http.get<Comparison>(`/api/admin/lines/${encodeURIComponent(id)}/compare`);
  }
  exportConfig(format: 'file' | 'configmap', namespace = ''): Observable<string> {
    return this.http.get('/api/admin/config/export', { params: { format, namespace }, responseType: 'text' });
  }
  importConfig(content: string, mode: 'merge' | 'replace'): Observable<ImportResult> {
    return this.http.post<ImportResult>('/api/admin/config/import', { content, mode });
  }
  adminExecutions(lineId?: string): Observable<ExecutionRecord[]> {
    return this.http.get<ExecutionRecord[]>('/api/admin/executions', { params: lineId ? { line_id: lineId } : {} });
  }
}
