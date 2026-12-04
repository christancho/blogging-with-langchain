'use client';

import { useEffect, useState, FormEvent } from 'react';
import Link from 'next/link';
import { sites, Site, SiteTestResult } from '@/lib/api';
import { buildSitePayload, emptySiteForm, siteToForm, SiteForm } from '@/lib/sites';

const INPUT = 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500';

export default function SitesPage() {
  const [list, setList] = useState<Site[]>([]);
  const [loadError, setLoadError] = useState('');
  const [editing, setEditing] = useState<Site | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState<SiteForm>(emptySiteForm);
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);
  const [rowError, setRowError] = useState<Record<number, string>>({});
  const [testResult, setTestResult] = useState<Record<number, SiteTestResult | 'testing'>>({});

  function reload() {
    sites.list().then(setList).catch((err) => {
      console.error('Failed to load sites:', err);
      setLoadError(`Could not load sites: ${err.message}`);
    });
  }

  useEffect(reload, []);

  function openNew() {
    setEditing(null);
    setForm(emptySiteForm);
    setFormError('');
    setShowForm(true);
  }

  function openEdit(site: Site) {
    setEditing(site);
    setForm(siteToForm(site));
    setFormError('');
    setShowForm(true);
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setFormError('');
    try {
      if (editing) await sites.update(editing.id, buildSitePayload(form, true));
      else await sites.create(buildSitePayload(form, false));
      setShowForm(false);
      reload();
    } catch (err) {
      setFormError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function act(site: Site, fn: () => Promise<unknown>) {
    setRowError(prev => ({ ...prev, [site.id]: '' }));
    try {
      await fn();
      reload();
    } catch (err) {
      setRowError(prev => ({ ...prev, [site.id]: (err as Error).message }));
    }
  }

  async function handleTest(site: Site) {
    setTestResult(prev => ({ ...prev, [site.id]: 'testing' }));
    try {
      const res = await sites.test(site.id);
      setTestResult(prev => ({ ...prev, [site.id]: res }));
    } catch (err) {
      setTestResult(prev => ({ ...prev, [site.id]: { ok: false, error: (err as Error).message } }));
    }
  }

  const set = (k: keyof SiteForm) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm(prev => ({ ...prev, [k]: e.target.value }));

  return (
    <div className="max-w-2xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <Link href="/settings" className="text-xs text-gray-400 hover:text-gray-600">← Settings</Link>
          <h1 className="text-xl font-semibold">Sites</h1>
        </div>
        <button onClick={openNew} className="bg-blue-600 text-white text-sm px-3 py-1.5 rounded-md hover:bg-blue-700">
          Add site
        </button>
      </div>

      {loadError && (
        <div className="bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg px-4 py-3">{loadError}</div>
      )}

      {showForm && (
        <form onSubmit={handleSave} className="bg-white shadow rounded-lg p-5 space-y-3">
          <h2 className="text-sm font-semibold text-gray-700">{editing ? `Edit ${editing.name}` : 'New site'}</h2>
          <div className="grid grid-cols-2 gap-3">
            <label className="text-sm text-gray-700">
              Slug
              <input value={form.slug} onChange={set('slug')} required disabled={!!editing}
                placeholder="boralio" className={`${INPUT} mt-1 disabled:bg-gray-100`} />
            </label>
            <label className="text-sm text-gray-700">
              Name
              <input value={form.name} onChange={set('name')} required placeholder="Boralio" className={`${INPUT} mt-1`} />
            </label>
          </div>
          <label className="block text-sm text-gray-700">
            Ghost URL
            <input value={form.ghost_api_url} onChange={set('ghost_api_url')} required type="url"
              placeholder="https://cms.boralio.ai" className={`${INPUT} mt-1`} />
          </label>
          <label className="block text-sm text-gray-700">
            Admin API key
            <input value={form.ghost_admin_key} onChange={set('ghost_admin_key')} required={!editing}
              type="password" autoComplete="off"
              placeholder={editing ? 'Saved. Blank keeps it; required if you change the URL' : 'Ghost > Settings > Integrations'}
              className={`${INPUT} mt-1 font-mono`} />
          </label>
          <label className="block text-sm text-gray-700">
            Author id <span className="text-gray-400">(optional)</span>
            <input value={form.ghost_author_id} onChange={set('ghost_author_id')} className={`${INPUT} mt-1 font-mono`} />
          </label>
          {formError && <p className="text-red-600 text-sm">{formError}</p>}
          <div className="flex gap-2">
            <button type="submit" disabled={saving}
              className="bg-blue-600 text-white text-sm px-3 py-1.5 rounded-md hover:bg-blue-700 disabled:opacity-50">
              {saving ? 'Saving…' : 'Save'}
            </button>
            <button type="button" onClick={() => setShowForm(false)} className="text-sm px-3 py-1.5 text-gray-600">
              Cancel
            </button>
          </div>
        </form>
      )}

      <div className="bg-white shadow rounded-lg divide-y">
        {list.length === 0 && !loadError && (
          <p className="p-5 text-sm text-gray-500">No sites yet. Add one to publish to Ghost.</p>
        )}
        {list.map(site => {
          const test = testResult[site.id];
          return (
            <div key={site.id} className="p-4 space-y-1">
              <div className="flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <p className="font-medium">
                    {site.name}
                    {site.is_default && <span className="ml-2 text-xs bg-blue-100 text-blue-700 px-1.5 py-0.5 rounded">default</span>}
                    {!site.enabled && <span className="ml-2 text-xs bg-gray-100 text-gray-500 px-1.5 py-0.5 rounded">disabled</span>}
                  </p>
                  <p className="text-xs text-gray-400 truncate">{site.slug} · {site.ghost_api_url}</p>
                </div>
                <div className="flex flex-wrap gap-3 text-xs shrink-0">
                  <button onClick={() => handleTest(site)} disabled={test === 'testing'} className="text-blue-600 hover:underline disabled:opacity-50">
                    {test === 'testing' ? 'Testing…' : 'Test connection'}
                  </button>
                  <button onClick={() => openEdit(site)} className="text-gray-600 hover:underline">Edit</button>
                  {!site.is_default && site.enabled && (
                    <button onClick={() => act(site, () => sites.update(site.id, { is_default: true }))} className="text-gray-600 hover:underline">
                      Make default
                    </button>
                  )}
                  {!site.is_default && (
                    <button onClick={() => act(site, () => sites.update(site.id, { enabled: !site.enabled }))} className="text-gray-600 hover:underline">
                      {site.enabled ? 'Disable' : 'Enable'}
                    </button>
                  )}
                  {!site.is_default && (
                    <button onClick={() => confirm(`Delete ${site.name}?`) && act(site, () => sites.delete(site.id))}
                      className="text-red-500 hover:underline">
                      Delete
                    </button>
                  )}
                </div>
              </div>
              {test && test !== 'testing' && (
                <p className={`text-xs ${test.ok ? 'text-green-600' : 'text-red-600'}`}>
                  {test.ok ? `Connected${test.site_title ? `: ${test.site_title}` : ''}` : test.error}
                </p>
              )}
              {rowError[site.id] && <p className="text-xs text-red-600">{rowError[site.id]}</p>}
            </div>
          );
        })}
      </div>
    </div>
  );
}
