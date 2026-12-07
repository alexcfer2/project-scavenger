// Plain-language labels and simple line icons for device categories (24×24, stroke-based).
export const CATEGORY = {
  router: 'Router',
  switch: 'Switch',
  access_point: 'Wi-Fi access point',
  firewall: 'Firewall',
  hypervisor: 'Hypervisor',
  nas: 'NAS',
  server: 'Server',
  computer: 'Computer',
  phone: 'Phone',
  tablet: 'Tablet',
  tv_media: 'TV or media',
  camera: 'Camera',
  smart_plug_switch: 'Smart plug',
  sensor_hub: 'Smart home hub',
  printer: 'Printer',
  game_console: 'Game console',
  speaker_assistant: 'Speaker',
  iot_other: 'Smart device',
  unknown: 'Not identified yet',
};

export const label = (c) => CATEGORY[c] ?? 'Device';

const P = {
  router: 'M4 15h16v4H4zM7 17h.01M11 17h.01M8 15l-2-6M16 15l2-6M9 7a4 4 0 0 1 6 0M6.5 4.5a8 8 0 0 1 11 0',
  switch: 'M3 8h18v8H3zM7 12h.01M10.5 12h.01M14 12h.01M17.5 12h.01',
  access_point: 'M12 14h.01M9 11a4.5 4.5 0 0 1 6 0M6 7.5a9 9 0 0 1 12 0M7 18h10',
  server: 'M5 4h14v6H5zM5 14h14v6H5zM8 7h.01M8 17h.01',
  hypervisor: 'M4 4h16v16H4zM8 8h3v3H8zM13 8h3v3h-3zM8 13h3v3H8zM13 13h3v3h-3z',
  nas: 'M6 3h12v18H6zM9 7h6M9 11h6M12 17h.01',
  camera: 'M3 8h12v8H3zM15 11l6-3v8l-6-3',
  printer: 'M7 9V3h10v6M5 9h14v8H5zM7 14h10v7H7z',
  tv_media: 'M3 5h18v12H3zM8 21h8M12 17v4',
  phone: 'M8 2h8v20H8zM11 18h2',
  tablet: 'M5 3h14v18H5zM11 17h2',
  computer: 'M4 5h16v10H4zM2 19h20',
  iot_other: 'M12 3v3M12 18v3M3 12h3M18 12h3M7 7h10v10H7zM10 10h4v4h-4z',
  unknown: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17h.01',
  internet: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c2.5 2.7 2.5 15.3 0 18M12 3c-2.5 2.7-2.5 15.3 0 18',
};
const ALIAS = { firewall: 'router', smart_plug_switch: 'iot_other',
  sensor_hub: 'iot_other', speaker_assistant: 'iot_other', game_console: 'tv_media' };

export const iconPath = (c) => P[c] ?? P[ALIAS[c]] ?? P.unknown;

export function ago(iso) {
  if (!iso) return '';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}
