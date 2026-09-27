// Citrine Web UI — Auto-scroll Hook
// Mirrors the _throttled_scroll logic from message_handlers_mixin.py
// Pins the chat to the bottom unless the user scrolls up.

import { useEffect, useRef, useCallback } from 'react'

export function useAutoScroll(dependency: unknown) {
  const containerRef = useRef<HTMLDivElement>(null)
  const sentinelRef = useRef<HTMLDivElement>(null)
  const userScrolledUpRef = useRef(false)
  const lastScrollRef = useRef(0)

  // Track whether the user has scrolled away from the bottom
  const handleScroll = useCallback(() => {
    const container = containerRef.current
    if (!container) return

    const threshold = 80 // px from bottom
    const isAtBottom =
      container.scrollHeight - container.scrollTop - container.clientHeight < threshold
    userScrolledUpRef.current = !isAtBottom
  }, [])

  // Scroll to bottom when new content arrives (throttled with trailing execution)
  useEffect(() => {
    if (userScrolledUpRef.current) return

    const scrollToBottom = () => {
      const container = containerRef.current
      if (container && !userScrolledUpRef.current) {
        container.scrollTop = container.scrollHeight
      }
      sentinelRef.current?.scrollIntoView({ behavior: 'instant' })
    }

    const now = Date.now()
    const elapsed = now - lastScrollRef.current

    if (elapsed >= 80) {
      lastScrollRef.current = now
      scrollToBottom()
    } else {
      const timer = setTimeout(() => {
        if (!userScrolledUpRef.current) {
          lastScrollRef.current = Date.now()
          scrollToBottom()
        }
      }, 80 - elapsed)
      return () => clearTimeout(timer)
    }
  }, [dependency])

  const jumpToBottom = useCallback(() => {
    userScrolledUpRef.current = false
    const container = containerRef.current
    if (container) {
      container.scrollTop = container.scrollHeight
    }
    sentinelRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [])

  return { containerRef, sentinelRef, handleScroll, jumpToBottom, userScrolledUpRef }
}
