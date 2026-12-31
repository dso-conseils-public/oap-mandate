import { DatePipe, JsonPipe } from '@angular/common';
import { Component, DestroyRef, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';
import { Api, ApiErrorBody, ExecutionRecord, toApiError } from './api';
import { ErrorPanel } from './error-panel';
import { LocalHistory } from './session';
import { FINAL_STATES, duration, stateLabel } from './states';

@Component({
  selector: 'app-execution-page',
  imports: [DatePipe, JsonPipe, MatButtonModule, RouterLink, ErrorPanel],
  templateUrl: './execution-page.html',
  styles: `
    dl { display: grid; grid-template-columns: max-content 1fr; gap: .35rem 1rem; margin: 0; font-size: .9rem; }
    dt { color: var(--oap-muted); font-weight: 600; }
    dd { margin: 0; overflow-wrap: anywhere; }
    td.severity { white-space: nowrap; }
    tr.error-row td { color: var(--oap-error); }
    .logs { max-height: 50vh; }
    .value { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font-family: var(--oap-mono); font-size: .85rem; }
  `,
})
export class ExecutionPage {
  private readonly api = inject(Api);
  private readonly history = inject(LocalHistory);
  readonly executionId = input.required<string>();

  protected readonly record = signal<ExecutionRecord | null>(null);
  protected readonly loadError = signal<ApiErrorBody | null>(null);
  protected readonly actionError = signal<ApiErrorBody | null>(null);
  protected readonly polling = signal(false);
  protected readonly cancelling = signal(false);
  protected readonly severity = signal('');
  protected readonly finished = computed(() => FINAL_STATES.has(this.record()?.state ?? ''));
  protected readonly logs = computed(() => {
    const severity = this.severity();
    return (this.record()?.logs ?? []).filter(log => !severity || log.severity === severity);
  });
  protected readonly severities = computed(() => [...new Set((this.record()?.logs ?? []).map(log => log.severity))].sort());
  protected readonly stateLabel = stateLabel;
  protected readonly duration = duration;

  private timer: ReturnType<typeof setTimeout> | undefined;
  private subscription: Subscription | undefined;
  private startedPolling = 0;

  constructor() {
    effect(() => {
      const id = this.executionId();
      untracked(() => { this.record.set(null); this.startedPolling = Date.now(); this.load(id); });
    });
    inject(DestroyRef).onDestroy(() => this.stop());
  }

  private stop(): void {
    clearTimeout(this.timer);
    this.subscription?.unsubscribe();
    this.polling.set(false);
  }

  protected load(id = this.executionId()): void {
    this.stop();
    this.polling.set(true);
    this.subscription = this.api.execution(id, true).subscribe({
      next: record => {
        this.record.set(record);
        this.loadError.set(null);
        this.polling.set(false);
        if (!FINAL_STATES.has(record.state)) this.schedule(id);
      },
      error: error => {
        const apiError = toApiError(error);
        this.loadError.set(apiError);
        this.polling.set(false);
        if (apiError.code !== 'not_found') this.schedule(id, 10000);
      },
    });
  }

  private schedule(id: string, delay?: number): void {
    const elapsed = Date.now() - this.startedPolling;
    this.timer = setTimeout(() => this.load(id), delay ?? (elapsed < 120000 ? 3000 : 10000));
  }

  protected cancel(): void {
    const record = this.record();
    if (!record || !confirm(`Annuler l’exécution « ${record.line_name} » ?`)) return;
    this.cancelling.set(true);
    this.actionError.set(null);
    this.api.cancel(record.id).subscribe({
      next: updated => { this.record.set(updated); this.cancelling.set(false); this.load(); },
      error: error => { this.actionError.set(toApiError(error)); this.cancelling.set(false); },
    });
  }

  protected forget(): void {
    this.history.forget(this.executionId());
  }

  protected isText(value: unknown): boolean {
    return value === null || ['string', 'number', 'boolean'].includes(typeof value);
  }
}
