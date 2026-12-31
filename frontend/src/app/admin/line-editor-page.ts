import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { Router, RouterLink } from '@angular/router';
import {
  ActionSearch, Api, ApiErrorBody, CategoryListing, Comparison, ExecutionLine, InputField, LineKind, OptionItem,
  OutputField, SourceKind, ValueSource, WorkflowItem, toApiError,
} from '../api';
import { ErrorPanel } from '../error-panel';
import { ValueEditor, fallbackType } from '../value-editor';

type PickMode = 'id' | 'search' | 'tree';

function listText(values: unknown[]): string {
  return (values ?? []).map(value => typeof value === 'string' ? value : JSON.stringify(value)).join('\n');
}

function parseListValue(text: string, kind: string): unknown {
  const trimmed = text.trim();
  if (kind === 'number' && trimmed !== '' && !Number.isNaN(Number(trimmed))) return Number(trimmed);
  if (kind === 'boolean' && ['true', 'false'].includes(trimmed.toLowerCase())) return trimmed.toLowerCase() === 'true';
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    try { return JSON.parse(trimmed); } catch { return text; }
  }
  return text;
}

/** Reprend la configuration existante des entrées encore présentes (même nom et même type) dans la définition vRO. */
function merge(current: ExecutionLine, fresh: ExecutionLine): ExecutionLine {
  return {
    ...current,
    target_id: fresh.target_id,
    target_name: fresh.target_name,
    target_path: fresh.target_path,
    inputs: fresh.inputs.map(field => {
      const previous = current.inputs.find(item => item.name === field.name && item.type === field.type);
      return previous ? { ...previous, type_info: field.type_info } : field;
    }),
    outputs: fresh.outputs.map(field => {
      const previous = current.outputs.find(item => item.name === field.name);
      return previous ? { ...field, label: previous.label, description: previous.description || field.description } : field;
    }),
  };
}

function payload(line: ExecutionLine): ExecutionLine {
  return {
    ...line,
    inputs: line.inputs.map(({ type_info, ...field }) => field),
    outputs: line.outputs.map(({ type_info, ...field }) => field),
  };
}

@Component({
  selector: 'app-line-editor-page',
  imports: [MatButtonModule, RouterLink, ErrorPanel, ValueEditor],
  templateUrl: './line-editor-page.html',
  styleUrl: './line-editor-page.scss',
})
export class LineEditorPage {
  private readonly api = inject(Api);
  private readonly router = inject(Router);
  readonly lineId = input<string | undefined>(undefined);
  readonly kind = input<LineKind | undefined>(undefined);

  protected readonly line = signal<ExecutionLine | null>(null);
  protected readonly loading = signal(false);
  protected readonly loadError = signal<ApiErrorBody | null>(null);
  protected readonly warnings = signal<string[]>([]);
  protected readonly targetKind = signal<LineKind>('workflow');
  protected readonly picking = signal(true);
  protected readonly mode = signal<PickMode>('id');
  protected readonly reference = signal('');
  protected readonly query = signal('');
  protected readonly module = signal('');
  protected readonly workflows = signal<WorkflowItem[] | null>(null);
  protected readonly actions = signal<ActionSearch | null>(null);
  protected readonly tree = signal<CategoryListing | null>(null);
  protected readonly breadcrumb = signal<{ id: string; name: string }[]>([]);
  protected readonly searching = signal(false);
  protected readonly pickError = signal<ApiErrorBody | null>(null);
  protected readonly introspecting = signal(false);
  protected readonly saving = signal(false);
  protected readonly saveError = signal<ApiErrorBody | null>(null);
  protected readonly saved = signal('');
  protected readonly comparison = signal<Comparison | null>(null);
  protected readonly comparing = signal(false);
  protected readonly actionResults = signal<Record<string, ActionSearch>>({});
  protected readonly catalogPreview = signal<Record<string, { items: OptionItem[]; error: ApiErrorBody | null }>>({});
  protected readonly references = computed(() => (this.line()?.inputs ?? []).map(field => `$${field.name}`));
  protected readonly isNew = computed(() => !this.line()?.id);
  protected readonly sourceKinds: { value: SourceKind; label: string }[] = [
    { value: 'free', label: 'Saisie libre' },
    { value: 'list', label: 'Liste fixe de valeurs' },
    { value: 'action', label: 'Action vRO (liste calculée)' },
    { value: 'catalog', label: 'Inventaire vRO (objets du plugin)' },
  ];
  protected readonly listText = listText;

  constructor() {
    effect(() => {
      const id = this.lineId();
      const kind = this.kind();
      untracked(() => this.init(id, kind));
    });
  }

  private init(id: string | undefined, kind: LineKind | undefined): void {
    this.saved.set('');
    this.comparison.set(null);
    this.warnings.set([]);
    if (!id) {
      this.line.set(null);
      this.picking.set(true);
      this.targetKind.set(kind === 'action' ? 'action' : 'workflow');
      return;
    }
    this.loading.set(true);
    this.api.line(id).subscribe({
      next: line => {
        this.line.set(line);
        this.targetKind.set(line.kind);
        this.picking.set(false);
        this.loading.set(false);
      },
      error: error => { this.loadError.set(toApiError(error)); this.loading.set(false); },
    });
  }

  protected typeOf(field: InputField | OutputField) { return field.type_info ?? fallbackType(field.type); }

  // ------------------------------------------------------------ choix de la cible vRO
  protected setKind(kind: LineKind): void {
    this.targetKind.set(kind);
    this.workflows.set(null);
    this.actions.set(null);
    this.pickError.set(null);
    if (kind === 'action' && this.mode() === 'tree') this.mode.set('search');
  }

  protected setMode(mode: PickMode): void {
    this.mode.set(mode);
    this.pickError.set(null);
    if (mode === 'tree' && !this.tree()) this.openCategory(null);
    if (mode === 'search' && this.targetKind() === 'action' && !this.actions()) this.search();
  }

  protected search(refresh = false): void {
    this.searching.set(true);
    this.pickError.set(null);
    const done = () => this.searching.set(false);
    const fail = (error: unknown) => { this.pickError.set(toApiError(error)); done(); };
    if (this.targetKind() === 'workflow') {
      this.api.workflows(this.query()).subscribe({ next: items => { this.workflows.set(items); done(); }, error: fail });
    } else {
      this.api.actions(this.query(), this.module(), refresh).subscribe({ next: result => { this.actions.set(result); done(); }, error: fail });
    }
  }

  protected openCategory(category: { id: string; name: string } | null, depth?: number): void {
    this.searching.set(true);
    this.pickError.set(null);
    this.api.categories(category?.id ?? '').subscribe({
      next: listing => {
        this.tree.set(listing);
        if (!category) this.breadcrumb.set([]);
        else if (depth !== undefined) this.breadcrumb.update(items => items.slice(0, depth + 1));
        else this.breadcrumb.update(items => [...items, { id: category.id, name: category.name }]);
        this.searching.set(false);
      },
      error: error => { this.pickError.set(toApiError(error)); this.searching.set(false); },
    });
  }

  protected choose(reference: string): void {
    const ref = reference.trim();
    if (!ref) return;
    this.introspecting.set(true);
    this.pickError.set(null);
    this.api.introspect(this.targetKind(), ref).subscribe({
      next: result => {
        const current = this.line();
        this.line.set(current?.id ? merge(current, result.line) : result.line);
        this.warnings.set(result.warnings);
        this.picking.set(false);
        this.introspecting.set(false);
        this.saved.set('');
      },
      error: error => { this.pickError.set(toApiError(error)); this.introspecting.set(false); },
    });
  }

  // ------------------------------------------------------------ édition
  protected patchLine(patch: Partial<ExecutionLine>): void {
    this.line.update(line => line ? { ...line, ...patch } : line);
    this.saved.set('');
  }

  protected patchInput(index: number, patch: Partial<InputField>): void {
    this.line.update(line => line ? {
      ...line, inputs: line.inputs.map((field, position) => position === index ? { ...field, ...patch } : field),
    } : line);
    this.saved.set('');
  }

  protected patchSource(index: number, patch: Partial<ValueSource>): void {
    const field = this.line()?.inputs[index];
    if (field) this.patchInput(index, { source: { ...field.source, ...patch } });
  }

  protected patchOutput(index: number, patch: Partial<OutputField>): void {
    this.line.update(line => line ? {
      ...line, outputs: line.outputs.map((field, position) => position === index ? { ...field, ...patch } : field),
    } : line);
    this.saved.set('');
  }

  protected setSourceKind(index: number, kind: SourceKind): void {
    const field = this.line()?.inputs[index];
    if (!field) return;
    const info = this.typeOf(field);
    const target = info.is_array && info.item ? info.item : info;
    this.patchSource(index, { kind, catalog_type: kind === 'catalog' ? field.source.catalog_type || target.sdk_type : field.source.catalog_type });
  }

  protected setListValues(index: number, text: string): void {
    const field = this.line()?.inputs[index];
    if (!field) return;
    const info = this.typeOf(field);
    const kind = info.is_array && info.item ? info.item.kind : info.kind;
    this.patchSource(index, { values: text.split('\n').filter(item => item.trim() !== '').map(item => parseListValue(item, kind)) });
  }

  protected searchActions(field: InputField, query: string): void {
    this.api.actions(query).subscribe({
      next: result => this.actionResults.update(results => ({ ...results, [field.name]: result })),
      error: error => this.patchPreviewError(field.name, error),
    });
  }

  protected chooseAction(index: number, id: string, fqn: string): void {
    const field = this.line()?.inputs[index];
    if (!field) return;
    this.patchSource(index, { action_id: id, action_name: fqn });
    this.actionResults.update(results => { const copy = { ...results }; delete copy[field.name]; return copy; });
    this.api.introspect('action', id).subscribe({
      next: result => {
        const names = new Set((this.line()?.inputs ?? []).map(item => item.name));
        const params = { ...(this.line()?.inputs[index]?.source.action_params ?? {}) };
        for (const parameter of result.line.inputs) {
          if (!(parameter.name in params)) params[parameter.name] = names.has(parameter.name) ? `$${parameter.name}` : '';
        }
        this.patchSource(index, { action_params: params });
      },
      error: error => this.patchPreviewError(field.name, error),
    });
  }

  protected paramEntries(field: InputField): [string, string][] {
    return Object.entries(field.source.action_params ?? {}).map(([key, value]) =>
      [key, typeof value === 'string' ? value : JSON.stringify(value)]);
  }

  protected setParam(index: number, position: number, key: string, value: string): void {
    const field = this.line()?.inputs[index];
    if (!field) return;
    const entries = this.paramEntries(field);
    entries[position] = [key, value];
    this.patchSource(index, { action_params: Object.fromEntries(entries) });
  }

  protected addParam(index: number): void {
    const field = this.line()?.inputs[index];
    if (!field) return;
    const params = { ...field.source.action_params };
    let name = 'param';
    for (let counter = 2; name in params; counter++) name = `param${counter}`;
    params[name] = '';
    this.patchSource(index, { action_params: params });
  }

  protected removeParam(index: number, key: string): void {
    const field = this.line()?.inputs[index];
    if (!field) return;
    const params = { ...field.source.action_params };
    delete params[key];
    this.patchSource(index, { action_params: params });
  }

  protected testCatalog(field: InputField): void {
    const info = this.typeOf(field);
    const target = info.is_array && info.item ? info.item : info;
    const type = field.source.catalog_type || target.sdk_type || '';
    this.api.catalog(type, field.source.catalog_filter ?? '').subscribe({
      next: items => this.catalogPreview.update(previews => ({ ...previews, [field.name]: { items, error: null } })),
      error: error => this.patchPreviewError(field.name, error),
    });
  }

  private patchPreviewError(name: string, error: unknown): void {
    this.catalogPreview.update(previews => ({ ...previews, [name]: { items: [], error: toApiError(error) } }));
  }

  // ------------------------------------------------------------ comparaison et enregistrement
  protected compare(): void {
    const line = this.line();
    if (!line?.id) return;
    this.comparing.set(true);
    this.saveError.set(null);
    this.api.compareLine(line.id).subscribe({
      next: comparison => { this.comparison.set(comparison); this.comparing.set(false); },
      error: error => { this.saveError.set(toApiError(error)); this.comparing.set(false); },
    });
  }

  protected applyComparison(): void {
    const line = this.line();
    const comparison = this.comparison();
    if (!line || !comparison) return;
    this.line.set(merge(line, comparison.definition.line));
    this.warnings.set(comparison.definition.warnings);
    this.comparison.set(null);
    this.saved.set('');
  }

  protected save(): void {
    const line = this.line();
    if (!line || this.saving()) return;
    this.saving.set(true);
    this.saveError.set(null);
    const request = line.id ? this.api.updateLine(payload(line)) : this.api.createLine(payload(line));
    request.subscribe({
      next: savedLine => {
        this.saving.set(false);
        if (!line.id) {
          this.router.navigate(['/admin/lines', savedLine.id], { replaceUrl: true });
        } else {
          this.line.update(current => current ? { ...current, updated_at: savedLine.updated_at } : current);
          this.saved.set('Ligne enregistrée.');
        }
      },
      error: error => { this.saving.set(false); this.saveError.set(toApiError(error)); },
    });
  }
}
