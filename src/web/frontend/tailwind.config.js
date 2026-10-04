/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // Dynamic theme palette driven by OKLCH channel variables (generated in src/theme.generated.css) with full alpha modifier support (/90, /20, etc.)
        bg:              'oklch(var(--c-bg) / <alpha-value>)',
        surface:         'oklch(var(--c-surface) / <alpha-value>)',
        'surface-hover': 'oklch(var(--c-surface-hover) / <alpha-value>)',
        'surface-bright':'oklch(var(--c-surface-bright) / <alpha-value>)',
        primary:         'oklch(var(--c-primary) / <alpha-value>)',
        'primary-dim':   'oklch(var(--c-primary-dim) / <alpha-value>)',
        'primary-bright':'oklch(var(--c-primary-bright) / <alpha-value>)',
        accent:          'oklch(var(--c-accent) / <alpha-value>)',
        'accent-dim':    'oklch(var(--c-accent-dim) / <alpha-value>)',
        'accent-bright': 'oklch(var(--c-accent-bright) / <alpha-value>)',
        thinking:        'oklch(var(--c-thinking) / <alpha-value>)',
        success:         'oklch(var(--c-success) / <alpha-value>)',
        'success-dim':   'oklch(var(--c-success-dim) / <alpha-value>)',
        danger:          'oklch(var(--c-danger) / <alpha-value>)',
        'danger-dim':    'oklch(var(--c-danger-dim) / <alpha-value>)',
        warning:         'oklch(var(--c-warning) / <alpha-value>)',
        'warning-dim':   'oklch(var(--c-warning-dim) / <alpha-value>)',
        dim:             'oklch(var(--c-dim) / <alpha-value>)',
        rule:            'oklch(var(--c-rule) / <alpha-value>)',
        'rule-strong':   'oklch(var(--c-rule-strong) / <alpha-value>)',
        'rule-subtle':   'oklch(var(--c-rule-subtle) / <alpha-value>)',
        text:            'oklch(var(--c-text) / <alpha-value>)',
        'text-bright':   'oklch(var(--c-text-bright) / <alpha-value>)',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['JetBrains Mono', 'Fira Code', 'Consolas', 'monospace'],
      },
      animation: {
        'fade-in': 'fadeIn 0.3s ease-out',
        'slide-up': 'slideUp 0.3s ease-out',
        'pulse-subtle': 'pulseSubtle 2s ease-in-out infinite',
      },
      keyframes: {
        fadeIn: {
          '0%': { opacity: '0' },
          '100%': { opacity: '1' },
        },
        slideUp: {
          '0%': { opacity: '0', transform: 'translateY(8px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
        pulseSubtle: {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.6' },
        },
      },
    },
  },
  plugins: [],
}
