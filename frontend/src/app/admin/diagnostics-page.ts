import { DatePipe } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { Api, AdminStatus, ApiErrorBody, TraceEntry, toApiError } from '../api';
import { ErrorPanel } from '../error-panel';

@Component({
  selector: 'app-diagnostics-page',
  imports: [DatePipe, MatButtonModule, ErrorPanel],
  template: `
    <main>
      <h1>Diagnostic</h1>
      <p class="lead">Derniers appels vers VCFA (100 au maximum, en mémoire, sans en-têtes ni jetons).
        Le journal complet est sur la sortie standard du pod{{ status()?.storage?.data_dir ? ' et dans ' + status()?.storage?.data_dir + '/logs/mandate.log' : '' }}.</p>
      @for (warning of status()?.storage?.warnings ?? []; track warning) { <p class="alert warn">{{ warning }}</p> }
      <div class="toolbar-row">
        <label class="check"><input type="checkbox" [checked]="errorsOnly()" (change)="errorsOnly.set($any($event.target).checked)"> Erreurs uniquement</label>
        <span class="grow"></span>
        <button mat-button type="button" (click)="load()">↻ Actualiser</button>
      </div>
      <app-error-panel [error]="error()" />
      <div class="card table-scroll">
        <table class="data">
          <thead><tr><th>Heure</th><th>Étape</th><th>Requête</th><th>Statut</th><th>Durée</th></tr></thead>
          <tbody>
            @for (entry of visible(); track $index) {
              <tr>
                <td class="mono">{{ entry.time | date: 'HH:mm:ss' }}</td>
                <td>{{ entry.step }}</td>
                <td class="wrap mono small">{{ entry.method }} {{ entry.url }}
                  @if (entry.error) { <div class="field-error">{{ entry.error }}</div> }</td>
                <td><span class="chip" [class.ok]="isOk(entry)" [class.ko]="!isOk(entry)">{{ entry.status ?? 'réseau' }}</span></td>
                <td>{{ entry.duration_ms }} ms</td>
              </tr>
            } @empty {
              <tr><td colspan="5" class="muted">Aucun appel enregistré depuis le démarrage.</td></tr>
            }
          </tbody>
        </table>
      </div>
    </main>
  `,
})
export class DiagnosticsPage {
  private readonly api = inject(Api);
  protected readonly entries = signal<TraceEntry[]>([]);
  protected readonly status = signal<AdminStatus | null>(null);
  protected readonly errorsOnly = signal(false);
  protected readonly error = signal<ApiErrorBody | null>(null);
  protected readonly visible = computed(() => this.entries().filter(entry => !this.errorsOnly() || !this.isOk(entry)));

  constructor() { this.load(); }

  protected isOk(entry: TraceEntry): boolean { return !entry.error && entry.status !== null && entry.status < 400; }

  protected load(): void {
    this.error.set(null);
    this.api.diagnostics().subscribe({ next: entries => this.entries.set(entries), error: error => this.error.set(toApiError(error)) });
    this.api.status().subscribe({ next: status => this.status.set(status), error: () => undefined });
  }
}
