import { Component, computed, inject, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { MatMenuModule } from '@angular/material/menu';
import { MatToolbarModule } from '@angular/material/toolbar';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { ErrorPanel } from './error-panel';
import { LoginDialog } from './login-dialog';
import { SessionService, ThemeService } from './session';

@Component({
  selector: 'app-layout',
  imports: [MatButtonModule, MatMenuModule, MatToolbarModule, RouterLink, RouterLinkActive, RouterOutlet, ErrorPanel],
  templateUrl: './layout.html',
  styleUrl: './layout.scss',
})
export class Layout {
  protected readonly session = inject(SessionService);
  protected readonly theme = inject(ThemeService);
  private readonly dialog = inject(MatDialog);
  private readonly router = inject(Router);
  protected readonly menuOpen = signal(true);
  protected readonly userLabel = computed(() => this.session.isAdmin() ? this.session.info().username ?? 'admin' : 'Anonyme');
  protected readonly storageLabel = computed(() => this.session.info().storage === 'volume' ? 'persistant' : 'mémoire');

  constructor() {
    this.session.ensure().subscribe();
    try {
      this.menuOpen.set(localStorage.getItem('oap-mandate.menu') !== 'closed');
    } catch { /* menu ouvert par défaut */ }
  }

  protected toggleMenu(): void {
    this.menuOpen.update(open => !open);
    try { localStorage.setItem('oap-mandate.menu', this.menuOpen() ? 'open' : 'closed'); } catch { /* sans persistance */ }
  }

  protected login(): void {
    this.dialog.open(LoginDialog, { autoFocus: 'first-tabbable' }).afterClosed().subscribe(ok => {
      if (ok) this.router.navigateByUrl('/admin/lines');
    });
  }

  protected logout(): void {
    this.session.logout().subscribe(() => {
      if (this.router.url.startsWith('/admin')) this.router.navigateByUrl('/executions/workflows');
    });
  }
}
