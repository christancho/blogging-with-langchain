import { buildSitePayload, defaultSiteSlug, emptySiteForm } from '../sites';
import { sites, Site } from '../api';

const site = (over: Partial<Site>): Site => ({
  id: 1, slug: 'a', name: 'A', ghost_api_url: 'https://a.test', ghost_author_id: null,
  is_default: false, enabled: true, has_key: true, created_at: '2026-12-04T00:00:00Z', ...over,
});

describe('buildSitePayload', () => {
  const form = {
    ...emptySiteForm,
    slug: ' boralio ', name: ' Boralio ', ghost_api_url: ' https://cms.boralio.ai/ ',
    ghost_admin_key: ' id:abcd ', ghost_author_id: '  ',
  };

  it('trims fields and sends the key when creating', () => {
    expect(buildSitePayload(form, false)).toEqual({
      slug: 'boralio', name: 'Boralio', ghost_api_url: 'https://cms.boralio.ai/',
      ghost_admin_key: 'id:abcd', ghost_author_id: null,
    });
  });

  it('omits slug and a blank key when editing (blank = keep the stored key)', () => {
    const out = buildSitePayload({ ...form, ghost_admin_key: '   ' }, true);
    expect(out).not.toHaveProperty('ghost_admin_key');
    expect(out).not.toHaveProperty('slug');
    expect(out.name).toBe('Boralio');
  });

  it('sends a new key when editing', () => {
    expect(buildSitePayload(form, true).ghost_admin_key).toBe('id:abcd');
  });
});

describe('defaultSiteSlug', () => {
  it('picks the enabled default site', () => {
    expect(defaultSiteSlug([site({ slug: 'a' }), site({ id: 2, slug: 'b', is_default: true })])).toBe('b');
  });

  it('is empty when there are no sites', () => {
    expect(defaultSiteSlug([])).toBe('');
  });
});

describe('sites client', () => {
  const realFetch = global.fetch;
  afterEach(() => { global.fetch = realFetch; });

  function mockFetch(status = 200, body: unknown = {}) {
    global.fetch = jest.fn().mockResolvedValue({
      ok: status < 400, status, statusText: 'x', json: () => Promise.resolve(body),
    }) as unknown as typeof fetch;
    return global.fetch as jest.Mock;
  }

  it('updates with PUT /sites/:id', async () => {
    const f = mockFetch(200, site({}));
    await sites.update(7, { name: 'B' });
    expect(f).toHaveBeenCalledWith('/api/proxy/sites/7', expect.objectContaining({ method: 'PUT', body: '{"name":"B"}' }));
  });

  it('tests a connection with POST /sites/:id/test', async () => {
    const f = mockFetch(200, { ok: true, site_title: 'Boralio' });
    await expect(sites.test(3)).resolves.toEqual({ ok: true, site_title: 'Boralio' });
    expect(f).toHaveBeenCalledWith('/api/proxy/sites/3/test', expect.objectContaining({ method: 'POST' }));
  });

  it('surfaces the API error detail', async () => {
    mockFetch(409, { detail: 'This site has jobs; disable it instead of deleting it' });
    await expect(sites.delete(2)).rejects.toThrow('disable it instead');
  });
});
