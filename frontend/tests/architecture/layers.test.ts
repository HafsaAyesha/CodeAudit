/**
 * Strict four-layer architecture for the frontend:
 * presentation -> business -> persistence -> backend API.
 *
 * Every source file under src/ is read as text and each import is checked against the layer
 * rules in docs/architecture/LAYERED_ARCHITECTURE.md. Test files are exempt: they may mock
 * any layer.
 */
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, normalize, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), '../../src')

type Layer = 'presentation' | 'business' | 'persistence' | 'app' | 'styles'

/**
 * Which layers each layer may import from. `app` is the start-up and composition area
 * (bootstrap, providers, routes), not a fourth layer: it wires presentation and business
 * together and, like presentation, reaches persistence only through business.
 */
const ALLOWED: Record<Layer, Layer[]> = {
  presentation: ['presentation', 'business', 'styles'],
  business: ['business', 'persistence'],
  persistence: ['persistence'],
  app: ['app', 'presentation', 'business', 'styles'],
  styles: ['styles'],
}

/** Persistence returns business entities (the data-mapper exception), and nothing else. */
const PERSISTENCE_MAY_IMPORT = ['business/entities/']

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) return sources(full)
    return /\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name) && name !== 'setupTests.ts'
      ? [full]
      : []
  })
}

const posix = (p: string) => p.split(sep).join('/')

function layerOf(root: string, file: string): Layer | null {
  const top = posix(relative(root, file)).split('/')[0]
  return (['presentation', 'business', 'persistence', 'app', 'styles'] as Layer[]).includes(top as Layer)
    ? (top as Layer)
    : null
}

const IMPORT = /(?:^|\n)\s*(?:import|export)\s[^'"]*?from\s+['"]([^'"]+)['"]|(?:^|\n)\s*import\s+['"]([^'"]+)['"]/g

function imports(text: string): string[] {
  return [...text.matchAll(IMPORT)].map((m) => m[1] ?? m[2])
}

function violations(root = SRC): string[] {
  const out: string[] = []
  for (const file of sources(root)) {
    const rel = posix(relative(root, file))
    const layer = layerOf(root, file)
    if (layer === null) {
      out.push(`${rel}: file is in no approved layer`)
      continue
    }
    const text = readFileSync(file, 'utf8')
    if (/\bimport\s*\(/.test(text)) out.push(`${rel}: dynamic import() hides a dependency`)
    if (/\b(localStorage|sessionStorage)\b/.test(text) && !rel.startsWith('persistence/storage/'))
      out.push(`${rel}: browser storage is used only in persistence/storage`)
    for (const spec of imports(text)) {
      if (spec === 'axios' || spec.startsWith('axios/')) {
        if (!rel.startsWith('persistence/api/')) out.push(`${rel}: only persistence/api may import axios`)
        continue
      }
      if (!spec.startsWith('.')) continue
      const target = posix(relative(root, normalize(join(dirname(file), spec))))
      const targetLayer = target.split('/')[0] as Layer
      if (!ALLOWED[layer].includes(targetLayer)) {
        if (layer === 'persistence' && PERSISTENCE_MAY_IMPORT.some((p) => target.startsWith(p))) continue
        out.push(`${rel}: ${layer} may not import ${target}`)
      }
    }
  }
  return out
}

describe('frontend layers', () => {
  it('every file follows the layer rules', () => {
    expect(violations()).toEqual([])
  })

  it('presentation components never call axios or the API modules directly', () => {
    const bad = sources(join(SRC, 'presentation')).filter((f) =>
      imports(readFileSync(f, 'utf8')).some((s) => s === 'axios' || s.includes('persistence/')),
    )
    expect(bad.map((f) => posix(relative(SRC, f)))).toEqual([])
  })

  it('reports planted violations, so a broken checker cannot pass silently', () => {
    const root = mkdtempSync(join(tmpdir(), 'layers-'))
    const put = (path: string, text: string) => {
      mkdirSync(dirname(join(root, path)), { recursive: true })
      writeFileSync(join(root, path), text)
    }
    put('persistence/api/endpoints/x.ts', 'export const x = 1\n')
    put('presentation/pages/Bad.tsx', "import axios from 'axios'\nimport { x } from '../../persistence/api/endpoints/x'\n")
    put('business/services/bad.ts', "import { y } from '../../presentation/pages/Bad'\nlocalStorage.clear()\n")
    put('persistence/api/endpoints/bad.ts', "import { z } from '../../../business/services/bad'\n")
    put('app/providers/Bad.tsx', "import { x } from '../../persistence/api/endpoints/x'\n")
    const found = violations(root).join('\n')
    rmSync(root, { recursive: true })
    expect(found).toContain('presentation/pages/Bad.tsx: only persistence/api may import axios')
    expect(found).toContain('presentation may not import persistence/api/endpoints/x')
    expect(found).toContain('business may not import presentation/pages/Bad')
    expect(found).toContain('business/services/bad.ts: browser storage')
    expect(found).toContain('persistence may not import business/services/bad')
    expect(found).toContain('app may not import persistence/api/endpoints/x')
  })

  it('has the approved folders', () => {
    for (const dir of [
      'presentation/pages',
      'presentation/components',
      'presentation/layouts',
      'presentation/navigation',
      'business/services',
      'business/hooks',
      'business/state',
      'business/rules',
      'business/entities',
      'persistence/api/clients',
      'persistence/api/endpoints',
      'persistence/storage',
      'persistence/configuration',
      'app/routes',
      'app/providers',
      'app/bootstrap',
      'styles',
    ])
      expect(statSync(join(SRC, dir)).isDirectory(), dir).toBe(true)
  })
})
