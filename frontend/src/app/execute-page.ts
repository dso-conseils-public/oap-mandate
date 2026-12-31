import { Component, DestroyRef, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { Router, RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';
import { Api, ApiErrorBody, ExecutionLine, InputField, toApiError } from './api';
import { ErrorPanel } from './error-panel';
import { LocalHistory, SessionService } from './session';
import { OptionsState, ValueEditor, fallbackType, isEmptyValue } from './value-editor';

function dependencies(field: InputField): string[] {
  if (field.source?.kind !== 'action') return [];
  return Object.values(field.source.action_params ?? {})
    .filter((value): value is string => typeof value === 'string' && value.startsWith('$'))
    .map(value => value.slice(1));
}

const NOT_REUSABLE = ['secure-string', 'encrypted-string', 'mime-attachment'];

@Component({
  selector: 'app-execute-page',
  imports: [MatButtonModule, RouterLink, ErrorPanel, ValueEditor],
  templateUrl: './execute-page.html',
  styles: `
    fieldset { display: grid; gap: 1rem; margin: 0 0 1rem; padding: .75rem 1rem 1rem; border: 1px solid var(--oap-border); border-radius: 8px; }
    legend { padding: 0 .4rem; font-weight: 600; color: var(--oap-muted); }
    form { display: grid; gap: .5rem; }
    .target { margin: 0; }
  `,
})
export class ExecutePage {
  private readonly api = inject(Api);
  private readonly router = inject(Router);
  private readonly history = inject(LocalHistory);
  protected readonly session = inject(SessionService);
  readonly lineId = input.required<string>();
  /** Exécution dont les entrées pré-remplissent le formulaire (bouton « Relancer »). */
  readonly from = input<string>();

  protected readonly line = signal<ExecutionLine | null>(null);
  protected readonly values = signal<Record<string, unknown>>({});
  protected readonly options = signal<Record<string, OptionsState | undefined>>({});
  protected readonly loading = signal(true);
  protected readonly busy = signal(false);
  protected readonly loadError = signal<ApiErrorBody | null>(null);
  protected readonly error = signal<ApiErrorBody | null>(null);
  protected readonly missing = signal<string[]>([]);
  protected readonly prefillFailed = signal(false);
  protected readonly groups = computed(() => {
    const groups: { name: string; fields: InputField[] }[] = [];
    for (const field of this.line()?.inputs ?? []) {
      const name = field.group ?? '';
      let group = groups.find(item => item.name === name);
      if (!group) groups.push(group = { name, fields: [] });
      group.fields.push(field);
    }
    return groups;
  });
  protected readonly fieldErrors = computed(() => {
    const errors: Record<string, string> = {};
    for (const name of this.missing()) errors[name] = 'Valeur obligatoire.';
    const fields = this.error()?.details?.['fields'];
    if (fields && typeof fields === 'object') {
      for (const [key, message] of Object.entries(fields as Record<string, string>)) {
        errors[key.split(/[.[]/)[0]] = message;
      }
    }
    return errors;
  });

  private readonly subscriptions = new Map<string, Subscription>();
  private readonly timers = new Map<string, ReturnType<typeof setTimeout>>();

  constructor() {
    effect(() => {
      const id = this.lineId();
      untracked(() => this.load(id));
    });
    inject(DestroyRef).onDestroy(() => {
      this.subscriptions.forEach(subscription => subscription.unsubscribe());
      this.timers.forEach(timer => clearTimeout(timer));
    });
  }

  protected typeOf(field: InputField) { return field.type_info ?? fallbackType(field.type); }

  private load(id: string): void {
    this.loading.set(true);
    this.loadError.set(null);
    this.prefillFailed.set(false);
    this.api.line(id).subscribe({
      next: line => {
        this.line.set(line);
        this.reset();
        this.loading.set(false);
        const from = untracked(() => this.from());
        if (from) this.prefill(from);
      },
      error: error => { this.loadError.set(toApiError(error)); this.loading.set(false); },
    });
  }

  /** Reprend les entrées d'une exécution précédente, sauf secrets et pièces jointes (non conservés). */
  private prefill(executionId: string): void {
    this.api.execution(executionId, false).subscribe({
      next: record => {
        const line = this.line();
        if (!line || record.line_id !== line.id) return;
        const values = { ...this.values() };
        for (const field of line.inputs) {
          const value = record.inputs?.[field.name];
          const info = this.typeOf(field);
          const kind = info.is_array ? info.item?.kind ?? info.kind : info.kind;
          if (value === undefined || NOT_REUSABLE.includes(kind)) continue;
          values[field.name] = structuredClone(value);
        }
        this.values.set(values);
        for (const field of line.inputs) {
          if (dependencies(field).length) this.loadOptions(field);
        }
      },
      error: () => this.prefillFailed.set(true),
    });
  }

  protected reset(): void {
    const line = this.line();
    if (!line) return;
    const values: Record<string, unknown> = {};
    for (const field of line.inputs) {
      if (field.default !== null && field.default !== undefined) values[field.name] = structuredClone(field.default);
    }
    this.values.set(values);
    this.error.set(null);
    this.missing.set([]);
    this.options.set({});
    for (const field of line.inputs) {
      if (field.source?.kind && field.source.kind !== 'free') this.loadOptions(field);
    }
  }

  protected setValue(name: string, value: unknown): void {
    this.values.update(values => ({ ...values, [name]: value }));
    if (this.missing().includes(name) && !isEmptyValue(value)) this.missing.update(list => list.filter(item => item !== name));
    for (const field of this.line()?.inputs ?? []) {
      if (!dependencies(field).includes(name)) continue;
      clearTimeout(this.timers.get(field.name));
      this.timers.set(field.name, setTimeout(() => this.loadOptions(field), 400));
    }
  }

  protected loadOptions(field: InputField, query?: string): void {
    const line = this.line();
    if (!line) return;
    const name = field.name;
    const previous = this.options()[name];
    const waiting = dependencies(field).filter(dependency => isEmptyValue(this.values()[dependency]));
    const state: OptionsState = {
      kind: field.source.kind, items: previous?.items ?? [], loading: !waiting.length, loaded: previous?.loaded ?? false,
      complete: previous?.complete ?? true, waiting_for: waiting, error: null, query: query ?? previous?.query ?? '',
    };
    this.patch(name, state);
    this.subscriptions.get(name)?.unsubscribe();
    if (waiting.length) {
      this.patch(name, { ...state, items: [], loaded: false });
      return;
    }
    this.subscriptions.set(name, this.api.options(line.id, name, this.values(), state.query).subscribe({
      next: result => this.patch(name, { ...state, items: result.items, complete: result.complete,
        waiting_for: result.waiting_for ?? [], loading: false, loaded: true }),
      error: error => this.patch(name, { ...state, loading: false, error: toApiError(error) }),
    }));
  }

  private patch(name: string, state: OptionsState): void {
    this.options.update(options => ({ ...options, [name]: state }));
  }

  protected submit(): void {
    const line = this.line();
    if (!line || this.busy()) return;
    const missing = line.inputs.filter(field => field.required && isEmptyValue(this.values()[field.name])).map(field => field.name);
    this.missing.set(missing);
    this.error.set(null);
    if (missing.length) {
      this.error.set({ code: 'validation', message: `Entrée(s) obligatoire(s) non renseignée(s) : ${missing.join(', ')}.` });
      return;
    }
    this.busy.set(true);
    this.api.execute(line.id, this.values()).subscribe({
      next: record => {
        this.busy.set(false);
        this.history.add(record.id);
        this.router.navigate(['/executions/result', record.id]);
      },
      error: error => { this.busy.set(false); this.error.set(toApiError(error)); },
    });
  }
}
