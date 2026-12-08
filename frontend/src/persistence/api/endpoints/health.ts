import type { Health } from '../../../business/entities/health'
import { api } from '../clients/http'

export async function getHealth(): Promise<Health> {
  const { data } = await api.get<Health>('/health')
  return data
}
