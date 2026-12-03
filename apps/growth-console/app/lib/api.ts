'use client';
import {useCallback, useEffect, useState} from 'react';
import type {AgentRequest, Catalog, Directory, LegacyStatus, Measurement, Operations, Provider, Tenant, Workflow} from './types';

export class ApiError extends Error {
  constructor(public code: string, public status: number) { super(code); }
}

export type Api = <T>(path: string, method?: string, body?: unknown, idempotencyKey?: string) => Promise<T>;

export function createApi(token: string): Api {
  return async function call<T>(path: string, method = 'GET', body?: unknown, idempotencyKey?: string) {
    const response = await fetch(`/api/growth/${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
        ...(idempotencyKey ? {'Idempotency-Key': idempotencyKey} : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const value = await response.json().catch(() => ({}));
    if (!response.ok) throw new ApiError(String(value.detail ?? 'REQUEST_FAILED'), response.status);
    return value as T;
  };
}

export type Workspace = {
  tenant: Tenant | null;
  legacy: LegacyStatus | null;
  operations: Operations | null;
  workflows: Workflow[];
  measurement: Measurement | null;
  providers: Provider[];
  catalog: Catalog | null;
  directory: Directory | null;
  agentRequests: AgentRequest[];
  updated: string;
  provisioned: boolean;
};

const EMPTY: Workspace = {tenant: null, legacy: null, operations: null, workflows: [], measurement: null,
  providers: [], catalog: null, directory: null, agentRequests: [], updated: '', provisioned: true};

/** Loads the purpose-scoped regional workspace and refreshes it on an interval. */
export function useWorkspace(token: string, onError: (message: string) => void) {
  const [data, setData] = useState<Workspace>(EMPTY);
  const refresh = useCallback(async () => {
    if (!token) return;
    const api = createApi(token);
    try {
      const legacy = await api<LegacyStatus>('v1/status').catch(() => null);
      const [tenant, catalog] = await Promise.all([api<Tenant>('v2/tenant'), api<Catalog>('v2/catalog')]);
      const workflows: Workflow[] = [];
      let cursor: string | null = null;
      for (let page = 0; page < 5; page++) {
        const query: string = cursor ? `&cursor=${encodeURIComponent(cursor)}` : '';
        const result: {items: Workflow[]; nextCursor: string | null} =
          await api(`v2/workflows?limit=200${query}`);
        workflows.push(...result.items);
        cursor = result.nextCursor;
        if (!cursor) break;
      }
      workflows.sort((a, b) => b.createdAt.localeCompare(a.createdAt) || a.workflowId.localeCompare(b.workflowId));
      const [operations, measurement, connectors, directory, agents] = await Promise.all([
        api<Operations>('v2/operations'), api<Measurement>('v2/measurement'),
        api<{providers: Provider[]}>('v2/connectors'),
        // Synthetic source records exist only in the development runtime.
        api<Directory>('v2/simulation/directory').catch(() => null),
        // Agent channel (ADR-015); empty when the token lacks the agent_commerce purpose.
        api<{items: AgentRequest[]}>('v2/agent/requests').catch(() => ({items: [] as AgentRequest[]})),
      ]);
      setData({tenant, legacy, operations, workflows, measurement, providers: connectors.providers, catalog, directory,
        agentRequests: agents.items, updated: new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}), provisioned: true});
    } catch (error) {
      if (error instanceof ApiError && error.code === 'TENANT_NOT_PROVISIONED') {
        setData(old => ({...old, provisioned: false, legacy: old.legacy}));
        return;
      }
      onError(error instanceof Error ? error.message : 'REFRESH_FAILED');
    }
  }, [token, onError]);
  useEffect(() => {
    if (!token) return;
    const first = setTimeout(() => void refresh(), 0);
    const timer = setInterval(() => void refresh(), 8000);
    return () => { clearTimeout(first); clearInterval(timer); };
  }, [token, refresh]);
  return {data, refresh};
}
