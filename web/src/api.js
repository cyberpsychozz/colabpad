export class ApiError extends Error {
  constructor(error, status) {
    super(error?.message || 'Request failed');
    this.code = error?.code || 'NETWORK';
    this.details = error?.details || {};
    this.status = status;
  }
}

export async function request(path, options = {}) {
  const response = await fetch(path, { ...options, signal: options.signal || AbortSignal.timeout(15000) });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(body.error, response.status);
  }
  return response.status === 204 ? null : response.json();
}

export const getCanvas = id => request(`/api/canvases/${encodeURIComponent(id)}`);
export const getChunk = (id, cx, cy, afterSeq = 0) => request(`/api/canvases/${encodeURIComponent(id)}/chunks/${cx}/${cy}?afterSeq=${afterSeq}`);
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
export const getMe = () => request('/api/me');
export const postAlive = (id, lasso, description = '') => request(`/api/canvases/${encodeURIComponent(id)}/alive`, json('POST', { lasso, description }));
export const getAlive = id => request(`/api/alive/${encodeURIComponent(id)}`);
export const postChoice = (jobId, type) => request(`/api/alive/${encodeURIComponent(jobId)}/choice`, json('POST', { type }));
export const countMetric = key => request(`/api/metrics/${key}`, { method: 'POST' });
export const putLocale = locale => request('/api/me/locale', json('PUT', { locale }));
export const postLoginCode = email => request('/api/auth/code', json('POST', { email }));
export const postVerifyCode = code => request('/api/auth/verify', json('POST', { code }));
export const postLogout = () => request('/api/auth/logout', { method: 'POST' });
export const getWorlds = () => request('/api/canvases');
export const postWorld = title => request('/api/canvases', json('POST', { title }));
const access = id => `/api/canvases/${encodeURIComponent(id)}`;
export const patchWorld = (id, title) => request(access(id), json('PATCH', { title }));
export const deleteWorld = id => request(access(id), { method: 'DELETE' });
export const leaveWorld = id => request(`${access(id)}/members/me`, { method: 'DELETE' });
export const getAccess = id => request(`${access(id)}/access`);
export const putAccess = (id, linkRole) => request(`${access(id)}/access`, json('PUT', { linkRole }));
export const postMember = (id, email, role) => request(`${access(id)}/members`, json('POST', { email, role }));
export const patchMember = (id, userId, role) => request(`${access(id)}/members/${encodeURIComponent(userId)}`, json('PATCH', { role }));
export const deleteMember = (id, userId) => request(`${access(id)}/members/${encodeURIComponent(userId)}`, { method: 'DELETE' });
export const postCheckout = plan => request('/api/billing/checkout', json('POST', { plan }));
export const getPayment = invId => request(`/api/billing/payments/${encodeURIComponent(invId)}`);
export const postCancel = () => request('/api/billing/cancel', { method: 'POST' });

export const getPlaces = ({ q = '', category = '', sort = 'popular', limit = 24, offset = 0 } = {}) => {
  const params = new URLSearchParams({ sort, limit: String(limit), offset: String(offset) });
  if (q) params.set('q', q);
  if (category) params.set('category', category);
  return request(`/api/places?${params}`);
};
export const getMyPlaces = () => request('/api/places/mine');
export const getMyPlaceWorlds = () => request('/api/places/worlds');
export const postPlaceWorld = title => request('/api/places/worlds', json('POST', { title }));
export const postActivatePlaceWorld = (id, confirmReplace = false) =>
  request(`/api/places/worlds/${encodeURIComponent(id)}/activate`, json('POST', { confirmReplace }));
export const postPlace = (canvasId, title, category) => request('/api/places', json('POST', { canvasId, title, category }));
export const postPlaceLike = id => request(`/api/places/${encodeURIComponent(id)}/like`, { method: 'POST' });
export const postPlaceReport = (id, reason) => request(`/api/places/${encodeURIComponent(id)}/report`, json('POST', { reason }));
export const postPlacePlay = (id, confirmReplace = false) =>
  request(`/api/places/${encodeURIComponent(id)}/play`, json('POST', { confirmReplace }));
export const deletePlace = id => request(`/api/places/${encodeURIComponent(id)}`, { method: 'DELETE' });

export const getModerationPlaces = (mode = 'pending') => request(`/api/moderation/places?mode=${encodeURIComponent(mode)}`);
export const postModerationDecision = (id, status, note = '') =>
  request(`/api/moderation/places/${encodeURIComponent(id)}/decision`, json('POST', { status, note }));
export const postModerationPurge = id =>
  request(`/api/moderation/places/${encodeURIComponent(id)}/purge`, { method: 'DELETE' });

export const getBackups = id => request(`${access(id)}/backups`);
export const postBackup = id => request(`${access(id)}/backups`, { method: 'POST' });
export const deleteBackup = (id, backupId) => request(`${access(id)}/backups/${encodeURIComponent(backupId)}`, { method: 'DELETE' });
export const postRestoreBackup = (id, backupId) => request(`${access(id)}/backups/${encodeURIComponent(backupId)}/restore`, { method: 'POST' });
