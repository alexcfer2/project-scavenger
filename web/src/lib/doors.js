// Public addresses (Cloudflare Tunnels): how they're described everywhere.
export const PROTECTION = { open: 'Open to anyone', login: 'Login required', partly: 'Login on part of it',
  unknown: 'Login unknown' };
export const working = (d) => d.status === 'healthy' || d.status === 'degraded';
export const state = (d) => (working(d) ? PROTECTION[d.protection] : d.status === 'down' ? 'Tunnel down' : 'Tunnel not running');
