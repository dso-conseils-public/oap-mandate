import { Injectable, computed, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { Observable, catchError, map, of, shareReplay, switchMap, tap } from 'rxjs';
import { Api, ApiErrorBody, SessionInfo, toApiError } from './api';

const ANONYMOUS: SessionInfo = {
  role: 'anonymous', username: null, admin_enabled: false,
  application: { name: 'OAP-MANDATE', version: '' }, vcfa_configured: false, storage: 'memory',
};

@Injectable({ providedIn: 'root' })
export class SessionService {
  private readonly api = inject(Api);
  readonly info = signal<SessionInfo>(ANONYMOUS);
  readonly loaded = signal(false);
  readonly error = signal<ApiErrorBody | null>(null);
  readonly isAdmin = computed(() => this.info().role === 'admin');
  private pending: Observable<SessionInfo> | null = null;

  /** Charge la session une seule fois (les gardes de route attendent ce chargement). */
  ensure(): Observable<SessionInfo> {
    if (this.loaded()) return of(this.info());
    return this.pending ??= this.refresh().pipe(shareReplay(1));
  }

  refresh(): Observable<SessionInfo> {
    return this.api.session().pipe(
      tap(info => { this.info.set(info); this.loaded.set(true); this.error.set(null); this.pending = null; }),
      catchError(error => {
        this.error.set(toApiError(error));
        this.loaded.set(true);
        this.pending = null;
        return of(this.info());
      }),
    );
  }

  login(username: string, password: string): Observable<SessionInfo> {
    return this.api.login(username, password).pipe(switchMap(() => this.refresh()));
  }

  logout(): Observable<SessionInfo> {
    return this.api.logout().pipe(
      tap(() => this.info.update(info => ({ ...info, role: 'anonymous', username: null }))),
      switchMap(() => this.refresh()),
    );
  }
}

export const adminGuard: CanActivateFn = () => {
  const session = inject(SessionService);
  const router = inject(Router);
  return session.ensure().pipe(map(info => info.role === 'admin' ? true : router.createUrlTree(['/executions/workflows'])));
};

const HISTORY_KEY = 'oap-mandate.executions';
const HISTORY_MAX = 200;

/** Identifiants des exécutions lancées depuis ce navigateur (mode anonyme sans base de données). */
@Injectable({ providedIn: 'root' })
export class LocalHistory {
  readonly error = signal('');

  ids(): string[] {
    try {
      const raw = localStorage.getItem(HISTORY_KEY);
      const ids = raw ? JSON.parse(raw) : [];
      return Array.isArray(ids) ? ids.filter((id): id is string => typeof id === 'string') : [];
    } catch {
      this.error.set('Historique local illisible dans ce navigateur.');
      return [];
    }
  }

  add(id: string): void {
    const ids = [id, ...this.ids().filter(item => item !== id)].slice(0, HISTORY_MAX);
    this.save(ids);
  }

  forget(id: string): void { this.save(this.ids().filter(item => item !== id)); }

  /** Retire les identifiants que le serveur ne connaît plus (redémarrage sans volume, purge). */
  keepOnly(known: string[]): void {
    const set = new Set(known);
    this.save(this.ids().filter(id => set.has(id)));
  }

  private save(ids: string[]): void {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(ids));
      this.error.set('');
    } catch {
      this.error.set('Impossible d’enregistrer l’historique local dans ce navigateur.');
    }
  }
}

@Injectable({ providedIn: 'root' })
export class ThemeService {
  readonly theme = signal<'light' | 'dark'>('light');

  constructor() {
    try {
      const saved = localStorage.getItem('oap-mandate.theme');
      if (saved === 'light' || saved === 'dark') this.theme.set(saved);
    } catch { /* thème par défaut */ }
    this.apply();
  }

  toggle(): void {
    this.theme.set(this.theme() === 'light' ? 'dark' : 'light');
    try { localStorage.setItem('oap-mandate.theme', this.theme()); } catch { /* sans persistance */ }
    this.apply();
  }

  private apply(): void { document.documentElement.dataset['theme'] = this.theme(); }
}
