import { Component, computed, input } from '@angular/core';
import { JsonPipe } from '@angular/common';
import { ApiErrorBody } from './api';

/** Affiche une erreur normalisée avec tout ce qui aide au diagnostic (étape, code, conseil, détails). */
@Component({
  selector: 'app-error-panel',
  imports: [JsonPipe],
  template: `
    @if (error(); as e) {
      <div class="alert error" role="alert">
        <strong>{{ e.message }}</strong>
        <div class="small">
          Code : <span class="mono">{{ e.code }}</span>
          @if (e.step) { · Étape : {{ e.step }} }
          @if (httpStatus()) { · HTTP {{ httpStatus() }} }
        </div>
        @if (fields().length) {
          <ul>
            @for (field of fields(); track field[0]) { <li><span class="mono">{{ field[0] }}</span> : {{ field[1] }}</li> }
          </ul>
        }
        @if (e.hint) { <p class="hint">💡 {{ e.hint }}</p> }
        @if (hasDetails()) {
          <details class="panel">
            <summary>Détails techniques</summary>
            <pre class="json">{{ e.details | json }}</pre>
          </details>
        }
      </div>
    }
  `,
  styles: `.hint { margin: .5rem 0 0; color: var(--oap-text); } details { margin-top: .5rem; }`,
})
export class ErrorPanel {
  readonly error = input<ApiErrorBody | null>(null);
  protected readonly fields = computed(() => {
    const fields = this.error()?.details?.['fields'];
    return fields && typeof fields === 'object' ? Object.entries(fields as Record<string, string>) : [];
  });
  protected readonly httpStatus = computed(() => this.error()?.details?.['http_status'] ?? null);
  protected readonly hasDetails = computed(() => Object.keys(this.error()?.details ?? {}).length > 0);
}
