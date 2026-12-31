import { DatePipe } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { RouterLink } from '@angular/router';
import { Api, AdminStatus, ApiErrorBody, ExecutionLine, toApiError } from '../api';
import { ErrorPanel } from '../error-panel';

@Component({
  selector: 'app-admin-lines-page',
  imports: [DatePipe, MatButtonModule, RouterLink, ErrorPanel],
  template: `
    <main>
      <div class="toolbar-row">
        <h1 class="grow">Lignes d’exécution</h1>
        <a mat-flat-button routerLink="/admin/lines/new" [queryParams]="{ kind: 'workflow' }">+ Workflow</a>
        <a mat-flat-button routerLink="/admin/lines/new" [queryParams]="{ kind: 'action' }">+ Action</a>
      </div>
      <p class="lead">Chaque ligne publie un workflow ou une action vRO avec ses entrées, valeurs proposées et sorties.
        Les lignes désactivées sont invisibles en mode anonyme.</p>
      @if (status()?.storage; as storage) {
        @if (storage.unsaved_changes) {
          <p class="alert warn">Stockage en mémoire : les modifications seront perdues au redémarrage.
            <a routerLink="/admin/configuration">Exporter la configuration</a> puis la fournir au chart Helm.</p>
        }
        @for (warning of storage.warnings; track warning) { <p class="alert warn">{{ warning }}</p> }
      }
      <app-error-panel [error]="error()" />
      @if (loading()) {
        <p role="status">Chargement…</p>
      } @else if (lines().length === 0) {
        <p class="muted">Aucune ligne configurée.</p>
      } @else {
        <div class="card table-scroll">
          <table class="data">
            <thead><tr><th>Nom</th><th>Type</th><th>Cible vRO</th><th>Entrées</th><th>Publiée</th><th>Modifiée</th><th></th></tr></thead>
            <tbody>
              @for (line of lines(); track line.id) {
                <tr>
                  <td class="wrap"><a [routerLink]="['/admin/lines', line.id]">{{ line.name }}</a>
                    <div class="small muted mono">{{ line.id }}</div></td>
                  <td>{{ line.kind === 'workflow' ? 'Workflow' : 'Action' }}</td>
                  <td class="wrap small">{{ line.target_path ? line.target_path + ' / ' : '' }}{{ line.target_name }}</td>
                  <td>{{ line.inputs.length }}</td>
                  <td><label class="check"><input type="checkbox" [checked]="line.enabled" (change)="toggle(line)"
                    [attr.aria-label]="'Publier ' + line.name"> {{ line.enabled ? 'oui' : 'non' }}</label></td>
                  <td class="small">{{ line.updated_at | date: 'dd/MM/yyyy HH:mm' }}</td>
                  <td class="actions">
                    <a [routerLink]="['/executions/run', line.id]">Exécuter</a>
                    <button type="button" class="danger" (click)="remove(line)">Supprimer</button>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    </main>
  `,
  styles: `
    .actions { white-space: nowrap; display: flex; gap: .75rem; }
    .danger { padding: 0; color: var(--oap-error); background: none; border: 0; font: inherit; cursor: pointer; text-decoration: underline; }
  `,
})
export class AdminLinesPage {
  private readonly api = inject(Api);
  protected readonly lines = signal<ExecutionLine[]>([]);
  protected readonly status = signal<AdminStatus | null>(null);
  protected readonly loading = signal(true);
  protected readonly error = signal<ApiErrorBody | null>(null);

  constructor() { this.load(); }

  private load(): void {
    this.api.adminLines().subscribe({
      next: lines => { this.lines.set(lines); this.loading.set(false); },
      error: error => { this.error.set(toApiError(error)); this.loading.set(false); },
    });
    this.api.status().subscribe({ next: status => this.status.set(status), error: () => undefined });
  }

  protected toggle(line: ExecutionLine): void {
    this.error.set(null);
    this.api.updateLine({ ...line, enabled: !line.enabled }).subscribe({
      next: () => this.load(),
      error: error => { this.error.set(toApiError(error)); this.load(); },
    });
  }

  protected remove(line: ExecutionLine): void {
    if (!confirm(`Supprimer la ligne « ${line.name} » ? L’historique de ses exécutions est conservé.`)) return;
    this.api.deleteLine(line.id).subscribe({
      next: () => this.load(),
      error: error => this.error.set(toApiError(error)),
    });
  }
}
