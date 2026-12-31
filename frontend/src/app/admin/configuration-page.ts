import { Component, inject, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { Api, AdminStatus, ApiErrorBody, ImportResult, toApiError } from '../api';
import { ErrorPanel } from '../error-panel';

@Component({
  selector: 'app-configuration-page',
  imports: [MatButtonModule, ErrorPanel],
  template: `
    <main>
      <h1>Configuration</h1>
      @if (status(); as s) {
        <p class="lead">
          @if (s.storage.mode === 'volume') {
            Volume persistant <span class="mono">{{ s.storage.data_dir }}</span> : chaque modification est enregistrée
            immédiatement. L’export sert de sauvegarde ou de transfert vers une autre instance.
          } @else {
            Stockage en mémoire : la configuration est lue au démarrage depuis la ConfigMap
            (<span class="mono">{{ s.storage.config_file || 'non montée' }}</span>). Pour conserver les modifications, exporter
            le fichier puis le fournir au chart Helm (<span class="mono">--set-file configuration=mandate.yaml</span>).
          }
        </p>
        @if (s.storage.unsaved_changes) { <p class="alert warn">Des modifications ne sont pas encore exportées.</p> }
      }

      <section class="card">
        <h2>Exporter</h2>
        <div class="toolbar-row">
          <label class="check"><input type="radio" name="format" [checked]="format() === 'file'" (change)="format.set('file')">
            Fichier de configuration (pour Helm --set-file)</label>
          <label class="check"><input type="radio" name="format" [checked]="format() === 'configmap'" (change)="format.set('configmap')">
            Manifeste ConfigMap (kubectl apply)</label>
          @if (format() === 'configmap') {
            <input class="plain namespace" [value]="namespace()" (input)="namespace.set($any($event.target).value)"
              placeholder="namespace (facultatif)" aria-label="Namespace">
          }
        </div>
        <div class="toolbar-row">
          <button mat-flat-button type="button" (click)="preview()">Afficher</button>
          <a mat-button [href]="downloadUrl()" download>Télécharger</a>
          @if (exported()) { <button mat-button type="button" (click)="copy()">Copier</button> }
          @if (copied()) { <span class="chip ok" role="status">Copié</span> }
        </div>
        @if (exported()) { <textarea class="plain code" readonly [value]="exported()" aria-label="Configuration exportée"></textarea> }
        <app-error-panel [error]="exportError()" />
      </section>

      <section class="card">
        <h2>Importer</h2>
        <p class="small muted">Accepte un fichier exporté par OAP-MANDATE ou un manifeste ConfigMap.
          « Fusionner » ajoute ou remplace les lignes de même identifiant ; « Remplacer » supprime d’abord toutes les lignes.</p>
        <div class="toolbar-row">
          <input type="file" accept=".yaml,.yml,.json,text/yaml" (change)="readFile($any($event.target).files)" aria-label="Fichier à importer">
          <label class="check"><input type="radio" name="mode" [checked]="mode() === 'merge'" (change)="mode.set('merge')"> Fusionner</label>
          <label class="check"><input type="radio" name="mode" [checked]="mode() === 'replace'" (change)="mode.set('replace')"> Remplacer</label>
        </div>
        <textarea class="plain code" [value]="content()" (input)="content.set($any($event.target).value)"
          placeholder="Ou coller ici le contenu YAML" aria-label="Contenu à importer"></textarea>
        <div class="toolbar-row">
          <button mat-flat-button type="button" (click)="importContent()" [disabled]="importing() || !content().trim()">Importer</button>
          @if (imported(); as r) {
            <span class="chip ok" role="status">{{ r.added }} ajoutée(s), {{ r.updated }} mise(s) à jour, {{ r.removed }} supprimée(s) – {{ r.total }} au total</span>
          }
        </div>
        <app-error-panel [error]="importError()" />
      </section>
    </main>
  `,
  styles: `.namespace { max-width: 14rem; } textarea.code { min-height: 14rem; }`,
})
export class ConfigurationPage {
  private readonly api = inject(Api);
  protected readonly status = signal<AdminStatus | null>(null);
  protected readonly format = signal<'file' | 'configmap'>('file');
  protected readonly namespace = signal('');
  protected readonly exported = signal('');
  protected readonly exportError = signal<ApiErrorBody | null>(null);
  protected readonly copied = signal(false);
  protected readonly mode = signal<'merge' | 'replace'>('merge');
  protected readonly content = signal('');
  protected readonly importing = signal(false);
  protected readonly imported = signal<ImportResult | null>(null);
  protected readonly importError = signal<ApiErrorBody | null>(null);

  constructor() { this.loadStatus(); }

  private loadStatus(): void {
    this.api.status().subscribe({ next: status => this.status.set(status), error: error => this.exportError.set(toApiError(error)) });
  }

  protected downloadUrl(): string {
    const params = new URLSearchParams({ format: this.format(), namespace: this.namespace(), download: 'true' });
    return `/api/admin/config/export?${params}`;
  }

  protected preview(): void {
    this.exportError.set(null);
    this.copied.set(false);
    this.api.exportConfig(this.format(), this.namespace()).subscribe({
      next: text => { this.exported.set(text); this.loadStatus(); },
      error: error => this.exportError.set(toApiError(error)),
    });
  }

  protected copy(): void {
    navigator.clipboard.writeText(this.exported()).then(
      () => this.copied.set(true),
      () => this.exportError.set({ code: 'clipboard', message: 'Copie refusée par le navigateur (contexte non HTTPS ?).' }),
    );
  }

  protected readFile(files: FileList | null): void {
    const file = files?.[0];
    if (!file) return;
    file.text().then(text => this.content.set(text),
      () => this.importError.set({ code: 'file', message: 'Lecture du fichier impossible.' }));
  }

  protected importContent(): void {
    if (this.mode() === 'replace' && !confirm('Remplacer toutes les lignes d’exécution par le contenu importé ?')) return;
    this.importing.set(true);
    this.importError.set(null);
    this.imported.set(null);
    this.api.importConfig(this.content(), this.mode()).subscribe({
      next: result => { this.imported.set(result); this.importing.set(false); this.loadStatus(); },
      error: error => { this.importError.set(toApiError(error)); this.importing.set(false); },
    });
  }
}
