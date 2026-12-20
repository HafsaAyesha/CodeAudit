// Outside the 30% scope: Module 4 LLM-assisted fixes, validation and AI providers.
// Moved from src/presentation/pages/project/fixes/fixes.test.tsx.
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { FixSuggestion, ProvidersOverview, Validation, ValidationState } from '../../src/business/entities/ai'
import { fixesApi, providersApi, validationsApi } from '../../src/persistence/api/endpoints/ai'
import type { Project } from '../../src/business/entities/projects'
import { projectsApi } from '../../src/persistence/api/endpoints/projects'
import ProjectLayout from '../../src/presentation/layouts/ProjectLayout'
import { sideBySide } from '../../src/business/rules/diff'
import AIProvidersTab from '../../src/presentation/pages/settings/AIProvidersTab'
import FixSuggestionsPage from '../../src/presentation/pages/project/fixes/FixSuggestionsPage'
import ValidationPage from '../../src/presentation/pages/project/fixes/ValidationPage'

vi.mock('../../src/persistence/api/endpoints/projects', () => ({ projectsApi: { get: vi.fn() } }))
vi.mock('../../src/persistence/api/endpoints/ai', async (orig) => ({
  ...(await orig<typeof import('../../src/persistence/api/endpoints/ai')>()),
  providersApi: { list: vi.fn(), save: vi.fn(), remove: vi.fn(), setDefault: vi.fn() },
  fixesApi: { list: vi.fn(), request: vi.fn(), regenerate: vi.fn(), reject: vi.fn() },
  validationsApi: {
    start: vi.fn(), latest: vi.fn(), approve: vi.fn(), branchExists: vi.fn(),
    createPullRequest: vi.fn(), createPatch: vi.fn(), downloadPatch: vi.fn(),
  },
}))
vi.mock('../../src/persistence/api/endpoints/findings', async (orig) => ({
  ...(await orig<typeof import('../../src/persistence/api/endpoints/findings')>()),
  downloadBlob: vi.fn(),
}))

const project: Project = {
  id: 7, name: 'inventory-api', source_type: 'LOCAL', github_repo_full_name: null, branch: null,
  local_repository_id: 3, local_repository_name: 'legacy-billing', local_version: 2,
  local_uploaded_at: '2026-10-18T10:00:00Z', created_at: '', updated_at: '', last_scan: null,
  open_findings: { CRITICAL: 1, HIGH: 0, MEDIUM: 0, LOW: 0 }, has_active_work: false,
}

const DIFF = `--- a/app/a.py
+++ b/app/a.py
@@ -3,3 +3,3 @@
 
 def run(x):
-    return eval(x)
+    return int(x)
`

const ready: FixSuggestion = {
  id: 1, status: 'READY', provider: 'GEMINI', provider_label: 'Gemini', model: 'gemini-3.8-flash', diff: DIFF,
  file: 'app/a.py', explanation: 'Parses the value instead of evaluating it.', failure_reason: null, failure_kind: null,
  approved: false, delivered: false, verdict: null, edit_range: { file: 'app/a.py', start_line: 4, end_line: 5 }, updated_at: '',
  finding: {
    id: 'a', rule_id: 'CA-SEC-001', rule_name: 'Unsafe code execution', severity: 'CRITICAL', category: 'Security',
    message: 'eval()', file_path: 'app/a.py', line_start: 5, line_end: 5, status: 'OPEN',
  },
}
const failed: FixSuggestion = {
  ...ready, id: 2, status: 'FAILED', diff: null, explanation: null,
  failure_reason: 'Your Gemini API key was rejected. Replace it in Profile and Settings.', failure_kind: 'KEY_INVALID',
  finding: { ...ready.finding, id: 'b', rule_id: 'CA-REL-001', rule_name: 'Bare except', severity: 'LOW' },
}
const generating: FixSuggestion = { ...ready, id: 3, status: 'GENERATING', diff: null, explanation: null }

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>
}

function renderFixes(path = '/projects/7/fixes') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/projects/:projectId" element={<ProjectLayout />}>
          <Route path="fixes" element={<FixSuggestionsPage />} />
          <Route path="fixes/validation" element={<ValidationPage />} />
        </Route>
      </Routes>
      <Where />
    </MemoryRouter>,
  )
}

beforeEach(() => vi.mocked(projectsApi.get).mockResolvedValue(project))
afterEach(() => {
  vi.clearAllMocks()
  vi.useRealTimers()
})

describe('side-by-side diff', () => {
  it('pairs removed and added lines with their own line numbers', () => {
    const rows = sideBySide(DIFF)
    expect(rows).toHaveLength(3)
    expect(rows[2]).toEqual({
      left: { n: 5, text: '    return eval(x)', kind: 'del' },
      right: { n: 5, text: '    return int(x)', kind: 'add' },
    })
  })
})

describe('AI Fixes (MK9.1)', () => {
  it('shows ready and failed cards with the data-sharing notice', async () => {
    vi.mocked(fixesApi.list).mockResolvedValue({ scan_number: 2, scan_is_current: true, items: [ready, failed] })
    renderFixes()
    const card = await screen.findByLabelText('Fix for Unsafe code execution')
    expect(within(card).getByText('Ready')).toBeInTheDocument()
    expect(within(card).getByLabelText('Original code')).toHaveTextContent('return eval(x)')
    expect(within(card).getByLabelText('Suggested code')).toHaveTextContent('return int(x)')
    expect(within(card).getByText('Parses the value instead of evaluating it.')).toBeInTheDocument()
    expect(screen.getByText('What is sent to Gemini')).toBeInTheDocument()
    expect(screen.getByText(/Your whole repository is\s+never sent/)).toBeInTheDocument()

    const bad = screen.getByLabelText('Fix for Bare except')
    expect(within(bad).getByText(/API key was rejected/)).toBeInTheDocument()
    expect(within(bad).getByRole('link', { name: /Update your Gemini key/ })).toHaveAttribute('href', '/settings/ai-providers')
  })

  it('rejects a fix and requests a new one (E9.5, E9.6)', async () => {
    vi.mocked(fixesApi.list).mockResolvedValue({ scan_number: 2, scan_is_current: true, items: [ready] })
    vi.mocked(fixesApi.reject).mockResolvedValue({ ...ready, status: 'REJECTED' })
    vi.mocked(fixesApi.regenerate).mockResolvedValue({ ...ready, status: 'GENERATING', diff: null })
    renderFixes()
    const card = await screen.findByLabelText('Fix for Unsafe code execution')
    await userEvent.click(within(card).getByRole('button', { name: 'Reject' }))
    expect(fixesApi.reject).toHaveBeenCalledWith(7, 1)
    expect(await within(card).findByText('Rejected')).toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: 'Reject' })).not.toBeInTheDocument()
    await userEvent.click(within(card).getByRole('button', { name: 'Request New Fix' }))
    expect(fixesApi.regenerate).toHaveBeenCalledWith(7, 1)
    expect(await within(card).findByText('Generating')).toBeInTheDocument()
  })

  it('polls while a fix is generating', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(fixesApi.list)
      .mockResolvedValueOnce({ scan_number: 2, scan_is_current: true, items: [generating] })
      .mockResolvedValue({ scan_number: 2, scan_is_current: true, items: [{ ...generating, status: 'READY', diff: DIFF }] })
    renderFixes()
    expect(await screen.findByLabelText('Generating')).toBeInTheDocument()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3100)
    })
    expect(await screen.findByText('Ready')).toBeInTheDocument()
  })

  it('explains how to start when there are no fixes', async () => {
    vi.mocked(fixesApi.list).mockResolvedValue({ scan_number: 2, scan_is_current: true, items: [] })
    renderFixes()
    expect(await screen.findByText(/No AI fixes yet/)).toBeInTheDocument()
  })
})

describe('AI Providers (MK3.4)', () => {
  const base: ProvidersOverview = {
    default_provider: 'GEMINI',
    notice: 'When you request a fix, the finding evidence is sent.',
    providers: [
      { provider: 'GEMINI', label: 'Gemini', model: 'gemini-3.8-flash', status: 'VERIFIED', key_last_four: '3fQa', is_default: true, verified_at: '', status_reason: null, base_url: null, user_configured: false },
      { provider: 'OPENAI', label: 'OpenAI', model: 'gpt-6.2-sol', status: 'NOT_CONFIGURED', key_last_four: null, is_default: false, verified_at: null, status_reason: null, base_url: null, user_configured: false },
      { provider: 'ANTHROPIC', label: 'Anthropic', model: 'claude-opus-5-5', status: 'INVALID', key_last_four: 'x9Lm', is_default: false, verified_at: '', status_reason: 'Replace this key to use it again.', base_url: null, user_configured: false },
      { provider: 'LOCAL', label: 'Local LLM', model: 'Chosen by you', status: 'NOT_CONFIGURED', key_last_four: null, is_default: false, verified_at: null, status_reason: null, base_url: null, user_configured: true },
    ],
  }

  function renderTab() {
    return render(
      <MemoryRouter>
        <AIProvidersTab />
      </MemoryRouter>,
    )
  }

  it('shows each provider with its status, model and masked key', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(base)
    renderTab()
    const gemini = await screen.findByRole('form', { name: 'Gemini' })
    expect(within(gemini).getByText('Verified')).toBeInTheDocument()
    expect(within(gemini).getByText('••••••••••••3fQa')).toBeInTheDocument()
    expect(within(gemini).getByText('gemini-3.8-flash')).toBeInTheDocument()
    const anthropic = screen.getByRole('form', { name: 'Anthropic' })
    expect(within(anthropic).getByText(/Replace this key to use it again/)).toBeInTheDocument()
    const select = screen.getByLabelText('Default provider for AI fixes') as HTMLSelectElement
    expect([...select.options].map((o) => o.value)).toEqual(['GEMINI'])
    expect(screen.getByText(base.notice)).toBeInTheDocument()
  })

  it('saves a key after verification (E3.28)', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(base)
    vi.mocked(providersApi.save).mockResolvedValue({
      ...base,
      providers: base.providers.map((p) => (p.provider === 'OPENAI' ? { ...p, status: 'VERIFIED', key_last_four: '9999' } : p)),
    })
    renderTab()
    const openai = await screen.findByRole('form', { name: 'OpenAI' })
    await userEvent.type(within(openai).getByLabelText('API key'), 'sk-test-9999')
    await userEvent.click(within(openai).getByRole('button', { name: 'Save Key' }))
    expect(providersApi.save).toHaveBeenCalledWith('OPENAI', { api_key: 'sk-test-9999' })
    expect(await within(openai).findByText('••••••••••••9999')).toBeInTheDocument()
    expect(within(openai).getByText('Key verified and saved.')).toBeInTheDocument()
  })

  it('saves a Local LLM server address and model, with an optional key', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(base)
    vi.mocked(providersApi.save).mockResolvedValue({
      ...base,
      providers: base.providers.map((p) =>
        p.provider === 'LOCAL'
          ? { ...p, status: 'VERIFIED', model: 'llama3.1:8b', base_url: 'http://localhost:11434/v1', key_last_four: '' }
          : p,
      ),
    })
    renderTab()
    const card = await screen.findByRole('form', { name: 'Local LLM' })
    const save = within(card).getByRole('button', { name: 'Check and Save' })
    expect(save).toBeDisabled()
    await userEvent.type(within(card).getByLabelText('Server address'), 'http://localhost:11434/v1')
    await userEvent.type(within(card).getByLabelText('Model'), 'llama3.1:8b')
    await userEvent.click(save)
    expect(providersApi.save).toHaveBeenCalledWith('LOCAL', { api_key: '', base_url: 'http://localhost:11434/v1', model: 'llama3.1:8b' })
    expect(await within(card).findByText('llama3.1:8b')).toBeInTheDocument()
    expect(within(card).getByText('http://localhost:11434/v1')).toBeInTheDocument()
    expect(within(card).getByText('No key')).toBeInTheDocument()
    expect(within(card).getByText('Server checked and saved.')).toBeInTheDocument()
  })

  it('shows a Local LLM error next to the field it concerns', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(base)
    const { AxiosError } = await import('axios')
    const message = "The server doesn't have the model mistral."
    vi.mocked(providersApi.save).mockRejectedValueOnce(
      Object.assign(new AxiosError('x'), { response: { status: 422, data: { detail: { code: 'validation_error', message, fields: { model: message } } } } }),
    )
    renderTab()
    const card = await screen.findByRole('form', { name: 'Local LLM' })
    await userEvent.type(within(card).getByLabelText('Server address'), 'http://localhost:11434/v1')
    await userEvent.type(within(card).getByLabelText('Model'), 'mistral')
    await userEvent.click(within(card).getByRole('button', { name: 'Check and Save' }))
    expect(await within(card).findByText(message)).toBeInTheDocument()
    expect(within(card).getByLabelText('Model')).toHaveClass('err')
  })

  it('shows a rejected key and a Retry when the provider is unreachable (E3.29, E3.30)', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(base)
    const { AxiosError } = await import('axios')
    const fail = (status: number, detail: object) =>
      Object.assign(new AxiosError('x'), { response: { status, data: { detail } } })
    vi.mocked(providersApi.save)
      .mockRejectedValueOnce(fail(422, { code: 'key_rejected', message: 'The provider rejected this key.', fields: { api_key: 'The provider rejected this key.' } }))
      .mockRejectedValueOnce(fail(502, { code: 'provider_unreachable', message: "Couldn't reach OpenAI to check the key. Try again." }))
    renderTab()
    const openai = await screen.findByRole('form', { name: 'OpenAI' })
    await userEvent.type(within(openai).getByLabelText('API key'), 'sk-bad-1234')
    await userEvent.click(within(openai).getByRole('button', { name: 'Save Key' }))
    expect(await within(openai).findByText('The provider rejected this key.')).toBeInTheDocument()
    await userEvent.click(within(openai).getByRole('button', { name: 'Save Key' }))
    expect(await within(openai).findByText(/Couldn't reach OpenAI/)).toBeInTheDocument()
    expect(within(openai).getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('offers Retry only for temporary failures, not for a used-up quota', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(base)
    const { AxiosError } = await import('axios')
    const fail = (status: number, detail: object) =>
      Object.assign(new AxiosError('x'), { response: { status, data: { detail } } })
    const quota = 'This key works, but its OpenAI quota or credit is used up.'
    vi.mocked(providersApi.save)
      .mockRejectedValueOnce(fail(504, { code: 'provider_timeout', message: 'OpenAI did not respond in time. Try again.' }))
      .mockRejectedValueOnce(fail(422, { code: 'quota_exceeded', message: quota, fields: { api_key: quota } }))
    renderTab()
    const openai = await screen.findByRole('form', { name: 'OpenAI' })
    await userEvent.type(within(openai).getByLabelText('API key'), 'sk-key-1234')
    await userEvent.click(within(openai).getByRole('button', { name: 'Save Key' }))
    expect(await within(openai).findByText(/did not respond in time/)).toBeInTheDocument()
    await userEvent.click(within(openai).getByRole('button', { name: 'Retry' }))
    expect(await within(openai).findByText(quota)).toBeInTheDocument()
    expect(within(openai).getByRole('button', { name: 'Save Key' })).toBeInTheDocument()
    expect(within(openai).getByLabelText('API key')).toHaveAttribute('type', 'password')
  })

  it('keeps the page when saving the default fails', async () => {
    const two: ProvidersOverview = {
      ...base,
      providers: base.providers.map((p) => (p.provider === 'ANTHROPIC' ? { ...p, status: 'VERIFIED', status_reason: null } : p)),
    }
    vi.mocked(providersApi.list).mockResolvedValue(two)
    const { AxiosError } = await import('axios')
    vi.mocked(providersApi.setDefault).mockRejectedValueOnce(
      Object.assign(new AxiosError('x'), {
        response: { status: 422, data: { detail: { code: 'validation_error', message: 'Only a provider with a verified key can be the default.' } } },
      }),
    )
    renderTab()
    await userEvent.selectOptions(await screen.findByLabelText('Default provider for AI fixes'), 'ANTHROPIC')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Only a provider with a verified key can be the default.')).toBeInTheDocument()
    expect(screen.getByRole('form', { name: 'Gemini' })).toBeInTheDocument()
  })

  it('removes a key after confirming (E3.32)', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(base)
    vi.mocked(providersApi.remove).mockResolvedValue({
      ...base,
      default_provider: null,
      providers: base.providers.map((p) =>
        p.provider === 'GEMINI' ? { ...p, status: 'NOT_CONFIGURED', key_last_four: null, is_default: false } : p,
      ),
    })
    renderTab()
    const gemini = await screen.findByRole('form', { name: 'Gemini' })
    await userEvent.click(within(gemini).getByRole('button', { name: 'Remove Key' }))
    await userEvent.click(within(gemini).getByRole('button', { name: 'Remove' }))
    expect(providersApi.remove).toHaveBeenCalledWith('GEMINI')
    expect(await within(gemini).findByText('Not configured')).toBeInTheDocument()
    expect(screen.getByText('AI fixes are unavailable until a key is verified.')).toBeInTheDocument()
  })
})

describe('Validation and Delivery (MK9.2)', () => {
  const second: FixSuggestion = {
    ...ready, id: 4, edit_range: { file: 'app/a.py', start_line: 5, end_line: 9 },
    finding: { ...ready.finding, id: 'c', rule_id: 'CA-SEC-002', rule_name: 'SQL injection pattern', line_start: 8 },
  }
  const third: FixSuggestion = {
    ...ready, id: 5, edit_range: { file: 'app/b.py', start_line: 1, end_line: 3 },
    finding: { ...ready.finding, id: 'd', rule_id: 'CA-SEC-003', rule_name: 'Shell injection', file_path: 'app/b.py' },
  }

  const validation: Validation = {
    id: 9, status: 'COMPLETED', current_stage: 'DONE', failure_reason: null, queued_at: '', finished_at: '',
    fixes: [
      { fix_id: 1, rule_id: 'CA-SEC-001', rule_name: 'Unsafe code execution', file: 'app/a.py', line: 5, verdict: 'PASSED',
        verdict_reason: null, target_resolved: true, new_findings: [], approved: false, delivered: false, fix_status: 'READY' },
      { fix_id: 5, rule_id: 'CA-SEC-003', rule_name: 'Shell injection', file: 'app/b.py', line: 2, verdict: 'VALIDATION_FAILED',
        verdict_reason: 'Target finding still reported', target_resolved: false,
        new_findings: [{ rule_id: 'CA-SEC-009', rule_name: 'x', severity: 'HIGH', file: 'app/b.py', line: 3, message: 'm' }],
        approved: false, delivered: false, fix_status: 'READY' },
    ],
  }

  it('blocks overlapping fixes and validates the selected ones (E9.7, E9.8)', async () => {
    vi.mocked(fixesApi.list).mockResolvedValue({ scan_number: 2, scan_is_current: true, items: [ready, second, third, failed] })
    vi.mocked(validationsApi.start).mockResolvedValue(validation)
    vi.mocked(validationsApi.latest).mockResolvedValue({ validation: { ...validation, status: 'RUNNING', current_stage: 'APPLYING' }, delivery_summary: null, last_delivery: null })
    renderFixes()
    await screen.findByLabelText('Fix for Unsafe code execution')
    expect(screen.getByRole('checkbox', { name: /CA-REL-001/ })).toBeDisabled() // failed fixes cannot be validated
    await userEvent.click(screen.getByRole('checkbox', { name: /CA-SEC-001/ }))
    await userEvent.click(screen.getByRole('checkbox', { name: /CA-SEC-002/ }))
    expect(screen.getByRole('checkbox', { name: /CA-SEC-002/ })).not.toBeChecked()
    expect(within(screen.getByLabelText('Fix for SQL injection pattern')).getByText('These fixes change the same lines.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox', { name: /CA-SEC-003/ }))
    expect(screen.getByText('2 fixes selected')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Validate Selected' }))
    expect(validationsApi.start).toHaveBeenCalledWith(7, [1, 5])
    expect(await screen.findByTestId('where')).toHaveTextContent('/projects/7/fixes/validation')
    expect(await screen.findByText('Applying fixes')).toBeInTheDocument()
  })

  it('shows verdicts and approves only passed fixes (E9.11, E9.13)', async () => {
    const patchDelivery = { id: 3, type: 'PATCH' as const, branch_name: null, pr_title: null, pr_number: null, pr_url: null, created_at: '', fix_ids: [1] }
    const noneApproved = { type: 'PATCH' as const, scan_number: 2, revision: 'v2', fix_ids: [], files: [], file_name: 'inventory-api_scan-2_fixes.patch' }
    vi.mocked(validationsApi.latest)
      .mockResolvedValueOnce({ validation, delivery_summary: noneApproved, last_delivery: null })
      .mockResolvedValue({ validation, delivery_summary: noneApproved, last_delivery: patchDelivery })
    vi.mocked(validationsApi.approve).mockResolvedValue({
      validation: { ...validation, fixes: validation.fixes.map((f) => (f.fix_id === 1 ? { ...f, approved: true } : f)) },
      delivery_summary: { type: 'PATCH', scan_number: 2, revision: 'v2', fix_ids: [1], files: [{ file: 'app/a.py', added: 1, removed: 1 }], file_name: 'inventory-api_scan-2_fixes.patch' },
    })
    vi.mocked(validationsApi.createPatch).mockResolvedValue({ id: 3, type: 'PATCH', branch_name: null, pr_title: null, pr_number: null, pr_url: null, created_at: '', fix_ids: [1] })
    vi.mocked(validationsApi.downloadPatch).mockResolvedValue({ blob: new Blob(['diff']), name: 'inventory-api_scan-2_fixes.patch' })
    renderFixes('/projects/7/fixes/validation')
    expect(await screen.findByText('Target finding still reported')).toBeInTheDocument()
    expect(screen.getByText('CA-SEC-009 in b.py:3')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Approve fix for CA-SEC-003' })).toBeDisabled()
    await userEvent.click(screen.getByRole('checkbox', { name: 'Approve fix for CA-SEC-001' }))
    await userEvent.click(screen.getByRole('button', { name: 'Approve Selected Fixes (1)' }))
    expect(validationsApi.approve).toHaveBeenCalledWith(7, 9, [1])
    await userEvent.click(await screen.findByRole('button', { name: 'Download Patch' }))
    expect(validationsApi.createPatch).toHaveBeenCalledWith(7)
    const how = await screen.findByLabelText('How to apply')
    expect(how).toHaveTextContent('git apply inventory-api_scan-2_fixes.patch')
  })

  it('does not offer to approve a fix again once it is delivered', async () => {
    const delivered = { ...validation, fixes: validation.fixes.map((f) => (f.fix_id === 1 ? { ...f, approved: true, delivered: true } : f)) }
    const patchDelivery = { id: 3, type: 'PATCH' as const, branch_name: null, pr_title: null, pr_number: null, pr_url: null, created_at: '', fix_ids: [1] }
    const summary = { type: 'PATCH' as const, scan_number: 2, revision: 'v2', fix_ids: [1], files: [{ file: 'app/a.py', added: 1, removed: 1 }], file_name: 'inventory-api_scan-2_fixes.patch' }
    vi.mocked(validationsApi.latest)
      .mockResolvedValueOnce({ validation, delivery_summary: null, last_delivery: null })
      .mockResolvedValue({ validation: delivered, delivery_summary: null, last_delivery: patchDelivery })
    vi.mocked(validationsApi.approve).mockResolvedValue({
      validation: { ...validation, fixes: validation.fixes.map((f) => (f.fix_id === 1 ? { ...f, approved: true } : f)) },
      delivery_summary: summary,
    })
    vi.mocked(validationsApi.createPatch).mockResolvedValue(patchDelivery)
    vi.mocked(validationsApi.downloadPatch).mockResolvedValue({ blob: new Blob(['diff']), name: summary.file_name })
    renderFixes('/projects/7/fixes/validation')
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Approve fix for CA-SEC-001' }))
    await userEvent.click(screen.getByRole('button', { name: 'Approve Selected Fixes (1)' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Download Patch' }))
    expect(await screen.findByRole('button', { name: 'Approve Selected Fixes (0)' })).toBeDisabled()
  })

  it('creates a Pull Request and refuses an existing branch (E9.14, E9.15)', async () => {
    vi.mocked(projectsApi.get).mockResolvedValue({ ...project, source_type: 'GITHUB', github_repo_full_name: 'acme/pay', branch: 'main', local_repository_id: null })
    const state: ValidationState = {
      validation: { ...validation, fixes: [{ ...validation.fixes[0], approved: true }] },
      delivery_summary: {
        type: 'PULL_REQUEST', scan_number: 2, revision: 'a3f9c21deadbeef', fix_ids: [1],
        files: [{ file: 'app/a.py', added: 3, removed: 1 }], branch_name: 'codeaudit/fix-scan-2-unsafe-code-execution',
        target_branch: 'main', pr_title: 'CodeAudit: fix unsafe code execution in a.py',
      },
      last_delivery: null,
    }
    const pr = {
      id: 1, type: 'PULL_REQUEST' as const, branch_name: 'codeaudit/x', pr_title: 't', pr_number: 47,
      pr_url: 'https://github.com/acme/pay/pull/47', created_at: '', fix_ids: [1],
    }
    vi.mocked(validationsApi.latest)
      .mockResolvedValueOnce(state)
      .mockResolvedValue({ ...state, delivery_summary: { ...state.delivery_summary!, fix_ids: [] }, last_delivery: pr })
    vi.mocked(validationsApi.branchExists).mockImplementation(async (_p, name) => name === 'main')
    vi.mocked(validationsApi.createPullRequest).mockResolvedValue({
      id: 1, type: 'PULL_REQUEST', branch_name: 'codeaudit/x', pr_title: 't', pr_number: 47,
      pr_url: 'https://github.com/acme/pay/pull/47', created_at: '', fix_ids: [1],
    })
    renderFixes('/projects/7/fixes/validation')
    const branch = await screen.findByLabelText('New branch')
    expect(branch).toHaveValue('codeaudit/fix-scan-2-unsafe-code-execution')
    expect(screen.getByText(/created from commit a3f9c21/)).toBeInTheDocument()
    await userEvent.clear(branch)
    await userEvent.type(branch, 'main')
    expect(await screen.findByText('Branch already exists.', {}, { timeout: 2000 })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create Pull Request' })).toBeDisabled()
    await userEvent.clear(branch)
    await userEvent.type(branch, 'codeaudit/x')
    await userEvent.click(screen.getByRole('button', { name: 'Create Pull Request' }))
    expect(validationsApi.createPullRequest).toHaveBeenCalledWith(7, 'codeaudit/x', 'CodeAudit: fix unsafe code execution in a.py')
    expect(await screen.findByText('Pull Request #47 created')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open on GitHub/ })).toHaveAttribute('href', 'https://github.com/acme/pay/pull/47')
  })

  it('shows a failed validation run (E9.12)', async () => {
    vi.mocked(validationsApi.latest).mockResolvedValue({
      validation: { ...validation, status: 'FAILED', current_stage: 'ANALYSING', failure_reason: 'Validation exceeded the 30-minute limit. No fix was approved.' },
      delivery_summary: null, last_delivery: null,
    })
    renderFixes('/projects/7/fixes/validation')
    expect(await screen.findByText(/Validation Failed: Validation exceeded/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Approve Selected/ })).not.toBeInTheDocument()
  })
})
