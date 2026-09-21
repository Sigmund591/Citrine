/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // Dynamic theme palette driven by CSS variables with full alpha modifier support (/90, /20, etc.)
        bg:              'rgb(var(--c-bg) / <alpha-value>)',
        surface:         'rgb(var(--c-surface) / <alpha-value>)',
        'surface-hover': 'rgb(var(--c-surface-hover) / <alpha-value>)',
        'surface-bright':'rgb(var(--c-surface-bright) / <alpha-value>)',
        primary:         'rgb(var(--c-primary) / <alpha-value>)',
        'primary-dim':   'rgb(var(--c-primary-dim) / <alpha-value>)',
        'primary-bright':'rgb(var(--c-primary-bright) / <alpha-value>)',
        accent:          'rgb(var(--c-accent) / <alpha-value>)',
        'accent-dim':    'rgb(var(--c-accent-dim) / <alpha-value>)',
        'accent-bright': 'rgb(var(--c-accent-bright) / <alpha-value>)',
        thinking:        'rgb(var(--c-thinking) / <alpha-value>)',
        success:         'rgb(var(--c-success) / <alpha-value>)',
        'success-dim':   'rgb(var(--c-success-dim) / <alpha-value>)',
        danger:          'rgb(var(--c-danger) / <alpha-value>)',
        'danger-dim':    'rgb(var(--c-danger-dim) / <alpha-value>)',
        warning:         'rgb(var(--c-warning) / <alpha-value>)',
        'warning-dim':   'rgb(var(--c-warning-dim) / <alpha-value>)',
        dim:             'rgb(var(--c-dim) / <alpha-value>)',
        rule:            'rgb(var(--c-rule) / <alpha-value>)',
        'rule-subtle':   'rgb(var(--c-rule-subtle) / <alpha-value>)',
        text:            'rgb(var(--c-text) / <alpha-value>)',
        'text-bright':   'rgb(var(--c-text-bright) / <alpha-value>)',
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
