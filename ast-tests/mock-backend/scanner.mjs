// A very small stand-in for CodeAudit's Static Analysis Engine (Module 8).
//
// It knows only the TWO rules that the sample repository breaks, and finds them with simple text
// matching. It does NOT test CodeAudit's real analysers (Bandit, Pylint, mypy, the AST rules ...).
// Those need the real backend: see "Run against the real backend" in README.md.
import { randomUUID } from 'node:crypto'

const RULES = [
  {
    pattern: /(?<![\w.])eval\((?!\s*["'])/,
    lines: 1,
    context: 1,
    rule_id: 'CA-SEC-001',
    rule_name: 'Unsafe code execution',
    category: 'Security',
    severity: 'CRITICAL',
    message: 'eval() runs code built from a non-constant value.',
    rule_description: 'eval, exec or compile called on a value that may not be constant',
    sources: ['ast', 'bandit:B307'],
  },
  {
    pattern: /^\s*except\s*:/,
    lines: 2, // the except line and the line under it
    context: 2,
    rule_id: 'CA-REL-001',
    rule_name: 'Bare except',
    category: 'Reliability',
    severity: 'LOW',
    message: 'Bare except: catches every exception.',
    rule_description: 'except: clause that catches every exception',
    sources: ['ast'],
  },
]

/** Scans the uploaded files (never running them) and returns the findings, most severe first. */
export function scanFiles(files, scanNumber) {
  const findings = []
  for (const rule of RULES) {
    for (const file of files.filter((f) => f.path.endsWith('.py'))) {
      const lines = file.text.split(/\r?\n/)
      lines.forEach((line, i) => {
        if (!rule.pattern.test(line)) return
        const first = Math.max(0, i - rule.context)
        findings.push({
          id: randomUUID(),
          rule_id: rule.rule_id,
          rule_name: rule.rule_name,
          category: rule.category,
          severity: rule.severity,
          file_path: file.path,
          line_start: i + 1,
          line_end: i + rule.lines,
          message: rule.message,
          analysers: ['STATIC'],
          status: 'OPEN',
          confidence: null,
          first_scan_number: scanNumber,
          fixed_in_scan_number: null,
          // Only in the details answer:
          rule_description: rule.rule_description,
          default_severity: rule.severity,
          evidence: {
            snippet: { code: lines.slice(first, i + rule.lines).join('\n'), start_line: first + 1 },
            sources: rule.sources,
          },
          last_scan_number: scanNumber,
        })
      })
    }
  }
  return findings
}
