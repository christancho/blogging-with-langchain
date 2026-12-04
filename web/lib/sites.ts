import type { Site, SiteCreate, SiteUpdate } from './api';

export interface SiteForm {
  slug: string;
  name: string;
  ghost_api_url: string;
  ghost_admin_key: string;
  ghost_author_id: string;
}

export const emptySiteForm: SiteForm = {
  slug: '', name: '', ghost_api_url: '', ghost_admin_key: '', ghost_author_id: '',
};

/** Form values for editing an existing site (the key is never sent back, so it starts blank). */
export function siteToForm(site: Site): SiteForm {
  return {
    slug: site.slug,
    name: site.name,
    ghost_api_url: site.ghost_api_url,
    ghost_admin_key: '',
    ghost_author_id: site.ghost_author_id ?? '',
  };
}

/**
 * Build the request body from the form. On edit the slug is fixed and a blank
 * key means "keep the stored key", so both are left out.
 */
export function buildSitePayload(form: SiteForm, isEdit: true): SiteUpdate;
export function buildSitePayload(form: SiteForm, isEdit: false): SiteCreate;
export function buildSitePayload(form: SiteForm, isEdit: boolean): SiteCreate | SiteUpdate;
export function buildSitePayload(form: SiteForm, isEdit: boolean): SiteCreate | SiteUpdate {
  const key = form.ghost_admin_key.trim();
  const common = {
    name: form.name.trim(),
    ghost_api_url: form.ghost_api_url.trim(),
    ghost_author_id: form.ghost_author_id.trim() || null,
  };
  if (isEdit) return key ? { ...common, ghost_admin_key: key } : common;
  return { slug: form.slug.trim(), ...common, ghost_admin_key: key };
}

/** Slug to preselect on New Post: the enabled default site, or '' when none. */
export function defaultSiteSlug(list: Site[]): string {
  return list.find(s => s.is_default && s.enabled)?.slug ?? '';
}
