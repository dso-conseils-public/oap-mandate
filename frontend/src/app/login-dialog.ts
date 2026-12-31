import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { ApiErrorBody, toApiError } from './api';
import { ErrorPanel } from './error-panel';
import { SessionService } from './session';

@Component({
  selector: 'app-login-dialog',
  imports: [FormsModule, MatButtonModule, MatDialogModule, ErrorPanel],
  template: `
    <h2 mat-dialog-title>Connexion administrateur</h2>
    <form (ngSubmit)="submit()" #form="ngForm">
      <mat-dialog-content class="content">
        <label class="field">
          <span>Identifiant</span>
          <input name="username" [(ngModel)]="username" required autocomplete="username" cdkFocusInitial>
        </label>
        <label class="field">
          <span>Mot de passe</span>
          <input name="password" type="password" [(ngModel)]="password" required autocomplete="current-password">
        </label>
        <app-error-panel [error]="error()" />
      </mat-dialog-content>
      <mat-dialog-actions align="end">
        <button mat-button type="button" mat-dialog-close>Annuler</button>
        <button mat-flat-button type="submit" [disabled]="busy() || !form.valid">Se connecter</button>
      </mat-dialog-actions>
    </form>
  `,
  styles: `.content { display: grid; gap: .75rem; min-width: min(22rem, 80vw); }`,
})
export class LoginDialog {
  private readonly session = inject(SessionService);
  private readonly ref = inject(MatDialogRef<LoginDialog>);
  protected username = '';
  protected password = '';
  protected readonly busy = signal(false);
  protected readonly error = signal<ApiErrorBody | null>(null);

  protected submit(): void {
    this.busy.set(true);
    this.error.set(null);
    this.session.login(this.username, this.password).subscribe({
      next: info => {
        this.busy.set(false);
        if (info.role === 'admin') this.ref.close(true);
        else this.error.set({ code: 'session_not_kept', message: 'Connexion acceptée mais session non conservée.',
          hint: 'Le cookie est marqué Secure : en HTTP local, mettre session.cookie_secure: false dans config/settings.override.yaml.' });
      },
      error: error => {
        this.busy.set(false);
        this.error.set(toApiError(error));
      },
    });
  }
}
