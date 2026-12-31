import { Component, computed, input, model, output, signal } from '@angular/core';
import { ApiErrorBody, OptionItem, SourceKind, TypeInfo } from './api';
import { ErrorPanel } from './error-panel';

export interface OptionsState {
  kind: SourceKind;
  items: OptionItem[];
  loading: boolean;
  loaded: boolean;
  complete: boolean;
  waiting_for: string[];
  error: ApiErrorBody | null;
  query: string;
}

const MAX_FILE_BYTES = 20 * 1024 * 1024;

export function fallbackType(raw: string): TypeInfo {
  return { raw, kind: 'string', widget: 'text', is_array: false, item: null, sdk_type: null, namespace: null,
    composite_name: null, fields: [], supported: true };
}

export function isEmptyValue(value: unknown): boolean {
  if (value === null || value === undefined || value === '') return true;
  if (Array.isArray(value)) return value.length === 0;
  if (typeof value === 'object') return Object.keys(value as object).length === 0;
  return false;
}

export function sameValue(a: unknown, b: unknown): boolean {
  if (a && b && typeof a === 'object' && typeof b === 'object' && 'id' in a && 'id' in b) {
    return String((a as { id: unknown }).id) === String((b as { id: unknown }).id);
  }
  return JSON.stringify(a) === JSON.stringify(b);
}

function display(value: unknown): string {
  if (value === null || value === undefined) return '';
  return typeof value === 'string' ? value : JSON.stringify(value);
}

function pad(value: number): string { return String(value).padStart(2, '0'); }

/**
 * Éditeur d'une valeur vRO selon son type analysé par le backend (widget).
 * Récursif pour les tableaux (Array/...) et les types composites.
 * Avec une source (liste, action, inventaire), propose les valeurs calculées côté serveur
 * et, pour un objet vRO, permet aussi la saisie directe de son identifiant.
 */
@Component({
  selector: 'app-value-editor',
  imports: [ErrorPanel],
  templateUrl: './value-editor.html',
  styles: `
    :host { display: block; }
    .array, .composite { display: grid; gap: .5rem; padding: .5rem .75rem; border-left: 3px solid var(--oap-accent-soft); }
    .array-item, .kv-row { display: flex; gap: .5rem; align-items: start; }
    .array-item > app-value-editor { flex: 1; }
    .kv-row input { flex: 1; }
    .checklist { display: grid; gap: .25rem; max-height: 14rem; overflow: auto; padding: .4rem .6rem; border: 1px solid var(--oap-border); border-radius: 6px; background: var(--oap-surface); }
    .meta { margin-top: .25rem; }
  `,
})
export class ValueEditor {
  readonly type = input.required<TypeInfo>();
  readonly value = model<any>(null);
  readonly options = input<OptionsState | null>(null);
  readonly inputId = input<string>('');
  readonly search = output<string>();
  readonly reload = output<void>();

  protected readonly manual = signal(false);
  protected readonly fileError = signal('');
  protected readonly useOptions = computed(() => !!this.options() && !this.manual());
  protected readonly text = computed(() => display(this.value()));
  protected readonly arrayValue = computed<any[]>(() => {
    const value = this.value();
    return Array.isArray(value) ? value : isEmptyValue(value) ? [] : [value];
  });
  protected readonly rows = computed<{ key: string; value: string }[]>(() => {
    const value = this.value();
    if (Array.isArray(value)) return value.map(row => ({ key: String(row?.key ?? ''), value: display(row?.value) }));
    if (value && typeof value === 'object') return Object.entries(value).map(([key, item]) => ({ key, value: display(item) }));
    return [];
  });
  protected readonly localDate = computed(() => {
    const value = this.value();
    if (!value) return '';
    const date = new Date(String(value));
    if (Number.isNaN(date.getTime())) return '';
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  });
  protected readonly currentOutsideList = computed(() => {
    const value = this.value();
    if (isEmptyValue(value) || Array.isArray(value)) return false;
    return !(this.options()?.items ?? []).some(item => sameValue(item.value, value));
  });
  protected readonly currentLabel = computed(() => {
    const value = this.value();
    return value && typeof value === 'object' ? String(value.displayValue ?? value.id ?? display(value)) : display(value);
  });

  // ------------------------------------------------------------ listes de valeurs
  protected isPicked(item: OptionItem): boolean {
    const value = this.value();
    return Array.isArray(value) ? value.some(entry => sameValue(entry, item.value)) : sameValue(value, item.value);
  }

  protected pickIndex(raw: string): void {
    if (raw === 'current') return;
    const item = raw === '' ? null : this.options()?.items[Number(raw)];
    this.value.set(item ? structuredClone(item.value) : null);
  }

  protected togglePick(item: OptionItem, checked: boolean): void {
    const current = this.arrayValue().filter(entry => !sameValue(entry, item.value));
    this.value.set(checked ? [...current, structuredClone(item.value)] : current);
  }

  protected submitSearch(event: Event, query: string): void {
    event.preventDefault();
    this.search.emit(query);
  }

  // ------------------------------------------------------------ saisie libre
  protected setText(text: string): void { this.value.set(text); }

  protected setNumber(raw: string): void {
    this.value.set(raw === '' ? null : Number(raw));
  }

  protected setDate(local: string): void {
    const date = local ? new Date(local) : null;
    this.value.set(date && !Number.isNaN(date.getTime()) ? date.toISOString() : null);
  }

  protected setItem(index: number, item: unknown): void {
    const items = [...this.arrayValue()];
    items[index] = item;
    this.value.set(items);
  }

  protected addItem(): void {
    const item = this.type().item;
    const empty = item?.widget === 'composite' || item?.widget === 'object' || item?.widget === 'keyvalue' ? {} : null;
    this.value.set([...this.arrayValue(), empty]);
  }

  protected removeItem(index: number): void {
    this.value.set(this.arrayValue().filter((_, position) => position !== index));
  }

  protected setRow(index: number, part: 'key' | 'value', text: string): void {
    const rows = this.rows().map(row => ({ ...row }));
    rows[index][part] = text;
    this.value.set(rows);
  }

  protected addRow(): void { this.value.set([...this.rows(), { key: '', value: '' }]); }

  protected removeRow(index: number): void { this.value.set(this.rows().filter((_, position) => position !== index)); }

  protected objectField(name: string): string {
    const value = this.value();
    if (typeof value === 'string') return name === 'id' ? value : '';
    return value && typeof value === 'object' ? display(value[name]) : '';
  }

  protected setObjectField(name: string, text: string): void {
    const value = this.value();
    const current = typeof value === 'string' ? { id: value } : value && typeof value === 'object' ? { ...value } : {};
    current[name] = text;
    current.type = this.type().sdk_type ?? current.type;
    if (!current.id && !current.displayValue) this.value.set(null);
    else this.value.set(current);
  }

  protected compositeField(name: string): unknown {
    const value = this.value();
    return value && typeof value === 'object' ? value[name] ?? null : null;
  }

  protected setCompositeField(name: string, item: unknown): void {
    const value = this.value();
    this.value.set({ ...(value && typeof value === 'object' ? value : {}), [name]: item });
  }

  protected readFile(files: FileList | null): void {
    this.fileError.set('');
    const file = files?.[0];
    if (!file) { this.value.set(null); return; }
    if (file.size > MAX_FILE_BYTES) {
      this.fileError.set(`Fichier trop volumineux (${Math.round(file.size / 1048576)} Mo, maximum 20 Mo).`);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result ?? '');
      this.value.set({ name: file.name, mimeType: file.type || 'application/octet-stream',
        content: result.slice(result.indexOf(',') + 1) });
    };
    reader.onerror = () => this.fileError.set('Lecture du fichier impossible.');
    reader.readAsDataURL(file);
  }
}
