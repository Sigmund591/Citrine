/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // Tokyo Night palette — translated from src/ui/theme.py
        bg:              '#13111c',
        surface:         '#1a1b2e',
        'surface-hover': '#252740',
        'surface-bright':'#2f3146',
        primary:         '#ff9e64',
        'primary-dim':   '#c47a4a',
        accent:          '#7aa2f7',
        'accent-dim':    '#5a7ec4',
        thinking:        '#bb9af7',
        success:         '#9ece6a',
        'success-dim':   '#7aab52',
        danger:          '#f7768e',
        'danger-dim':    '#c45e72',
        warning:         '#e0af68',
        'warning-dim':   '#b88f54',
        dim:             '#737ca8',
        rule:            '#3b4261',
        'rule-subtle':   '#2d3351',
        text:            '#c0caf5',
        'text-bright':   '#dce0f5',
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
