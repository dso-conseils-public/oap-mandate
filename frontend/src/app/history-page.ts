import { DatePipe } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { RouterLink } from '@angular/router';
import { Api, ApiErrorBody, ExecutionRecord, toApiError } from './api';
import { ErrorPanel } from './error-panel';
import { FINAL_STATES, duration, stateLabel } from './states';
import { LocalHistory, SessionService } from './session';

const REFRESH_UNFINISHED_MAX = 10;

@Component({
  selector: 'app-history-page',
  imports: [DatePipe, MatButtonModule, RouterLink, ErrorPanel],
  template: `
    <main>
      <h1>Historique des exécutions</h1>
      <p class="lead">
        @if (scope() === 'all') { Toutes les exécutions conservées par le serveur ({{ session.info().storage === 'volume' ? 'volume persistant' : 'mémoire, perdues au redémarrage' }}). }
        @else { Exécutions lancées depuis ce navigateur. }
      </p>
      <div class="toolbar-row">
        @if (session.isAdmin()) {
          <label class="check"><input type="radio" name="scope" [checked]="scope() === 'all'" (change)="scope.set('all')"> Toutes</label>
          <label class="check"><input type="radio" name="scope" [checked]="scope() === 'mine'" (change)="scope.set('mine')"> Ce navigateur</label>
        }
        <input class="plain filter" type="search" placeholder="Filtrer" aria-label="Filtrer" [value]="filter()"
          (input)="filter.set($any($event.target).value)">
        <span class="grow"></span>
        <button mat-button type="button" (click)="load()" [disabled]="loading()">↻ Actualiser</button>
      </div>
      @if (history.error()) { <p class="alert warn">{{ history.error() }}</p> }
      <app-error-panel [error]="error()" />
      @if (loading()) {
        <p role="status">Chargement…</p>
      } @else if (visible().length === 0 && !error()) {
        <p class="muted">Aucune exécution.</p>
      } @else {
        <div class="card table-scroll">
          <table class="data">
            <thead><tr><th>Début</th><th>Ligne</th><th>Type</th><th>État</th><th>Durée</th><th>Lancé par</th></tr></thead>
            <tbody>
              @for (record of visible(); track record.id) {
                <tr>
                  <td><a [routerLink]="['/executions/result', record.id]">{{ record.started_at | date: 'dd/MM/yyyy HH:mm:ss' }}</a></td>
                  <td class="wrap">{{ record.line_name }}</td>
                  <td>{{ record.kind === 'workflow' ? 'Workflow' : 'Action' }}</td>
                  <td><span class="chip" [class]="record.state">{{ stateLabel(record.state) }}</span>
                    @if (record.error) { <div class="small field-error">{{ record.error.message }}</div> }</td>
                  <td>{{ duration(record.started_at, record.ended_at) }}</td>
                  <td>{{ record.started_by }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    </main>
  `,
  styles: `.filter { max-width: 18rem; }`,
})
export class HistoryPage {
  private readonly api = inject(Api);
  protected readonly history = inject(LocalHistory);
  protected readonly session = inject(SessionService);
  protected readonly scope = signal<'all' | 'mine'>('mine');
  protected readonly records = signal<ExecutionRecord[]>([]);
  protected readonly loading = signal(true);
  protected readonly error = signal<ApiErrorBody | null>(null);
  protected readonly filter = signal('');
  protected readonly visible = computed(() => {
    const filter = this.filter().trim().toLowerCase();
    return this.records().filter(record => !filter
      || `${record.line_name} ${record.target_name} ${record.state} ${record.started_by}`.toLowerCase().includes(filter));
  });
  protected readonly stateLabel = stateLabel;
  protected readonly duration = duration;

  constructor() {
    effect(() => {
      if (this.session.isAdmin()) untracked(() => this.scope.set('all'));
    });
    effect(() => {
      this.scope();
      this.session.isAdmin();
      untracked(() => this.load());
    });
  }

  protected load(): void {
    const all = this.scope() === 'all' && this.session.isAdmin();
    const ids = all ? [] : this.history.ids();
    this.loading.set(true);
    this.error.set(null);
    if (!all && ids.length === 0) {
      this.records.set([]);
      this.loading.set(false);
      return;
    }
    (all ? this.api.adminExecutions() : this.api.executions(ids)).subscribe({
      next: records => {
        if (!all) {
          const order = new Map(ids.map((id, index) => [id, index]));
          records.sort((a, b) => (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0));
          this.history.keepOnly(records.map(record => record.id));
        }
        this.records.set(records);
        this.loading.set(false);
        this.refreshUnfinished(records);
      },
      error: error => { this.error.set(toApiError(error)); this.loading.set(false); },
    });
  }

  /** La liste renvoie l'état mémorisé : on actualise auprès de VCFA les quelques exécutions encore actives. */
  private refreshUnfinished(records: ExecutionRecord[]): void {
    for (const record of records.filter(item => !FINAL_STATES.has(item.state)).slice(0, REFRESH_UNFINISHED_MAX)) {
      this.api.execution(record.id, true).subscribe({
        next: updated => this.records.update(list => list.map(item => item.id === updated.id ? updated : item)),
        error: () => undefined,
      });
    }
  }
}
