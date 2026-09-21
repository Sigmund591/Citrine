// Citrine Web UI — Theme Selector Component
// Provides a header dropdown to switch between all supported alchemical and developer themes.

import { useState, useRef, useEffect, useCallback, useMemo } from 'react'
import { THEME_LIST, getStoredTheme, applyTheme, type ThemeDefinition } from '../themes'

export default function ThemeSelector() {
  const [activeThemeId, setActiveThemeId] = useState<string>(getStoredTheme)
  const [isOpen, setIsOpen] = useState<boolean>(false)
  const [focusedIndex, setFocusedIndex] = useState<number>(-1)
  const containerRef = useRef<HTMLDivElement>(null)

  // Ensure DOM is in sync on mount
  useEffect(() => {
    const current = getStoredTheme()
    setActiveThemeId(current)
    applyTheme(current)
  }, [])

  const currentTheme: ThemeDefinition =
    THEME_LIST.find((t) => t.id === activeThemeId) || THEME_LIST[0]

  const handleSelectTheme = useCallback((themeId: string) => {
    setActiveThemeId(themeId)
    applyTheme(themeId)
    setIsOpen(false)
  }, [])

  // Close on click outside
  useEffect(() => {
    if (!isOpen) return
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [isOpen])

  // Keyboard navigation within the dropdown
  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (!isOpen) {
      if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault()
        setIsOpen(true)
        setFocusedIndex(THEME_LIST.findIndex((t) => t.id === activeThemeId))
      }
      return
    }

    if (e.key === 'Escape') {
      e.preventDefault()
      setIsOpen(false)
      return
    }

    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setFocusedIndex((prev) => (prev + 1) % THEME_LIST.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setFocusedIndex((prev) => (prev - 1 + THEME_LIST.length) % THEME_LIST.length)
    } else if (e.key === 'Enter' && focusedIndex >= 0) {
      e.preventDefault()
      handleSelectTheme(THEME_LIST[focusedIndex].id)
    }
  }

  // Group themes into Alchemical and Developer
  const groupedThemes = useMemo(() => {
    const alchemical = THEME_LIST.filter((t) => t.category === 'Alchemical')
    const developer = THEME_LIST.filter((t) => t.category === 'Developer')
    return [
      { label: 'Alchemical Opus', icon: '⚗️', items: alchemical },
      { label: 'Developer Classics', icon: '💻', items: developer },
    ]
  }, [])

  return (
    <div className="relative" ref={containerRef} onKeyDown={handleKeyDown}>
      {/* Trigger Button */}
      <button
        type="button"
        onClick={() => {
          setIsOpen((prev) => !prev)
          setFocusedIndex(THEME_LIST.findIndex((t) => t.id === activeThemeId))
        }}
        title={`Current Theme: ${currentTheme.name} (Click to change)`}
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        className="flex items-center space-x-2 px-2.5 py-1 rounded bg-bg/70 hover:bg-surface-hover text-dim hover:text-text border border-rule-subtle text-xs transition-colors cursor-pointer"
      >
        <span className="text-sm select-none" role="img" aria-label="Palette">
          🎨
        </span>
        <span className="hidden md:inline font-medium text-text-bright text-[11px]">
          {currentTheme.name}
        </span>
        {/* Swatch preview dots */}
        <div className="flex items-center space-x-1 pl-0.5">
          {currentTheme.swatches.map((color, i) => (
            <span
              key={i}
              className="w-2 h-2 rounded-full ring-1 ring-rule/50 shrink-0"
              style={{ backgroundColor: color }}
            />
          ))}
        </div>
        <svg
          className={`w-3 h-3 text-dim transition-transform duration-150 ${
            isOpen ? 'rotate-180' : ''
          }`}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
        >
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {/* Dropdown Menu */}
      {isOpen && (
        <div
          role="listbox"
          aria-label="Color Themes"
          className="absolute right-0 mt-1.5 w-80 rounded-xl bg-surface/95 border border-rule shadow-2xl backdrop-blur-md z-50 p-1.5 animate-slide-up overflow-hidden"
        >
          <div className="px-3 py-2 border-b border-rule/60 flex items-center justify-between text-[11px] font-mono text-dim">
            <span className="font-semibold text-text-bright flex items-center gap-1.5">
              <span>🎨</span> Color Themes
            </span>
            <span>{THEME_LIST.length} themes</span>
          </div>

          <div className="max-h-96 overflow-y-auto py-1 space-y-2">
            {groupedThemes.map((group) => (
              <div key={group.label}>
                <div className="px-2.5 py-1 text-[10px] font-mono tracking-wider text-dim uppercase flex items-center gap-1.5">
                  <span>{group.icon}</span>
                  <span>{group.label}</span>
                </div>

                <div className="space-y-0.5 mt-0.5">
                  {group.items.map((theme) => {
                    const globalIndex = THEME_LIST.findIndex((t) => t.id === theme.id)
                    const isSelected = theme.id === activeThemeId
                    const isFocused = globalIndex === focusedIndex

                    return (
                      <button
                        key={theme.id}
                        type="button"
                        role="option"
                        aria-selected={isSelected}
                        onClick={() => handleSelectTheme(theme.id)}
                        onMouseEnter={() => setFocusedIndex(globalIndex)}
                        className={`w-full text-left px-2.5 py-1.5 rounded-lg transition-colors flex items-center justify-between gap-2 text-xs group cursor-pointer ${
                          isSelected
                            ? 'bg-primary/15 border border-primary/30 text-text-bright'
                            : isFocused
                            ? 'bg-surface-hover text-text-bright border border-transparent'
                            : 'text-text hover:bg-surface-hover/60 border border-transparent'
                        }`}
                      >
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="font-medium text-text-bright truncate text-xs">
                              {theme.name}
                            </span>
                            {isSelected && (
                              <span className="text-[9px] font-mono font-bold text-primary px-1 py-0.2 rounded bg-primary/20">
                                Active
                              </span>
                            )}
                          </div>
                          <p className="text-[10px] text-dim truncate mt-0.5 group-hover:text-text/80 transition-colors">
                            {theme.tagline}
                          </p>
                        </div>

                        {/* Swatches & Checkmark */}
                        <div className="flex items-center space-x-1.5 shrink-0">
                          <div className="flex items-center -space-x-1">
                            {theme.swatches.map((color, i) => (
                              <span
                                key={i}
                                className="w-2.5 h-2.5 rounded-full ring-1 ring-surface shadow-xs"
                                style={{ backgroundColor: color }}
                              />
                            ))}
                          </div>
                          {isSelected ? (
                            <span className="text-primary font-bold text-xs pl-1">✓</span>
                          ) : (
                            <span className="w-3" />
                          )}
                        </div>
                      </button>
                    )
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
