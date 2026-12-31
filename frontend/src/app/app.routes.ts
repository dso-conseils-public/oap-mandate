import { Routes } from '@angular/router';
import { Layout } from './layout';
import { adminGuard } from './session';

export const routes: Routes = [
  {
    path: '',
    component: Layout,
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'executions/workflows' },
      { path: 'executions/workflows', title: 'OAP-MANDATE - Workflows', data: { kind: 'workflow' },
        loadComponent: () => import('./lines-page').then(page => page.LinesPage) },
      { path: 'executions/actions', title: 'OAP-MANDATE - Actions', data: { kind: 'action' },
        loadComponent: () => import('./lines-page').then(page => page.LinesPage) },
      { path: 'executions/history', title: 'OAP-MANDATE - Historique',
        loadComponent: () => import('./history-page').then(page => page.HistoryPage) },
      { path: 'executions/run/:lineId', title: 'OAP-MANDATE - Exécuter',
        loadComponent: () => import('./execute-page').then(page => page.ExecutePage) },
      { path: 'executions/result/:executionId', title: 'OAP-MANDATE - Résultat',
        loadComponent: () => import('./execution-page').then(page => page.ExecutionPage) },
      {
        path: 'admin',
        canActivate: [adminGuard],
        children: [
          { path: '', pathMatch: 'full', redirectTo: 'lines' },
          { path: 'vcfa', title: 'OAP-MANDATE - Connexion VCFA',
            loadComponent: () => import('./admin/vcfa-page').then(page => page.VcfaPage) },
          { path: 'lines', title: 'OAP-MANDATE - Lignes d’exécution',
            loadComponent: () => import('./admin/admin-lines-page').then(page => page.AdminLinesPage) },
          { path: 'lines/new', title: 'OAP-MANDATE - Nouvelle ligne',
            loadComponent: () => import('./admin/line-editor-page').then(page => page.LineEditorPage) },
          { path: 'lines/:lineId', title: 'OAP-MANDATE - Modifier la ligne',
            loadComponent: () => import('./admin/line-editor-page').then(page => page.LineEditorPage) },
          { path: 'configuration', title: 'OAP-MANDATE - Configuration',
            loadComponent: () => import('./admin/configuration-page').then(page => page.ConfigurationPage) },
          { path: 'diagnostics', title: 'OAP-MANDATE - Diagnostic',
            loadComponent: () => import('./admin/diagnostics-page').then(page => page.DiagnosticsPage) },
        ],
      },
      { path: '**', redirectTo: 'executions/workflows' },
    ],
  },
];
