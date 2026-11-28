/** Side-by-side rows from a unified diff (FR9.4). */
export type DiffCell = { n: number; text: string; kind: 'ctx' | 'del' | 'add' } | null
export type DiffRow = { left: DiffCell; right: DiffCell } | { gap: true }

export function sideBySide(diff: string): DiffRow[] {
  const rows: DiffRow[] = []
  let oldNo = 0
  let newNo = 0
  let dels: DiffCell[] = []
  let adds: DiffCell[] = []
  const flush = () => {
    for (let i = 0; i < Math.max(dels.length, adds.length); i++)
      rows.push({ left: dels[i] ?? null, right: adds[i] ?? null })
    dels = []
    adds = []
  }
  for (const line of diff.split('\n')) {
    if (line.startsWith('---') || line.startsWith('+++') || line.startsWith('\\')) continue
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line)
    if (hunk) {
      flush()
      if (rows.length) rows.push({ gap: true })
      oldNo = Number(hunk[1])
      newNo = Number(hunk[2])
      continue
    }
    if (line.startsWith('-')) dels.push({ n: oldNo++, text: line.slice(1), kind: 'del' })
    else if (line.startsWith('+')) adds.push({ n: newNo++, text: line.slice(1), kind: 'add' })
    else if (line.startsWith(' ')) {
      flush()
      const text = line.slice(1)
      rows.push({ left: { n: oldNo++, text, kind: 'ctx' }, right: { n: newNo++, text, kind: 'ctx' } })
    }
  }
  flush()
  return rows
}
