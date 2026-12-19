// Outside the 30% scope: Module 2 Project Configuration. Moved from src/presentation/pages/project/projects.test.tsx.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Catalogue, Project, ProjectSettings } from '../../src/business/entities/projects'
import { projectsApi } from '../../src/persistence/api/endpoints/projects'
import { githubApi, localReposApi } from '../../src/persistence/api/endpoints/repositories'
import ProjectLayout from '../../src/presentation/layouts/ProjectLayout'
import ProjectFormPage from '../../src/presentation/pages/projects/ProjectFormPage'
import ProjectsPage from '../../src/presentation/pages/projects/ProjectsPage'
import ProjectSettingsPage from '../../src/presentation/pages/project/ProjectSettingsPage'

vi.mock('../../src/persistence/api/endpoints/projects', () => ({
  projectsApi: {
    list: vi.fn(), get: vi.fn(), create: vi.fn(), update: vi.fn(), remove: vi.fn(), folders: vi.fn(),
    catalogue: vi.fn(), settings: vi.fn(), saveArchitecture: vi.fn(), saveRules: vi.fn(),
    saveThresholds: vi.fn(), saveExclusions: vi.fn(),
  },
}))
vi.mock('../../src/persistence/api/endpoints/repositories', () => ({
  githubApi: { connection: vi.fn(), repositories: vi.fn(), branches: vi.fn() },
  localReposApi: { list: vi.fn() },
}))

const project: Project = {
  id: 7, name: 'inventory-api', source_type: 'LOCAL', github_repo_full_name: null, branch: null,
  local_repository_id: 3, local_repository_name: 'legacy-billing', local_version: 1,
  local_uploaded_at: '2026-10-18T10:00:00Z', created_at: '', updated_at: '', last_scan: null,
  open_findings: { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0 }, has_active_work: false,
}

const thresholds = {
  max_function_lines: 50, max_class_lines: 300, max_module_lines: 1000, max_nesting: 5,
  max_complexity: 10, min_duplicate_lines: 4, docstrings_required: ['CLASS', 'PUBLIC_FUNCTION'] as ('CLASS' | 'PUBLIC_FUNCTION')[],
}
const catalogue: Catalogue = {
  analysers: [
    { id: 'STATIC', name: 'Static Analysis', rules: [{ id: 'CA-SEC-002', analyser: 'STATIC', category: 'Security', name: 'SQL injection pattern', description: 'd', severity: 'HIGH' }] },
    { id: 'SE_STANDARDS', name: 'SE Standards', rules: [{ id: 'CA-SE-001', analyser: 'SE_STANDARDS', category: 'M', name: 'Long function', description: 'd', severity: 'MEDIUM' }] },
  ],
  ml_confidence_threshold: 0.72,
  default_thresholds: thresholds,
  default_exclusions: ['.git', 'venv', '.venv', '__pycache__'],
}
const settings: ProjectSettings = {
  architecture: { layers: [], allowed: [] },
  enabled_analysers: ['STATIC'],
  rule_settings: {},
  thresholds,
  exclusions: ['.git', 'venv'],
  pr_comments_enabled: false,
  updated_at: '',
}

function renderSettings() {
  return render(
    <MemoryRouter initialEntries={['/projects/7/settings']}>
      <Routes>
        <Route path="/projects/:projectId" element={<ProjectLayout />}>
          <Route path="settings" element={<ProjectSettingsPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(projectsApi.get).mockResolvedValue(project)
  vi.mocked(projectsApi.settings).mockResolvedValue(settings)
  vi.mocked(projectsApi.catalogue).mockResolvedValue(catalogue)
  vi.mocked(projectsApi.folders).mockResolvedValue(['app', 'app/api'])
})

describe('projects', () => {
  it('shows the empty state (E4.1)', async () => {
    vi.mocked(projectsApi.list).mockResolvedValue([])
    render(<MemoryRouter><ProjectsPage /></MemoryRouter>)
    expect(await screen.findByText('You have no projects yet')).toBeInTheDocument()
  })

  it('tells the user to connect GitHub first (E4.4)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue({ configured: true, connected: false, status: null, account_login: null, account_type: null, repository_count: null, connected_at: null, last_refreshed_at: null, manage_url: null, permissions: [] })
    vi.mocked(localReposApi.list).mockResolvedValue([])
    render(<MemoryRouter><ProjectFormPage /></MemoryRouter>)
    expect(await screen.findByText(/Connect GitHub first/)).toBeInTheDocument()
  })

  it('creates a local project', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue({ configured: true, connected: false, status: null, account_login: null, account_type: null, repository_count: null, connected_at: null, last_refreshed_at: null, manage_url: null, permissions: [] })
    vi.mocked(localReposApi.list).mockResolvedValue([
      { id: 3, name: 'legacy-billing', latest_version: 1, created_at: '', linked_project: null, current: { version_number: 1, archive_size_bytes: 1000, extracted_size_bytes: 1000, python_file_count: 2, uploaded_at: '', scan_numbers: [] }, versions: [] },
    ])
    vi.mocked(projectsApi.create).mockResolvedValue(project)
    render(<MemoryRouter initialEntries={['/projects/new?source=local&local=3']}><Routes><Route path="/projects/new" element={<ProjectFormPage />} /><Route path="/projects/:id" element={<p>opened</p>} /></Routes></MemoryRouter>)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Project name'), 'inventory-api')
    await screen.findByRole('option', { name: /legacy-billing/ })
    await user.click(screen.getByRole('button', { name: 'Create Project' }))
    expect(projectsApi.create).toHaveBeenCalledWith({ name: 'inventory-api', source_type: 'LOCAL', local_repository_id: 3 })
    expect(await screen.findByText('opened')).toBeInTheDocument()
  })

  it('preselects the repository\'s default branch (FR4.10, E4.5)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue({ configured: true, connected: true, status: 'CONNECTED', account_login: 'acme-labs', account_type: 'ORGANIZATION', repository_count: 2, connected_at: '', last_refreshed_at: '', manage_url: null, permissions: [] })
    vi.mocked(githubApi.repositories).mockResolvedValue({
      repositories: [
        { id: 11, full_name: 'acme-labs/payments-service', name: 'payments-service', private: true, default_branch: 'main', updated_at: null, project: null },
        { id: 12, full_name: 'acme-labs/shared-utils', name: 'shared-utils', private: false, default_branch: 'develop', updated_at: null, project: null },
      ],
      last_refreshed_at: '',
    })
    vi.mocked(githubApi.branches).mockResolvedValue(['main', 'develop', 'feature/x'])
    vi.mocked(localReposApi.list).mockResolvedValue([])
    render(<MemoryRouter><ProjectFormPage /></MemoryRouter>)
    const user = userEvent.setup()
    await screen.findByRole('option', { name: 'acme-labs/shared-utils' })
    await user.selectOptions(screen.getByLabelText('Repository'), 'acme-labs/shared-utils')
    expect(await screen.findByRole('option', { name: 'develop (default)' })).toBeInTheDocument()
    expect(screen.getByLabelText('Branch')).toHaveValue('develop')
    expect(githubApi.branches).toHaveBeenCalledWith('acme-labs/shared-utils')
  })
})

describe('project settings', () => {
  it('hides the Architecture and Quality Thresholds tabs and opens on Analysis Rules', async () => {
    renderSettings()
    expect(await screen.findByRole('tab', { name: 'Analysis Rules', selected: true })).toBeVisible()
    expect(screen.getByRole('tab', { name: 'Exclusions and PR Comments' })).toBeVisible()
    expect(screen.queryByRole('tab', { name: 'Architecture' })).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Quality Thresholds' })).not.toBeInTheDocument()
    expect(screen.getByText('Architecture', { selector: '[role=tab]' })).not.toBeVisible()
    expect(screen.getByText('Quality Thresholds', { selector: '[role=tab]' })).not.toBeVisible()
  })

  it('shows only the Static Analysis card on Analysis Rules', async () => {
    renderSettings()
    expect(await screen.findByRole('switch', { name: 'Static Analysis enabled' })).toBeVisible()
    expect(screen.getByLabelText('SE Standards enabled')).not.toBeVisible()
  })

  it('says layer checks are off when no layer is mapped (E5.1)', async () => {
    renderSettings()
    const user = userEvent.setup()
    await user.click(await screen.findByText('Architecture', { selector: '[role=tab]' }))
    expect(await screen.findByText(/layer checks are off/)).toBeInTheDocument()
  })

  it('blocks disabling the last analyser (E5.6)', async () => {
    renderSettings()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Analysis Rules' }))
    await user.click(screen.getByRole('switch', { name: 'Static Analysis enabled' }))
    expect(screen.getByText('At least one analyser must be enabled.')).toBeInTheDocument()
  })

  it('rejects a zero threshold and disables Save (E5.7)', async () => {
    renderSettings()
    const user = userEvent.setup()
    await user.click(await screen.findByText('Quality Thresholds', { selector: '[role=tab]' }))
    const input = screen.getByLabelText('Max nesting depth')
    await user.clear(input)
    await user.type(input, '0')
    expect(screen.getByText('Enter a whole number greater than 0.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
  })

  it('asks before discarding unsaved changes on tab switch (E5.12)', async () => {
    renderSettings()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Exclusions and PR Comments' }))
    await user.type(screen.getByLabelText('Path or glob pattern'), 'migrations/')
    await user.click(screen.getByRole('button', { name: 'Add' }))
    await user.click(screen.getByRole('tab', { name: 'Analysis Rules' }))
    expect(screen.getByText(/unsaved changes/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Keep editing' }))
    expect(screen.getByText('migrations/')).toBeInTheDocument()
  })

  it('disables PR comments for local projects (E5.10)', async () => {
    renderSettings()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Exclusions and PR Comments' }))
    expect(screen.getByRole('switch')).toBeDisabled()
    expect(screen.getByText('Available for GitHub projects only.')).toBeInTheDocument()
  })

  it('saves the architecture with a mapped folder', async () => {
    vi.mocked(projectsApi.saveArchitecture).mockResolvedValue({ message: 'Saved. Applies from the next scan.', settings })
    renderSettings()
    const user = userEvent.setup()
    await user.click(await screen.findByText('Architecture', { selector: '[role=tab]' }))
    await user.type(await screen.findByLabelText('New layer name'), 'Presentation')
    await user.click(screen.getByRole('button', { name: '+ Add Layer' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(screen.getByText('Map at least one path to each layer.')).toBeInTheDocument()
    const apiRow = (await screen.findByText('api')).closest('.folder') as HTMLElement
    await user.click(within(apiRow).getByRole('button', { name: /Map to Presentation/ }))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(projectsApi.saveArchitecture).toHaveBeenCalledWith(7, {
      layers: [{ name: 'Presentation', description: null, paths: ['app/api'] }],
      allowed: [],
    })
    expect(await screen.findByText('Saved. Applies from the next scan.')).toBeInTheDocument()
  })
})
