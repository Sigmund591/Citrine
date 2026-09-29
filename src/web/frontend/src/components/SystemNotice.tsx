// Citrine Web UI — SystemNotice Component
// Inline info/warning/error messages.

interface SystemNoticeProps {
  text: string
  level: 'info' | 'warning' | 'error'
}

function noticeStyles(level: string) {
  switch (level) {
    case 'error':
      return { icon: '✗', color: 'text-danger', border: 'border-danger/30', bg: 'bg-danger/5' }
    case 'warning':
      return { icon: '⚠', color: 'text-warning', border: 'border-warning/30', bg: 'bg-warning/5' }
    default:
      return { icon: '•', color: 'text-accent', border: 'border-accent/30', bg: 'bg-accent/5' }
  }
}

export default function SystemNotice({ text, level }: SystemNoticeProps) {
  const styles = noticeStyles(level)

  return (
    <div className={`mx-3 my-1 px-3 py-1.5 rounded text-xs font-mono border-l-2 animate-fade-in
                    ${styles.border} ${styles.bg}`}>
      <span className={styles.color}>{styles.icon} </span>
      <span className="text-dim">{text}</span>
    </div>
  )
}
