import { DatePipe, JsonPipe } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { Api, AdminStatus, ApiErrorBody, TestResult, toApiError } from '../api';
import { ErrorPanel } from '../error-panel';

@Component({
  selector: 'app-vcfa-page',
  imports: [DatePipe, JsonPipe, MatButtonModule, ErrorPanel],
  template: `
    <main>
      <h1>Connexion VCFA</h1>
      <p class="lead">Authentification par jeton de renouvellement (refresh token) : OAP-MANDATE obtient puis renouvelle
        lui-même le bearer token utilisé pour appeler l’API vRO de VCFA.</p>
      <app-error-panel [error]="error()" />
      @if (status(); as s) {
        <section class="card">
          <div class="toolbar-row">
            <h2 class="grow">Paramètres</h2>
            <button mat-flat-button type="button" (click)="test()" [disabled]="testing()">
              {{ testing() ? 'Test en cours…' : 'Tester la connexion' }}</button>
          </div>
          @if (s.vcfa.missing.length) {
            <p class="alert warn">Réglages vides : <span class="mono">{{ s.vcfa.missing.join(', ') }}</span></p>
          }
          <table class="data">
            <tbody>
              <tr><th>URL VCFA</th><td class="mono wrap">{{ s.vcfa.url || '—' }}</td><td class="mono small">{{ source(s, 'vcfa.url') }}</td></tr>
              <tr><th>Organisation</th><td class="mono">{{ s.vcfa.org || '—' }}</td><td class="mono small">{{ source(s, 'vcfa.org') }}</td></tr>
              <tr><th>Jeton de renouvellement</th>
                <td><span class="chip" [class.ok]="s.vcfa.refresh_token_defined" [class.ko]="!s.vcfa.refresh_token_defined">
                  {{ s.vcfa.refresh_token_defined ? 'défini' : 'absent' }}</span></td>
                <td class="mono small">{{ source(s, 'vcfa.refresh_token') }}<br>(Secret : vcfa-refresh-token)</td></tr>
              <tr><th>URL du jeton</th><td class="mono wrap">{{ s.vcfa.token_url || '—' }}</td><td class="mono small">{{ source(s, 'vcfa.token_path') }}</td></tr>
              <tr><th>URL de l’API vRO</th><td class="mono wrap">{{ s.vcfa.api_url || '—' }}</td><td class="mono small">{{ source(s, 'vcfa.api_path') }}</td></tr>
              <tr><th>Vérification TLS</th><td>{{ s.vcfa.verify_tls ? 'oui' : 'non' }}</td><td class="mono small">{{ source(s, 'vcfa.verify_tls') }}</td></tr>
              <tr><th>Délais</th><td>connexion {{ s.vcfa.timeouts.connect }} s · lecture {{ s.vcfa.timeouts.read }} s</td>
                <td class="mono small">vcfa.connect_timeout / read_timeout</td></tr>
              <tr><th>Clé des Properties</th><td class="mono">{{ s.vcfa.properties_key }}</td><td class="mono small">{{ source(s, 'vcfa.properties_key') }}</td></tr>
              <tr><th>Bearer token</th>
                <td>@if (s.vcfa.token.cached) { en cache, obtenu à {{ s.vcfa.token.obtained_at | date: 'HH:mm:ss' }},
                  expire dans {{ s.vcfa.token.remaining_seconds }} s } @else { non obtenu }</td><td></td></tr>
            </tbody>
          </table>
          <p class="small muted">Ces valeurs viennent de config/settings.yaml, de sa surcharge config/settings.override.yaml
            (Kubernetes : bloc settings des values Helm) ou des variables d’environnement indiquées entre parenthèses
            (Kubernetes : Secret et values), puis redémarrage de l’application.</p>
        </section>

        @if (result(); as r) {
          <section class="card">
            <h2>Résultat du test <span class="chip" [class.ok]="r.ok" [class.ko]="!r.ok">{{ r.ok ? 'OK' : 'Échec' }}</span></h2>
            <ol>
              @for (step of r.steps; track step.name) {
                <li>
                  <strong>{{ step.name }}</strong> :
                  <span class="chip" [class.ok]="step.ok" [class.ko]="!step.ok">{{ step.ok ? 'OK' : 'KO' }}</span>
                  @if (step.duration_ms !== undefined) { <span class="small muted"> {{ step.duration_ms }} ms</span> }
                  @if (step.message && step.ok) { <span class="small"> – {{ step.message }}</span> }
                  @if (!step.ok) { <app-error-panel [error]="step.error ?? { code: 'test', message: step.message || 'Échec' }" /> }
                </li>
              }
            </ol>
            @if (r.about) { <pre class="json">{{ r.about | json }}</pre> }
          </section>
        }

        <section class="card">
          <h2>Application</h2>
          <table class="data">
            <tbody>
              <tr><th>Version</th><td>{{ s.application.version }}</td></tr>
              <tr><th>Administrateur</th><td>{{ s.admin.username }} ({{ s.admin.hashed_password ? 'mot de passe haché bcrypt' : 'mot de passe en clair dans le Secret' }})</td></tr>
              <tr><th>Durée de session</th><td>{{ s.admin.session_minutes }} min</td></tr>
              <tr><th>Stockage</th><td>{{ s.storage.mode === 'volume' ? 'volume persistant ' + s.storage.data_dir : 'mémoire (ConfigMap en lecture)' }}</td></tr>
              <tr><th>Configuration chargée depuis</th><td class="mono wrap">{{ s.storage.loaded_from || 'aucune (configuration vide)' }}</td></tr>
            </tbody>
          </table>
        </section>
      } @else if (!error()) {
        <p role="status">Chargement…</p>
      }
    </main>
  `,
  styles: `table.data th { width: 14rem; position: static; } ol { display: grid; gap: .5rem; padding-left: 1.2rem; }`,
})
export class VcfaPage {
  private readonly api = inject(Api);
  protected readonly status = signal<AdminStatus | null>(null);
  protected readonly result = signal<TestResult | null>(null);
  protected readonly testing = signal(false);
  protected readonly error = signal<ApiErrorBody | null>(null);

  constructor() { this.load(); }

  protected source(s: AdminStatus, key: string): string {
    const variable = s.sources?.[key];
    return variable ? `${key} (${variable})` : key;
  }

  private load(): void {
    this.api.status().subscribe({
      next: status => this.status.set(status),
      error: error => this.error.set(toApiError(error)),
    });
  }

  protected test(): void {
    this.testing.set(true);
    this.result.set(null);
    this.api.testVcfa().subscribe({
      next: result => { this.result.set(result); this.testing.set(false); this.load(); },
      error: error => { this.error.set(toApiError(error)); this.testing.set(false); },
    });
  }
}
