export const FINAL_STATES = new Set(['completed', 'failed', 'canceled', 'cancelled', 'error']);

const LABELS: Record<string, string> = {
  initializing: 'Initialisation', running: 'En cours', waiting: 'En attente', 'waiting-signal': 'En attente',
  suspended: 'Suspendu', completed: 'Terminé', failed: 'Échec', canceled: 'Annulé', cancelled: 'Annulé', error: 'Erreur',
};

export function stateLabel(state: string): string {
  return LABELS[state] ?? state;
}

export function duration(start: string | null, end: string | null): string {
  if (!start) return '';
  const ms = (end ? Date.parse(end) : Date.now()) - Date.parse(start);
  if (!Number.isFinite(ms) || ms < 0) return '';
  const seconds = Math.round(ms / 1000);
  return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}
