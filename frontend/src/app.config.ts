/** Everything that names the app. `key` prefixes what it saves in the browser. */
export const APP = { name: 'Archivist', key: 'archivist' }

export const HOME = '/library'

/** Sidebar on wide screens, bottom bar on phones. Icons are the `i-<name>` symbols in index.html. */
export const NAV = [
  { to: '/library', label: 'Library', icon: 'archive' },
  { to: '/search', label: 'Search', icon: 'search' },
  { to: '/models', label: 'Models', icon: 'database' },
  { to: '/tokens', label: 'Tokens', icon: 'keys' },
  { to: '/settings', label: 'Settings', icon: 'gear' },
]
