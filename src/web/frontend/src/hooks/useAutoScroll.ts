// Citrine Web UI — Auto-scroll Hook
// Mirrors the _throttled_scroll logic from message_handlers_mixin.py
// Pins the chat to the bottom unless the user scrolls up.

import { useLayoutEffect, useRef, useCallback } from 'react'

export interface AutoScrollOptions {
  /** Session, tool call, or reasoning-block identity; changes reset follow. */
  identity?: unknown
  /** False while collapsed or while a different output tab is selected. */
  enabled?: boolean
  threshold?: number
}

export function useAutoScroll<T extends HTMLElement = HTMLDivElement>(
  dependency: unknown,
  { identity, enabled = true, threshold = 80 }: AutoScrollOptions = {},
) {
  const containerRef = useRef<T>(null)
  // Kept for existing callers; never scrollIntoView (it scrolls ancestors too).
  const sentinelRef = useRef<HTMLDivElement>(null)
  const userScrolledUpRef = useRef(false)
  const savedTopRef = useRef(0)
  const lastScrollRef = useRef(-Infinity)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const enabledRef = useRef(enabled)
  enabledRef.current = enabled

  const cancel = useCallback(() => {
    if (timerRef.current !== null) clearTimeout(timerRef.current)
    timerRef.current = null
  }, [])

  const scrollToBottom = useCallback(() => {
    const el = containerRef.current
    if (!enabledRef.current || userScrolledUpRef.current || !el || !el.clientHeight) return
    el.scrollTop = Math.max(0, el.scrollHeight - el.clientHeight)
    savedTopRef.current = el.scrollTop
    lastScrollRef.current = Date.now()
  }, [])

  const schedule = useCallback(() => {
    if (!enabledRef.current || userScrolledUpRef.current || timerRef.current !== null) return
    const remaining = 80 - (Date.now() - lastScrollRef.current)
    if (remaining <= 0) scrollToBottom()
    else timerRef.current = setTimeout(() => {
      timerRef.current = null
      scrollToBottom()
    }, remaining)
  }, [scrollToBottom])

  const handleScroll = useCallback(() => {
    const el = containerRef.current
    // Collapsing content can emit scroll events with zero geometry.
    if (!enabledRef.current || !el || !el.clientHeight) return

    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight)
    const distanceFromBottom = Math.max(0, maxScroll - el.scrollTop)

    if (userScrolledUpRef.current) {
      // Latched state: only re-attach when user explicitly scrolls back down to bottom
      if (distanceFromBottom <= threshold) {
        userScrolledUpRef.current = false
        savedTopRef.current = el.scrollTop
      } else {
        // User continues manual scrolling while detached; track position
        savedTopRef.current = el.scrollTop
        cancel()
      }
    } else {
      // Follow state: detach if user scrolls up away from bottom
      if (distanceFromBottom >= threshold) {
        userScrolledUpRef.current = true
        savedTopRef.current = el.scrollTop
        cancel()
      } else {
        savedTopRef.current = el.scrollTop
      }
    }
  }, [cancel, threshold])

  const jumpToBottom = useCallback(() => {
    cancel()
    userScrolledUpRef.current = false
    scrollToBottom()
  }, [cancel, scrollToBottom])

  useLayoutEffect(() => {
    cancel()
    userScrolledUpRef.current = false
    savedTopRef.current = 0
    lastScrollRef.current = -Infinity
    schedule()
  }, [identity, cancel, schedule])

  // Maintain viewport position when content height changes while detached
  const preserveViewportIfDetached = useCallback(() => {
    const el = containerRef.current
    if (!el || !enabledRef.current || !userScrolledUpRef.current) return
    if (el.scrollTop !== savedTopRef.current) {
      el.scrollTop = savedTopRef.current
    }
  }, [])

  // Run after each commit so conditionally mounted pre/output nodes are detected
  // without requiring callers to replace their existing object refs.
  const observedRef = useRef<T | null>(null)
  useLayoutEffect(() => {
    const el = containerRef.current
    if (!enabled || !el) {
      cancel()
      observedRef.current = null
      return
    }
    if (observedRef.current !== el) {
      observedRef.current = el
      if (userScrolledUpRef.current) el.scrollTop = savedTopRef.current
    } else if (userScrolledUpRef.current) {
      if (el.scrollTop !== savedTopRef.current) {
        el.scrollTop = savedTopRef.current
      }
    }

    const onContentGrowth = () => {
      if (userScrolledUpRef.current) {
        if (el.scrollTop !== savedTopRef.current) {
          el.scrollTop = savedTopRef.current
        }
      } else {
        schedule()
      }
    }

    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(onContentGrowth)
    const observeContent = () => {
      resize?.disconnect()
      resize?.observe(el)
      // Fixed-height scrollers do not resize when their contents grow. Observe
      // descendants too, including markdown images and collapsible work groups.
      el.querySelectorAll('*').forEach(child => resize?.observe(child))
    }
    observeContent()
    const mutation = new MutationObserver(() => { observeContent(); onContentGrowth() })
    mutation.observe(el, { childList: true, subtree: true, characterData: true, attributes: true })
    el.addEventListener('load', onContentGrowth, true)
    window.addEventListener('resize', onContentGrowth)
    if (!userScrolledUpRef.current) {
      schedule()
    }
    return () => {
      resize?.disconnect()
      mutation.disconnect()
      el.removeEventListener('load', onContentGrowth, true)
      window.removeEventListener('resize', onContentGrowth)
      cancel()
    }
  })

  useLayoutEffect(() => {
    if (userScrolledUpRef.current) {
      preserveViewportIfDetached()
    } else {
      schedule()
    }
  }, [dependency, enabled, schedule, preserveViewportIfDetached])

  return { containerRef, sentinelRef, handleScroll, jumpToBottom, userScrolledUpRef }
}
