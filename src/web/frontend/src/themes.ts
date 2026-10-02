// Citrine Web UI — Theme System
// Central catalog defining supported developer and alchemical themes, distinct color tokens, and DOM application helpers.

export interface ThemeColors {
  bg: string
  surface: string
  surfaceHover: string
  surfaceBright: string
  primary: string
  primaryDim: string
  primaryBright: string
  accent: string
  accentDim: string
  accentBright: string
  thinking: string
  success: string
  successDim: string
  danger: string
  dangerDim: string
  warning: string
  warningDim: string
  dim: string
  rule: string
  ruleSubtle: string
  text: string
  textBright: string
}

export interface ThemeDefinition {
  id: string
  name: string
  tagline: string
  category: 'Alchemical' | 'Developer'
  swatches: [string, string, string] // [primary, accent, thinking]
  colors: ThemeColors
}

export const THEMES: Record<string, ThemeDefinition> = {
  // ─── Alchemical Magnum Opus ──────────────────────────────────────────────
  'rubedo': {
    id: 'rubedo',
    name: 'Rubedo',
    tagline: 'The Reddening · Deep wine garnet & Philosopher stone ruby',
    category: 'Alchemical',
    swatches: ['#ff385c', '#f5a623', '#e056fd'],
    colors: {
      bg: '#18080d',            // Deep smoldering garnet wine
      surface: '#240c14',       // Rich wine velvet panel
      surfaceHover: '#35121e',  // Elevated garnet
      surfaceBright: '#481829', // Selected crimson velvet
      primary: '#ff385c',       // Radiant Alchemical Ruby
      primaryDim: '#c42743',
      primaryBright: '#ff708a',
      accent: '#f5a623',        // Solar Transmutation Gold
      accentDim: '#b87914',
      accentBright: '#ffd066',
      thinking: '#e056fd',      // Alchemical Violet
      success: '#2ed573',
      successDim: '#1fa355',
      danger: '#ff4757',
      dangerDim: '#c72f3d',
      warning: '#ffa502',
      warningDim: '#bf7c00',
      dim: '#a86e7a',           // Muted Rosewood
      rule: '#4d1a29',
      ruleSubtle: '#33111c',
      text: '#fce8ec',          // Pale Rose Alabaster
      textBright: '#ffffff',
    },
  },
  'albedo': {
    id: 'albedo',
    name: 'Albedo',
    tagline: 'The Whitening · Luminous silver pearl & hermetic sapphire',
    category: 'Alchemical',
    swatches: ['#2563eb', '#059669', '#7c3aed'],
    colors: {
      bg: '#f0f2f7',            // Silvery platinum light canvas
      surface: '#ffffff',       // Luminous white panel
      surfaceHover: '#e4e7ee',  // Soft silver hover
      surfaceBright: '#d8dce6', // Active silver card
      primary: '#2563eb',       // Royal Hermetic Sapphire
      primaryDim: '#1d4ed8',
      primaryBright: '#3b82f6',
      accent: '#059669',        // Alchemical Jade
      accentDim: '#047857',
      accentBright: '#10b981',
      thinking: '#7c3aed',      // Celestial Amethyst
      success: '#16a34a',
      successDim: '#15803d',
      danger: '#dc2626',
      dangerDim: '#b91c1c',
      warning: '#d97706',
      warningDim: '#b45309',
      dim: '#64748b',           // Slate Gray
      rule: '#cbd5e1',          // Silver Divider
      ruleSubtle: '#e2e8f0',
      text: '#1e293b',          // Deep Slate Ink
      textBright: '#0f172a',
    },
  },
  'nigredo': {
    id: 'nigredo',
    name: 'Nigredo',
    tagline: 'The Blackening · Abyssal OLED void & electric amethyst',
    category: 'Alchemical',
    swatches: ['#9d72ff', '#38bdf8', '#e879f9'],
    colors: {
      bg: '#060608',            // True abyssal OLED black
      surface: '#0f0f14',       // Smokey onyx panel
      surfaceHover: '#181822',  // Midnight carbon
      surfaceBright: '#222230', // Elevated charcoal
      primary: '#9d72ff',       // Void Electric Violet
      primaryDim: '#7849e0',
      primaryBright: '#bfa1ff',
      accent: '#38bdf8',        // Ether Sky
      accentDim: '#0284c7',
      accentBright: '#7dd3fc',
      thinking: '#e879f9',      // Astral Fuchsia
      success: '#34d399',
      successDim: '#10b981',
      danger: '#f43f5e',
      dangerDim: '#be123c',
      warning: '#fbbf24',
      warningDim: '#d97706',
      dim: '#7c7c94',           // Cold Ghost Slate
      rule: '#272738',
      ruleSubtle: '#1a1a26',
      text: '#dedee8',          // Bone White
      textBright: '#f5f5fa',
    },
  },
  'smaragdina': {
    id: 'smaragdina',
    name: 'Smaragdina',
    tagline: 'Tabula Smaragdina · Deep mystical malachite & hermetic gold',
    category: 'Alchemical',
    swatches: ['#00f59b', '#fbbf24', '#a78bfa'],
    colors: {
      bg: '#06180e',            // Deepest mystical emerald canvas
      surface: '#0c2617',       // Rich malachite panel
      surfaceHover: '#143d26',  // Lush moss hover
      surfaceBright: '#1d5234', // Jewel malachite
      primary: '#00f59b',       // Radiant Emerald Jewel
      primaryDim: '#00b874',
      primaryBright: '#66ffbe',
      accent: '#fbbf24',        // Hermetic Philosopher Gold
      accentDim: '#d97706',
      accentBright: '#fde68a',
      thinking: '#a78bfa',      // Hermetic Lavender
      success: '#00f59b',
      successDim: '#00b874',
      danger: '#f87171',
      dangerDim: '#dc2626',
      warning: '#fbbf24',
      warningDim: '#d97706',
      dim: '#6b9e80',           // Muted Malachite
      rule: '#1b4e33',
      ruleSubtle: '#103521',
      text: '#d1fae5',          // Pale Mint Seafoam
      textBright: '#f0fdf4',
    },
  },

  // ─── Developer Classics ──────────────────────────────────────────────────
  'tokyo-night': {
    id: 'tokyo-night',
    name: 'Tokyo Night',
    tagline: 'Neon-noir deep twilight & electric amber accents',
    category: 'Developer',
    swatches: ['#ff9e64', '#7aa2f7', '#bb9af7'],
    colors: {
      bg: '#13111c',
      surface: '#1a1b2e',
      surfaceHover: '#252740',
      surfaceBright: '#2f3146',
      primary: '#ff9e64',
      primaryDim: '#c47a4a',
      primaryBright: '#ffb887',
      accent: '#7aa2f7',
      accentDim: '#5a7ec4',
      accentBright: '#a0c0ff',
      thinking: '#bb9af7',
      success: '#9ece6a',
      successDim: '#7aab52',
      danger: '#f7768e',
      dangerDim: '#c45e72',
      warning: '#e0af68',
      warningDim: '#b88f54',
      dim: '#737ca8',
      rule: '#3b4261',
      ruleSubtle: '#2d3351',
      text: '#c0caf5',
      textBright: '#dce0f5',
    },
  },
  'catppuccin-mocha': {
    id: 'catppuccin-mocha',
    name: 'Catppuccin Mocha',
    tagline: 'Cozy pastel mauve & sky on warm dark mocha slate',
    category: 'Developer',
    swatches: ['#cba6f7', '#89dceb', '#b4befe'],
    colors: {
      bg: '#181825',
      surface: '#1e1e2e',
      surfaceHover: '#313244',
      surfaceBright: '#45475a',
      primary: '#cba6f7',
      primaryDim: '#9d7cd8',
      primaryBright: '#e0c5ff',
      accent: '#89dceb',
      accentDim: '#63a9b8',
      accentBright: '#b0eef8',
      thinking: '#b4befe',
      success: '#a6e3a1',
      successDim: '#7eb37a',
      danger: '#f38ba8',
      dangerDim: '#c06b83',
      warning: '#f9e2af',
      warningDim: '#c4b187',
      dim: '#9399b2',
      rule: '#45475a',
      ruleSubtle: '#313244',
      text: '#cdd6f4',
      textBright: '#f5e0dc',
    },
  },
  'nord': {
    id: 'nord',
    name: 'Nord',
    tagline: 'Arctic cool frost cyan & ice blues on polar slate',
    category: 'Developer',
    swatches: ['#88c0d0', '#81a1c1', '#b48ead'],
    colors: {
      bg: '#242933',
      surface: '#2e3440',
      surfaceHover: '#3b4252',
      surfaceBright: '#434c5e',
      primary: '#88c0d0',
      primaryDim: '#6597a6',
      primaryBright: '#b2e2f0',
      accent: '#81a1c1',
      accentDim: '#5e7f9e',
      accentBright: '#a8c5e2',
      thinking: '#b48ead',
      success: '#a3be8c',
      successDim: '#7d946b',
      danger: '#bf616a',
      dangerDim: '#994a52',
      warning: '#ebcb8b',
      warningDim: '#b89e68',
      dim: '#7b88a1',
      rule: '#434c5e',
      ruleSubtle: '#3b4252',
      text: '#d8dee9',
      textBright: '#eceff4',
    },
  },
  'dracula': {
    id: 'dracula',
    name: 'Dracula',
    tagline: 'High-contrast neon pink & cyan on gothic dark slate',
    category: 'Developer',
    swatches: ['#ff79c6', '#8be9fd', '#bd93f9'],
    colors: {
      bg: '#1e1f29',
      surface: '#282a36',
      surfaceHover: '#383a4c',
      surfaceBright: '#44475a',
      primary: '#ff79c6',
      primaryDim: '#c95499',
      primaryBright: '#ffa3d8',
      accent: '#8be9fd',
      accentDim: '#65b4c4',
      accentBright: '#b4f3ff',
      thinking: '#bd93f9',
      success: '#50fa7b',
      successDim: '#3ec45f',
      danger: '#ff5555',
      dangerDim: '#c93e3e',
      warning: '#ffb86c',
      warningDim: '#c98f51',
      dim: '#8b97bc',
      rule: '#44475a',
      ruleSubtle: '#343746',
      text: '#f8f8f2',
      textBright: '#ffffff',
    },
  },
  'gruvbox-dark': {
    id: 'gruvbox-dark',
    name: 'Gruvbox Dark',
    tagline: 'Warm retro sepia-charcoal & bamboo parchment cream',
    category: 'Developer',
    swatches: ['#fe8019', '#8ec07c', '#d3869b'],
    colors: {
      bg: '#1d2021',
      surface: '#282828',
      surfaceHover: '#3c3836',
      surfaceBright: '#504945',
      primary: '#fe8019',
      primaryDim: '#c76410',
      primaryBright: '#ffa759',
      accent: '#8ec07c',
      accentDim: '#6a965d',
      accentBright: '#b1e3a1',
      thinking: '#d3869b',
      success: '#b8bb26',
      successDim: '#8f921a',
      danger: '#fb4934',
      dangerDim: '#c43422',
      warning: '#fabd2f',
      warningDim: '#c2911f',
      dim: '#a89984',
      rule: '#504945',
      ruleSubtle: '#3c3836',
      text: '#ebdbb2',
      textBright: '#fbf1c7',
    },
  },
  'rose-pine': {
    id: 'rose-pine',
    name: 'Rosé Pine',
    tagline: 'Velvety dark plum with blush rose love & foam teal',
    category: 'Developer',
    swatches: ['#eb6f92', '#9ccfd8', '#c4a7e7'],
    colors: {
      bg: '#14121d',
      surface: '#191724',
      surfaceHover: '#1f1d2e',
      surfaceBright: '#26233a',
      primary: '#eb6f92',
      primaryDim: '#b85470',
      primaryBright: '#f595b0',
      accent: '#9ccfd8',
      accentDim: '#749ea5',
      accentBright: '#c2e9f0',
      thinking: '#c4a7e7',
      success: '#56949f',
      successDim: '#3e6e76',
      danger: '#eb6f92',
      dangerDim: '#b85470',
      warning: '#f6c177',
      warningDim: '#bf9456',
      dim: '#908caa',
      rule: '#393552',
      ruleSubtle: '#26233a',
      text: '#e0def4',
      textBright: '#f2f0ff',
    },
  },
  'one-dark': {
    id: 'one-dark',
    name: 'One Dark Pro',
    tagline: 'Iconic Atom blue & cyan on balanced slate charcoal',
    category: 'Developer',
    swatches: ['#61afef', '#56b6c2', '#c678dd'],
    colors: {
      bg: '#1e2227',
      surface: '#282c34',
      surfaceHover: '#323842',
      surfaceBright: '#3e4451',
      primary: '#61afef',
      primaryDim: '#4581b2',
      primaryBright: '#8ecbf8',
      accent: '#56b6c2',
      accentDim: '#3e8790',
      accentBright: '#78d8e4',
      thinking: '#c678dd',
      success: '#98c379',
      successDim: '#739a58',
      danger: '#e06c75',
      dangerDim: '#b04f56',
      warning: '#e5c07b',
      warningDim: '#b3945a',
      dim: '#828b9c',
      rule: '#3e4451',
      ruleSubtle: '#2c313a',
      text: '#abb2bf',
      textBright: '#e6edf3',
    },
  },
}

export const THEME_LIST = Object.values(THEMES)
export const DEFAULT_THEME_ID = 'tokyo-night'
const STORAGE_KEY = 'citrine-theme'

export function getStoredTheme(): string {
  if (typeof window === 'undefined') return DEFAULT_THEME_ID
  const stored = localStorage.getItem(STORAGE_KEY)
  if (stored === 'emerald-tablet') return 'smaragdina'
  if (stored && stored in THEMES) {
    return stored
  }
  return DEFAULT_THEME_ID
}

export function applyTheme(themeId: string): void {
  if (typeof document === 'undefined') return
  const normalizedId = themeId === 'emerald-tablet' ? 'smaragdina' : themeId
  const validId = normalizedId in THEMES ? normalizedId : DEFAULT_THEME_ID
  document.documentElement.dataset.theme = validId
  try {
    localStorage.setItem(STORAGE_KEY, validId)
  } catch (err) {
    console.warn('[Citrine] Failed to persist theme preference:', err)
  }
}
