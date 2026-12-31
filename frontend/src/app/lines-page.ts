import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api, ApiErrorBody, LineKind, LineSummary, toApiError } from './api';
import { ErrorPanel } from './error-panel';
import { SessionService } from './session';

@Component({
  selector: 'app-lines-page',
  imports: [RouterLink, ErrorPanel],
  template: `
    <main>
      <h1>{{ kind() === 'workflow' ? 'Workflows' : 'Actions' }}</h1>
      <p class="lead">Choisissez {{ kind() === 'workflow' ? 'le workflow' : 'l’action' }} à exécuter.</p>
      <div class="toolbar-row">
        <input class="plain filter" type="search" placeholder="Filtrer par nom ou description" aria-label="Filtrer"
          [value]="filter()" (input)="filter.set($any($event.target).value)">
        <span class="grow"></span>
        @if (session.isAdmin()) {
          <a routerLink="/admin/lines/new" [queryParams]="{ kind: kind() }">+ Ajouter {{ kind() === 'workflow' ? 'un workflow' : 'une action' }}</a>
        }
      </div>
      <app-error-panel [error]="error()" />
      @if (loading()) {
        <p role="status">Chargement…</p>
      } @else if (!error() && visible().length === 0) {
        <p class="muted">
          @if (lines().length === 0) {
            Aucune ligne d’exécution publiée.
            @if (session.isAdmin()) { Utilisez « Ajouter » pour en créer une à partir de vRO. }
            @else { Un administrateur doit d’abord configurer les {{ kind() === 'workflow' ? 'workflows' : 'actions' }} disponibles. }
          } @else { Aucun résultat pour ce filtre. }
        </p>
      }
      <section class="tiles" aria-label="Lignes d’exécution">
        @for (line of visible(); track line.id) {
          <a class="tile" [routerLink]="['/executions/run', line.id]">
            <strong>{{ line.name }}</strong>
            @if (!line.enabled) { <span class="chip warn">Désactivée (visible admin)</span> }
            @if (line.description) { <span>{{ line.description }}</span> }
            <span class="muted">{{ line.target_path ? line.target_path + ' / ' : '' }}{{ line.target_name }}</span>
            <span class="muted">{{ line.inputs }} entrée(s)</span>
          </a>
        }
      </section>
    </main>
  `,
  styles: `.filter { max-width: 24rem; }`,
})
export class LinesPage {
  private readonly api = inject(Api);
  protected readonly session = inject(SessionService);
  readonly kind = input<LineKind>('workflow');
  protected readonly lines = signal<LineSummary[]>([]);
  protected readonly loading = signal(true);
  protected readonly error = signal<ApiErrorBody | null>(null);
  protected readonly filter = signal('');
  protected readonly visible = computed(() => {
    const filter = this.filter().trim().toLowerCase();
    return this.lines().filter(line => !filter
      || `${line.name} ${line.description} ${line.target_name} ${line.target_path}`.toLowerCase().includes(filter));
  });

  constructor() {
    effect(() => {
      const kind = this.kind();
      this.session.isAdmin();
      this.load(kind);
    });
  }

  private load(kind: LineKind): void {
    this.loading.set(true);
    this.error.set(null);
    this.api.lines(kind).subscribe({
      next: lines => { this.lines.set(lines); this.loading.set(false); },
      error: error => { this.error.set(toApiError(error)); this.loading.set(false); },
    });
  }
}
